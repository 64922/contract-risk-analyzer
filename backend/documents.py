from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
import re
from threading import Lock
from time import monotonic
from typing import Annotated, Literal
from urllib.parse import unquote
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, StringConstraints
from sqlalchemy import Engine, func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend.models import Document, Review


MAX_BYTES = 1024 * 1024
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


@dataclass(frozen=True)
class TextUpload:
    filename: str
    original: bytes
    body: str


async def parse_txt(request: Request) -> TextUpload:
    filename = unquote(request.headers.get("x-contract-filename", ""))
    if (not filename.lower().endswith(".txt") or not filename[:-4].strip() or len(filename) > 255
            or re.search(r'[\\/\x00-\x1f\x7f<>:"|?*]', filename)):
        raise failure(415, "请选择 TXT 格式的合同文件。")
    if request.headers.get("content-type") != "application/octet-stream":
        raise failure(415, "请重新选择 TXT 合同文件。")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise failure(413, "请选择不超过 1 MiB 的 TXT 合同文件。")
        data.extend(chunk)
    if data.startswith(b"%PDF-") or b"\x00" in data:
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
    return TextUpload(filename=filename, original=bytes(data), body=body)


def document_router(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api")
    # 草稿只保留在当前进程内，确认后才持久化原件与正文。
    drafts: OrderedDict[str, tuple[float, TextUpload]] = OrderedDict()
    draft_lock = Lock()

    def expire_drafts(now: float):
        while drafts and next(iter(drafts.values()))[0] <= now:
            drafts.popitem(last=False)

    def session():
        with Session(engine) as db:
            yield db

    Database = Annotated[Session, Depends(session)]

    @router.post("/documents", status_code=201)
    def upload(file: Annotated[TextUpload, Depends(parse_txt)]):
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
        return {"id": document_id, "filename": filename, "body": body, "suggested_parties": suggested}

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
            return review_summary(review, document.filename) | {"body": document.body}

        _, draft = entry
        db.execute(insert(Document).values(
            id=key, filename=draft.filename, original=draft.original, body=draft.body,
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
        db.commit()
        with draft_lock:
            drafts.pop(key, None)
        document = db.get(Document, key)
        review = db.get(Review, key)
        return review_summary(review, document.filename) | {"body": document.body}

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
            select(Review, Document.filename, Document.body)
            .join(Document)
            .where(Review.id == str(review_id))
        ).one_or_none()
        if row is None:
            raise failure(404, "找不到审查记录，请返回工作台。")
        review, filename, body = row
        return review_summary(review, filename) | {"body": body}

    return router
