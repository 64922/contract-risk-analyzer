from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re
import subprocess
import sys
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Annotated, Literal
from urllib.parse import quote, unquote
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, StringConstraints
from sqlalchemy import Engine, func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, defer
from starlette.concurrency import run_in_threadpool

from backend.document_structure import InvalidDocument, text_structure
from backend.models import Document, Review
from backend.workflow import QueueFull, enqueue


MAX_TEXT_BYTES = 1024 * 1024
MAX_DOCUMENT_BYTES = 8 * 1024 * 1024
PARSE_TIMEOUT = 20
PARSERS = BoundedSemaphore(2)
MEDIA_TYPES = {
    "txt": "text/plain; charset=utf-8",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
MAX_DRAFTS = 16
DRAFT_TTL_SECONDS = 30 * 60
PartyName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class Confirmation(BaseModel):
    contract_type: Literal["sale", "service", "lease", "other"]
    parties: tuple[PartyName, PartyName]
    stance: Literal["party_a", "party_b", "neutral"]
    cloud_enabled: bool = False


def failure(status: int, message: str) -> HTTPException:
    return HTTPException(status, detail={
        "message": message, "retryable": True, "trace_id": str(uuid4()),
    })


def review_summary(review: Review, filename: str) -> dict:
    return {
        "id": review.id,
        "filename": filename,
        "contract_type": review.contract_type,
        "parties": [review.party_a, review.party_b],
        "stance": review.stance,
        "created_at": review.created_at,
        "cloud_enabled": review.cloud_enabled,
        "risk_level": review.risk_level,
        "score": review.score,
        "pending_count": review.pending_count,
    }


def review_detail(review: Review, document: Document) -> dict:
    return review_summary(review, document.filename) | {
        "document_id": document.id,
        "body": document.body,
        "parsed": document.parsed or text_structure(document.body, legacy=True),
    }


@dataclass(frozen=True)
class ContractUpload:
    filename: str
    original: bytes
    body: str
    parsed: dict


def run_parser(data: bytes, format: str) -> dict:
    if not PARSERS.acquire(blocking=False):
        raise failure(503, "本机解析繁忙，请稍后重试。")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "backend.parse_document", format],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=PARSE_TIMEOUT,
            check=True,
        )
        parsed = json.loads(result.stdout)
    except subprocess.TimeoutExpired as error:
        raise failure(422, "文件解析超时，请拆分或简化后重试。") from error
    except (subprocess.CalledProcessError, OSError, ValueError) as error:
        raise failure(422, "无法解析文件正文，请重新选择。") from error
    finally:
        PARSERS.release()
    if "error" in parsed:
        raise failure(422, parsed["error"])
    return parsed


async def parse_upload(request: Request) -> ContractUpload:
    filename = unquote(request.headers.get("x-contract-filename", ""))
    name, _, format = filename.rpartition(".")
    format = format.lower()
    if (format not in MEDIA_TYPES or not name.strip() or len(filename) > 255
            or re.search(r'[\\/\x00-\x1f\x7f<>:"|?*]', filename)):
        raise failure(415, "请选择文本型 PDF、DOCX 或 TXT 合同文件。")
    if request.headers.get("content-type") != "application/octet-stream":
        raise failure(415, "请重新选择合同文件。")
    limit = MAX_TEXT_BYTES if format == "txt" else MAX_DOCUMENT_BYTES
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise failure(413, f"请选择不超过 {limit // (1024 * 1024)} MiB 的 {format.upper()} 合同文件。")
        data.extend(chunk)
    if not data:
        raise failure(422, "文件为空，请重新选择。")
    if format != "txt":
        if not data.startswith((b"%PDF-", b"PK", b"\xd0\xcf")):
            raise failure(415, f"文件内容与 {format.upper()} 格式不符，请重新选择。")
        original = bytes(data)
        parsed = await run_in_threadpool(run_parser, original, format)
        return ContractUpload(filename, original, parsed["body"], parsed["parsed"])
    if data.startswith((b"%PDF-", b"PK\x03\x04")) or b"\x00" in data:
        raise failure(422, "文件内容不是有效的 TXT 正文。请重新选择。")
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            body = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise failure(422, "请将文件保存为 UTF-8 或 GB18030 编码后重新选择。")
    if not body.strip() or not re.search(r"[\u3400-\u9fff]", body):
        raise failure(422, "文件中没有可预览的中文正文。请重新选择。")
    if any(ord(char) < 32 and char not in "\r\n\t" for char in body):
        raise failure(422, "文件含有无效的文本控制字符。请重新选择。")
    try:
        parsed = text_structure(body)
    except InvalidDocument as error:
        raise failure(422, str(error)) from error
    return ContractUpload(filename=filename, original=bytes(data), body=body, parsed=parsed)


def document_router(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api")
    # 草稿只保留在当前进程内，确认后才持久化原件与正文。
    drafts: OrderedDict[str, tuple[float, ContractUpload]] = OrderedDict()
    draft_lock = Lock()

    def expire_drafts(now: float):
        while drafts and next(iter(drafts.values()))[0] <= now:
            drafts.popitem(last=False)

    def session():
        with Session(engine) as db:
            yield db

    Database = Annotated[Session, Depends(session)]

    @router.post("/documents", status_code=201)
    def upload(file: Annotated[ContractUpload, Depends(parse_upload)]):
        filename, body = file.filename, file.body
        document_id = str(uuid4())
        suggested = []
        for label in ("甲方", "乙方"):
            match = re.search(rf"^{label}[：:][ \t]*([^\r\n]{{1,60}})", body, re.MULTILINE)
            suggested.append(match[1].strip() if match else "")
        with draft_lock:
            now = monotonic()
            expire_drafts(now)
            if len(drafts) >= MAX_DRAFTS:
                drafts.popitem(last=False)
            drafts[document_id] = (now + DRAFT_TTL_SECONDS, file)
        return {"id": document_id, "filename": filename, "body": body, "parsed": file.parsed, "suggested_parties": suggested}

    @router.put("/documents/{document_id}/confirmation")
    def confirm(document_id: UUID, settings: Confirmation, db: Database):
        key = str(document_id)
        with draft_lock:
            expire_drafts(monotonic())
            entry = drafts.get(key)
        if entry is None:
            document = db.get(Document, key)
            review = db.get(Review, key)
            if document is None or review is None:
                raise failure(404, "合同草稿已不可用，请返回工作台重新上传。")
            return review_detail(review, document)

        _, draft = entry
        db.execute(insert(Document).values(
            id=key, filename=draft.filename, original=draft.original, body=draft.body, parsed=draft.parsed,
        ).on_conflict_do_nothing(index_elements=[Document.id]))
        # 首次确认使用稳定标识，重复请求保留已提交的审查配置。
        db.execute(insert(Review).values(
            id=key,
            document_id=key,
            contract_type=settings.contract_type,
            party_a=settings.parties[0],
            party_b=settings.parties[1],
            stance=settings.stance,
            cloud_enabled=settings.cloud_enabled,
            created_at=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        ).on_conflict_do_nothing(index_elements=[Review.id]))
        try:
            enqueue(db, key)
        except QueueFull as error:
            raise failure(503, "本机审查队列已满，请稍后重试。") from error
        db.commit()
        with draft_lock:
            drafts.pop(key, None)
        document = db.get(Document, key)
        review = db.get(Review, key)
        return review_detail(review, document)

    @router.get("/reviews")
    def list_reviews(db: Database):
        reviews = db.execute(
            select(Review, Document.filename, func.count().over())
            .join(Document)
            .order_by(Review.created_at.desc(), Review.id.desc())
            .limit(3)
        ).all()
        return {
            "total": reviews[0][2] if reviews else 0,
            "recent": [review_summary(review, filename) for review, filename, _ in reviews],
        }

    @router.get("/reviews/{review_id}")
    def read_review(review_id: UUID, db: Database):
        row = db.execute(
            select(Review, Document).options(defer(Document.original))
            .join(Document)
            .where(Review.id == str(review_id))
        ).one_or_none()
        if row is None:
            raise failure(404, "找不到审查记录，请返回工作台。")
        return review_detail(*row)

    @router.get("/documents/{document_id}/original")
    def original(document_id: UUID, db: Database):
        key = str(document_id)
        with draft_lock:
            expire_drafts(monotonic())
            entry = drafts.get(key)
        document = entry[1] if entry is not None else db.get(Document, key)
        if document is None:
            raise failure(404, "找不到原件，请重新选择合同文件。")
        format = document.filename.rsplit(".", 1)[-1].lower()
        disposition = "inline" if format == "pdf" else "attachment"
        filename = quote(document.filename, safe="")
        return Response(document.original, media_type=MEDIA_TYPES[format], headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{filename}",
            "X-Content-Type-Options": "nosniff",
        })

    return router
