from datetime import datetime, timezone
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Engine, delete, literal, select, text
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend.api_errors import failure
from backend.documents import Confirmation, UploadDrafts, detail_query, review_detail, review_summary
from backend.models import Document, Review, Workflow
from backend.workflow import QueueFull, enqueue


def archive_router(engine: Engine, drafts: UploadDrafts) -> APIRouter:
    router = APIRouter(prefix="/api")

    def session():
        with Session(engine) as db:
            yield db

    Database = Annotated[Session, Depends(session)]

    @router.put("/reviews/{source_id}/reruns/{review_id}")
    def rerun(source_id: UUID, review_id: UUID, settings: Confirmation, db: Database):
        source_key, key = str(source_id), str(review_id)
        with drafts.lock:
            drafts.expire(monotonic())
            if key in drafts.entries:
                raise failure(409, "重审标识已用于合同草稿，请重新打开审查信息。")
            with db.begin():
                db.execute(text("BEGIN IMMEDIATE"))
                return create_rerun(db, source_key, key, settings)

    def create_rerun(db: Session, source_key: str, key: str, settings: Confirmation):
        if db.scalar(select(Document.id).where(Document.id == key)) is not None:
            raise failure(409, "重审标识已用于合同原件，请重新打开审查信息。")
        db.execute(insert(Review).from_select(
            ["id", "document_id", "contract_type", "party_a", "party_b", "party_a_role", "party_b_role", "stance",
             "created_at", "cloud_enabled", "rerun_source_id"],
            select(
                literal(key), Review.document_id, literal(settings.contract_type),
                literal(settings.parties[0]), literal(settings.parties[1]),
                literal(settings.party_roles[0]), literal(settings.party_roles[1]), literal(settings.stance),
                literal(datetime.now(timezone.utc).isoformat(timespec="milliseconds")),
                literal(settings.cloud_enabled), literal(source_key),
            ).where(Review.id == source_key),
        ).on_conflict_do_nothing(index_elements=[Review.id]))
        row = db.execute(detail_query(key)).one_or_none()
        if row is None:
            raise failure(404, "找不到原审查记录，请刷新档案。")
        review, document, _ = row
        if review.rerun_source_id != source_key:
            raise failure(409, "重审标识已用于其他记录，请重新打开审查信息。")
        try:
            enqueue(db, key)
        except QueueFull as error:
            raise failure(503, "本机审查队列已满，请稍后重试。") from error
        return review_detail(review, document, True)

    @router.get("/archive")
    def list_archive(
        db: Database,
        name: Annotated[str, Query(max_length=255)] = "",
        contract_type: Literal["sale", "service", "lease", "other"] | None = None,
        risk: Literal["high", "medium", "low", "unavailable"] | None = None,
        sort: Literal["time", "score", "pending"] = "time",
    ):
        query = (
            select(Review, Document.filename, Workflow.review_id.is_not(None))
            .join(Document, Review.document_id == Document.id)
            .outerjoin(Workflow, Workflow.review_id == Review.id)
        )
        if name.strip():
            query = query.where(Document.filename.contains(name.strip(), autoescape=True))
        if contract_type is not None:
            query = query.where(Review.contract_type == contract_type)
        if risk == "unavailable":
            query = query.where(Review.risk_level.is_(None))
        elif risk is not None:
            query = query.where(Review.risk_level == risk)
        metric = {"score": Review.score, "pending": Review.pending_count}.get(sort)
        if metric is not None:
            query = query.order_by(metric.desc().nulls_last())
        rows = db.execute(query.order_by(Review.created_at.desc(), Review.id.desc()))
        return [review_summary(*row) for row in rows]

    @router.delete("/reviews/{review_id}")
    def remove(review_id: UUID, db: Database):
        key = str(review_id)
        document_id = db.execute(delete(Review).where(Review.id == key).returning(Review.document_id)).scalar()
        if document_id is not None:
            db.execute(delete(Document).where(
                Document.id == document_id,
                ~select(Review.id).where(Review.document_id == document_id).exists(),
            ))
        db.commit()
        return {"id": key}

    return router
