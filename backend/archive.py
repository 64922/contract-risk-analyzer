from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Engine, delete, literal, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, defer

from backend.documents import Confirmation, failure, review_detail, review_summary
from backend.models import Document, Review
from backend.workflow import QueueFull, enqueue


def archive_router(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api")

    def session():
        with Session(engine) as db:
            yield db

    Database = Annotated[Session, Depends(session)]

    @router.put("/reviews/{source_id}/reruns/{review_id}")
    def rerun(source_id: UUID, review_id: UUID, settings: Confirmation, db: Database):
        source_key, key = str(source_id), str(review_id)
        db.execute(insert(Review).from_select(
            ["id", "document_id", "contract_type", "party_a", "party_b", "stance",
             "created_at", "cloud_enabled", "rerun_source_id"],
            select(
                literal(key), Review.document_id, literal(settings.contract_type),
                literal(settings.parties[0]), literal(settings.parties[1]), literal(settings.stance),
                literal(datetime.now(timezone.utc).isoformat(timespec="milliseconds")),
                literal(settings.cloud_enabled), literal(source_key),
            ).where(Review.id == source_key),
        ).on_conflict_do_nothing(index_elements=[Review.id]))
        row = db.execute(
            select(Review, Document).options(defer(Document.original)).join(Document).where(Review.id == key)
        ).one_or_none()
        if row is None:
            raise failure(404, "找不到原审查记录，请刷新档案。")
        review, document = row
        if review.rerun_source_id != source_key:
            raise failure(409, "重审标识已用于其他记录，请重新打开审查信息。")
        result = review_detail(review, document)
        try:
            enqueue(db, key)
        except QueueFull as error:
            raise failure(503, "本机审查队列已满，请稍后重试。") from error
        db.commit()
        return result

    @router.get("/archive")
    def list_archive(
        db: Database,
        name: Annotated[str, Query(max_length=255)] = "",
        contract_type: Literal["sale", "service", "lease", "other"] | None = None,
        risk: Literal["high", "medium", "low", "unavailable"] | None = None,
        sort: Literal["time", "score", "pending"] = "time",
    ):
        query = select(Review, Document.filename).join(Document)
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
        return [review_summary(review, filename) for review, filename in rows]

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
