"""语义审查、依据检索与依据核验结果的读取接口。"""
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy.orm import Session

from backend.api_errors import failure
from backend.models import Review, ReviewAgentRun, Workflow
from backend.workflow import ACTIVE


def agent_router(worker) -> APIRouter:
    router = APIRouter(prefix="/api/reviews/{review_id}/agents")

    @router.get("")
    def read_agents(review_id: UUID):
        key = str(review_id)
        with Session(worker.engine) as db:
            if db.get(Review, key) is None:
                raise failure(404, "找不到审查记录，请返回工作台。")
            run = db.get(ReviewAgentRun, key)
            if run is not None:
                return run.payload
            workflow = db.get(Workflow, key)
            if workflow and workflow.status in ACTIVE:
                return {"status": "pending", "message": "正在等待语义审查与依据核验。"}
            return {"status": "unavailable", "message": "此审查记录尚无语义审查与依据核验结果。"}

    return router
