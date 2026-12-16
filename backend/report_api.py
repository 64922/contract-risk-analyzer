"""读取同一审查任务的 A4 报告数据。"""
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from backend.api_errors import failure
from backend.documents import review_detail
from backend.models import (
    Document, Review, ReviewAgentRun, ReviewExtraction, ReviewRevision, ReviewRiskSnapshot, Workflow,
)
from backend.review_risks import read_snapshot
from backend.revisions import revisions_view
from backend.workflow import ACTIVE


def report_router(engine):
    router = APIRouter(prefix="/api/reviews")

    @router.get("/{review_id}/report")
    def read_report(review_id: UUID):
        # 单条查询让工作流、风险处置和草案来自同一个已提交快照。
        query = (
            select(Review, Document, Workflow, ReviewExtraction, ReviewRiskSnapshot, ReviewAgentRun, ReviewRevision)
            .options(defer(Document.original))
            .join(Document, Document.id == Review.document_id)
            .outerjoin(Workflow, Workflow.review_id == Review.id)
            .outerjoin(ReviewExtraction, ReviewExtraction.review_id == Review.id)
            .outerjoin(ReviewRiskSnapshot, ReviewRiskSnapshot.review_id == Review.id)
            .outerjoin(ReviewAgentRun, ReviewAgentRun.review_id == Review.id)
            .outerjoin(ReviewRevision, ReviewRevision.review_id == Review.id)
            .where(Review.id == str(review_id))
        )
        with Session(engine) as db:
            row = db.execute(query).one_or_none()
            if row is None:
                raise failure(404, "找不到审查记录，请返回工作台。")
            review, document, workflow, extraction, snapshot, agents, revision = row
            if workflow and workflow.status in ACTIVE:
                return {"status": "pending", "message": "审查仍在进行，结束后可预览报告。"}
            if extraction is None and snapshot is None:
                return {"status": "unavailable", "message": "此审查记录尚无可导出的分析结果。"}

            nodes = workflow.snapshot["nodes"] if workflow else {}
            drafts = revisions_view(snapshot, revision.payload)["revisions"] if snapshot and revision else []
            return {
                "status": "available",
                "review": review_detail(review, document, workflow is not None),
                "workflow_status": workflow.status if workflow else None,
                "extraction": extraction.payload if extraction else {
                    "status": "unavailable",
                    "message": nodes.get("elements", {}).get("summary") or "此审查记录尚无提取结果。",
                },
                "risks": read_snapshot(snapshot) if snapshot else {
                    "status": "unavailable",
                    "message": nodes.get("rules", {}).get("summary") or "此审查记录尚无风险审查结果。",
                },
                "enhancement": agents.payload.get("message") if agents else None,
                "drafts": {entry["risk_id"]: entry["draft"] for entry in drafts if entry["draft"] is not None},
            }

    return router
