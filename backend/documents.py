import asyncio
from collections import OrderedDict
from collections.abc import AsyncIterator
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
from sqlalchemy import Engine, case, func, select, text
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, defer
from starlette.concurrency import run_in_threadpool

from backend.document_structure import InvalidDocument, text_structure
from backend.models import Document, Review, ReviewExtraction, ReviewRuleRun, Workflow
from backend.workflow import QueueFull, enqueue


MAX_TEXT_BYTES = 1024 * 1024
MAX_DOCUMENT_BYTES = 8 * 1024 * 1024
UPLOAD_TIMEOUT = 20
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
    party_roles: tuple[PartyName | None, PartyName | None] = (None, None)
    stance: Literal["party_a", "party_b", "neutral"]
    cloud_enabled: bool = False


def failure(status: int, message: str) -> HTTPException:
    return HTTPException(status, detail={
        "message": message, "retryable": True, "trace_id": str(uuid4()),
    })


def review_summary(review: Review, filename: str, has_workflow: bool) -> dict:
    return {
        "id": review.id,
        "filename": filename,
        "contract_type": review.contract_type,
        "parties": [review.party_a, review.party_b],
        "party_roles": [review.party_a_role, review.party_b_role],
        "stance": review.stance,
        "created_at": review.created_at,
        "cloud_enabled": review.cloud_enabled,
        "risk_level": review.risk_level,
        "risk_count": review.risk_count,
        "risk_coverage": review.risk_coverage,
        "score": review.score,
        "pending_count": review.pending_count,
        "has_workflow": has_workflow,
    }


def review_detail(review: Review, document: Document, has_workflow: bool) -> dict:
    return review_summary(review, document.filename, has_workflow) | {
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
    if "error" in parsed:
        raise failure(422, parsed["error"])
    return parsed


async def parse_upload(request: Request) -> AsyncIterator[ContractUpload]:
    filename = unquote(request.headers.get("x-contract-filename", ""))
    name, _, format = filename.rpartition(".")
    format = format.lower()
    if (format not in MEDIA_TYPES or not name.strip() or len(filename) > 255
            or re.search(r'[\\/\x00-\x1f\x7f<>:"|?*]', filename)):
        raise failure(415, "请选择文本型 PDF、DOCX 或 TXT 合同文件。")
    if request.headers.get("content-type") != "application/octet-stream":
        raise failure(415, "请重新选择合同文件。")
    if not PARSERS.acquire(blocking=False):
        raise failure(503, "本机解析繁忙，请稍后重试。")
    try:
        yield await read_upload(request, filename, format)
    finally:
        PARSERS.release()


async def read_upload(request: Request, filename: str, format: str) -> ContractUpload:
    limit = MAX_TEXT_BYTES if format == "txt" else MAX_DOCUMENT_BYTES
    data = bytearray()
    try:
        async with asyncio.timeout(UPLOAD_TIMEOUT):
            async for chunk in request.stream():
                if len(data) + len(chunk) > limit:
                    raise failure(413, f"请选择不超过 {limit // (1024 * 1024)} MiB 的 {format.upper()} 合同文件。")
                data.extend(chunk)
    except TimeoutError as error:
        raise failure(408, "读取合同文件超时，请重新选择后重试。") from error
    if not data:
        raise failure(422, "文件为空，请重新选择。")
    if format != "txt":
        if not data.startswith((b"%PDF-", b"PK", b"\xd0\xcf")):
            raise failure(415, f"文件内容与 {format.upper()} 格式不符，请重新选择。")
        original = bytes(data)
        parsed = await run_in_threadpool(run_parser, original, format)
        return ContractUpload(filename, original, parsed["body"], parsed["parsed"])
    return await run_in_threadpool(parse_text, filename, bytes(data))


def parse_text(filename: str, data: bytes) -> ContractUpload:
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
    return ContractUpload(filename=filename, original=data, body=body, parsed=parsed)


class UploadDrafts:
    # 草稿只保留在当前进程内，确认和重审在同一把锁下校验标识归属。
    def __init__(self):
        self.entries: OrderedDict[str, tuple[float, ContractUpload]] = OrderedDict()
        self.lock = Lock()

    def expire(self, now: float):
        while self.entries and next(iter(self.entries.values()))[0] <= now:
            self.entries.popitem(last=False)


def detail_query(key: str):
    return (
        select(Review, Document, Workflow.review_id.is_not(None)).options(defer(Document.original))
        .join(Document, Review.document_id == Document.id)
        .outerjoin(Workflow, Workflow.review_id == Review.id)
        .where(Review.id == key)
    )


def document_router(engine: Engine, drafts: UploadDrafts) -> APIRouter:
    router = APIRouter(prefix="/api")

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
        with drafts.lock:
            now = monotonic()
            drafts.expire(now)
            if len(drafts.entries) >= MAX_DRAFTS:
                drafts.entries.popitem(last=False)
            drafts.entries[document_id] = (now + DRAFT_TTL_SECONDS, file)
        return {"id": document_id, "filename": filename, "body": body, "parsed": file.parsed, "suggested_parties": suggested}

    @router.put("/documents/{document_id}/confirmation")
    def confirm(document_id: UUID, settings: Confirmation, db: Database):
        key = str(document_id)
        with drafts.lock:
            drafts.expire(monotonic())
            entry = drafts.entries.get(key)
            if entry is None:
                row = db.execute(detail_query(key).where(Review.document_id == key)).one_or_none()
                if row is None:
                    raise failure(404, "合同草稿已不可用，请返回工作台重新上传。")
                return review_detail(*row)

            _, draft = entry
            with db.begin():
                db.execute(text("BEGIN IMMEDIATE"))
                occupied = db.scalar(select(
                    select(Document.id).where(Document.id == key).exists()
                    | select(Review.id).where(Review.id == key).exists()
                ))
                if occupied:
                    raise failure(409, "合同标识已被使用，请返回工作台重新上传。")
                db.execute(insert(Document).values(
                    id=key, filename=draft.filename, original=draft.original, body=draft.body, parsed=draft.parsed,
                ))
                db.execute(insert(Review).values(
                    id=key, document_id=key, contract_type=settings.contract_type,
                    party_a=settings.parties[0], party_b=settings.parties[1], stance=settings.stance,
                    party_a_role=settings.party_roles[0], party_b_role=settings.party_roles[1],
                    cloud_enabled=settings.cloud_enabled,
                    created_at=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                ))
                try:
                    enqueue(db, key)
                except QueueFull as error:
                    raise failure(503, "本机审查队列已满，请稍后重试。") from error
                result = review_detail(*db.execute(detail_query(key)).one())
            # 事务失败时保留草稿可供重试，事务成功后同一草稿只能消费一次。
            drafts.entries.pop(key)
            return result

    @router.get("/reviews")
    def list_reviews(db: Database):
        db.execute(text("BEGIN"))
        total, pending_count, high_count = db.execute(select(
            func.count(Review.id), func.sum(Review.pending_count),
            func.sum(case((Review.risk_level.is_(None), None), (Review.risk_level == "high", 1), else_=0)),
        )).one()
        reviews = db.execute(
            select(Review, Document.filename, Workflow.review_id.is_not(None))
            .join(Document, Review.document_id == Document.id)
            .outerjoin(Workflow, Workflow.review_id == Review.id)
            .order_by(Review.created_at.desc(), Review.id.desc())
            .limit(3)
        )
        return {
            "total": total, "pending_count": pending_count, "high_count": high_count,
            "recent": [review_summary(*row) for row in reviews],
        }

    @router.get("/reviews/{review_id}")
    def read_review(review_id: UUID, db: Database):
        row = db.execute(detail_query(str(review_id))).one_or_none()
        if row is None:
            raise failure(404, "找不到审查记录，请返回工作台。")
        return review_detail(*row)

    @router.get("/reviews/{review_id}/extraction")
    def read_extraction(review_id: UUID, db: Database):
        key = str(review_id)
        if db.scalar(select(Review.id).where(Review.id == key)) is None:
            raise failure(404, "找不到审查记录，请返回工作台。")
        result = db.get(ReviewExtraction, key)
        if result is not None:
            return result.payload
        workflow = db.get(Workflow, key)
        if workflow and workflow.status in {"queued", "running", "cancelling"}:
            return {"status": "pending", "message": "正在提取合同要素与关键条款。"}
        node = workflow.snapshot["nodes"]["elements"] if workflow else None
        return {"status": "unavailable", "message": (node and node["summary"]) or "此审查记录尚无提取结果。"}

    @router.get("/reviews/{review_id}/rules")
    def read_rules(review_id: UUID, db: Database):
        key = str(review_id)
        if db.get(Review, key) is None:
            raise failure(404, "找不到审查记录，请返回工作台。")
        result = db.get(ReviewRuleRun, key)
        if result is not None:
            return result.payload
        workflow = db.get(Workflow, key)
        if workflow and workflow.status in {"queued", "running", "cancelling"}:
            return {"status": "pending", "message": "正在等待本地规则审查。"}
        node = workflow.snapshot["nodes"]["rules"] if workflow else None
        return {"status": "unavailable", "message": (node and node["summary"]) or "此审查记录尚无规则结果。"}

    @router.get("/documents/{document_id}/original")
    def original(document_id: UUID, db: Database):
        key = str(document_id)
        with drafts.lock:
            drafts.expire(monotonic())
            entry = drafts.entries.get(key)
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
