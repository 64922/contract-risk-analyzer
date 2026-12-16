"""风险快照与审查记录内的处置接口。"""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.api_errors import failure
from backend.models import Review, ReviewRiskSnapshot, Workflow
from backend.review_risks import read_snapshot
from backend.revisions import agent_adoption, completed_revision_draft, local_adoption
from backend.workflow import ACTIVE, now


class Decision(BaseModel):
    state: Literal["pending", "ignored", "adopted"]
    expected_revision: int = Field(ge=0, strict=True)


def risk_router(worker):
    router = APIRouter(prefix="/api/reviews/{review_id}/risks")

    @router.get("")
    def read_risks(review_id: UUID):
        key = str(review_id)
        with Session(worker.engine) as db:
            if db.get(Review, key) is None:
                raise failure(404, "找不到审查记录，请返回工作台。")
            snapshot = db.get(ReviewRiskSnapshot, key)
            if snapshot is not None:
                return read_snapshot(snapshot)
            workflow = db.get(Workflow, key)
            if workflow and workflow.status in ACTIVE:
                return {"status": "pending", "message": "正在等待风险融合结果。"}
            return {"status": "unavailable", "message": "此审查记录尚无风险审查结果。"}

    @router.put("/{risk_id}/state")
    def update_state(review_id: UUID, risk_id: str, change: Decision):
        with worker.transaction() as db:
            key = str(review_id)
            snapshot = db.get(ReviewRiskSnapshot, key)
            risk = next((item for item in snapshot.payload["risks"] if item["id"] == risk_id), None) if snapshot else None
            if risk is None:
                raise failure(404, "找不到此审查记录中的风险。")
            current = snapshot.decisions.get(risk_id, {"state": "pending", "revision": 0, "adoption": None})
            if current["state"] == change.state:
                return read_snapshot(snapshot)
            if current["revision"] != change.expected_revision:
                raise failure(409, "风险处理状态已变更，请重新读取后重试。")
            adoption = current["adoption"]
            if change.state == "adopted":
                draft = completed_revision_draft(db, key, risk_id)
                if draft is not None:
                    adoption = agent_adoption(draft, now())
                elif risk.get("suggestion") is not None:
                    adoption = local_adoption(risk["suggestion"], now())
                else:
                    raise failure(409, "此风险暂无可采纳的修改建议。")
            snapshot.decisions = snapshot.decisions | {risk_id: {
                "state": change.state, "revision": current["revision"] + 1, "adoption": adoption,
            }}
            result = read_snapshot(snapshot)
            db.get(Review, key).pending_count = result["pending_count"]
            return result

    return router
