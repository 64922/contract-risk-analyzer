"""按需条款修订草案的生成、读取与处理记录接口。"""
import logging
from pathlib import Path
from threading import Lock
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from backend.agents.revision import revision_failure, run_revision_stage
from backend.api_errors import failure
from backend.knowledge_runtime import KnowledgeRepository
from backend.models import Document, Review, ReviewRiskSnapshot, Workflow
from backend.revisions import (
    get_revision_entry, read_revision_payload, revision_entry, revisions_view, save_revision_entry,
)
from backend.sensitive import review_sensitive_values
from backend.workflow import ACTIVE, now


logger = logging.getLogger(__name__)
_ERROR_STATUS = {
    "disabled": 409, "unsafe_fragments": 422, "invalid_anchor": 409, "unsupported_risk": 409,
    "missing_key": 503, "unknown_pricing": 503, "timeout": 504, "request_failed": 502,
    "invalid_response": 502, "invalid_output": 502, "unavailable": 503, "tool_error": 503,
}


class RevisionService:
    """串行处理同一风险的按需修订请求，禁止重复创建云调用与重复记录。"""

    def __init__(self, worker):
        self.worker = worker
        self.knowledge = KnowledgeRepository(
            Path(worker.knowledge_root), embedder=worker.knowledge_embedder,
        )
        self._locks: dict[tuple[str, str, str], Lock] = {}
        self._locks_guard = Lock()

    def _lock_for(self, review_id: str, risk_id: str) -> Lock:
        key = (str(self.worker.database), review_id, risk_id)
        with self._locks_guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = Lock()
                self._locks[key] = lock
            return lock

    def _get_searcher(self):
        return self.knowledge.get()

    @staticmethod
    def _http_error(error: dict):
        code = error.get("code") if isinstance(error.get("code"), str) else "request_failed"
        message = error.get("message") if isinstance(error.get("message"), str) else "条款修订失败，请重试。"
        return failure(
            _ERROR_STATUS.get(code, 502), message, retryable=bool(error.get("retryable", True)),
            code=code, detail=error.get("detail") if isinstance(error.get("detail"), str) else None,
        )

    @staticmethod
    def _decision(snapshot, risk_id: str) -> dict:
        decisions = snapshot.decisions if isinstance(snapshot.decisions, dict) else {}
        decision = decisions.get(risk_id)
        if not isinstance(decision, dict):
            return {"state": "pending", "revision": 0, "adoption": None}
        return decision

    def generate(self, review_id: str, risk_id: str) -> dict:
        started_at = now()
        with self._lock_for(review_id, risk_id):
            with Session(self.worker.engine) as db:
                review = db.get(Review, review_id)
                if review is None:
                    raise failure(404, "找不到审查记录，请返回工作台。")
                snapshot = db.get(ReviewRiskSnapshot, review_id)
                if snapshot is None:
                    workflow = db.get(Workflow, review_id)
                    if workflow is not None and workflow.status in ACTIVE:
                        raise failure(409, "风险结果尚未生成完成，请稍后重试。")
                    raise failure(409, "此审查记录尚无风险结果，无法生成修订草案。")
                risks = snapshot.payload.get("risks", []) if isinstance(snapshot.payload, dict) else []
                risk = next((item for item in risks if isinstance(item, dict) and item.get("id") == risk_id), None)
                if risk is None:
                    raise failure(404, "找不到此审查记录中的风险。")
                decision = self._decision(snapshot, risk_id)
                payload = read_revision_payload(db, review_id)
                persisted = get_revision_entry(payload, risk_id)
                if persisted and persisted.get("status") == "completed" and isinstance(persisted.get("draft"), dict):
                    return revision_entry(risk, decision, persisted)
                if (
                    persisted and isinstance(persisted.get("updated_at"), str)
                    and persisted["updated_at"] >= started_at
                ):
                    if persisted.get("status") == "failed" and isinstance(persisted.get("error"), dict):
                        raise self._http_error(persisted["error"])
                    return revision_entry(risk, decision, persisted)
                previous_attempts = int(persisted.get("attempts", 0)) if persisted else 0
                cloud_enabled = bool(review.cloud_enabled)
                if not cloud_enabled:
                    stage = revision_failure("disabled")
                else:
                    document = db.scalar(
                        select(Document).options(defer(Document.original))
                        .where(Document.id == review.document_id)
                    )
                    if document is None:
                        raise failure(404, "合同不可用，无法生成修订草案。")
                    context = {
                        "body": document.body, "contract_type": review.contract_type,
                        "stance": review.stance,
                        "sensitive": review_sensitive_values(review),
                    }
                    risk_copy = dict(risk)
            if cloud_enabled:
                stage = run_revision_stage(
                    review_id=review_id, body=context["body"], contract_type=context["contract_type"],
                    stance=context["stance"], risk=risk_copy, sensitive=context["sensitive"],
                    storage_root=self.worker.storage_root, searcher_loader=self._get_searcher,
                    cloud_transport=self.worker.cloud_transport, cloud_timeout=self.worker.cloud_timeout,
                )
            with self.worker.transaction() as db:
                if db.get(Review, review_id) is None:
                    raise failure(404, "找不到审查记录，请返回工作台。")
                snapshot = db.get(ReviewRiskSnapshot, review_id)
                current_risk = None
                if snapshot is not None and isinstance(snapshot.payload, dict):
                    current_risk = next((
                        item for item in snapshot.payload.get("risks", [])
                        if isinstance(item, dict) and item.get("id") == risk_id
                    ), None)
                if current_risk is None:
                    raise failure(409, "风险结果已更新，请刷新后重试。")
                completed = stage["status"] == "completed" and isinstance(stage.get("draft"), dict)
                entry = {
                    "status": "completed" if completed else "failed",
                    "draft": stage["draft"] if completed else None,
                    "error": None if completed else stage.get("error"),
                    "attempts": previous_attempts + 1,
                    "updated_at": now(),
                    "audit": stage.get("audit", []),
                    "model_calls": int(stage.get("model_calls", 0)),
                    "tool_calls": int(stage.get("tool_calls", 0)),
                }
                save_revision_entry(db, review_id, risk_id, entry)
                response_entry = revision_entry(
                    current_risk, self._decision(snapshot, risk_id), entry,
                )
            if stage["status"] == "completed":
                logger.info("条款修订完成 review=%s basis=%s", review_id,
                            stage["draft"].get("basis", {}).get("status"))
                return response_entry
            logger.info("条款修订未完成 review=%s reason=%s", review_id, stage.get("reason"))
            raise self._http_error(entry["error"] or {
                "code": "request_failed", "message": "条款修订失败，请重试。", "retryable": True,
            })


def revision_router(worker) -> APIRouter:
    router = APIRouter(prefix="/api/reviews/{review_id}")
    service = RevisionService(worker)

    @router.get("/revisions")
    def read_revisions(review_id: UUID):
        key = str(review_id)
        with Session(worker.engine) as db:
            if db.get(Review, key) is None:
                raise failure(404, "找不到审查记录，请返回工作台。")
            snapshot = db.get(ReviewRiskSnapshot, key)
            if snapshot is None:
                workflow = db.get(Workflow, key)
                if workflow is not None and workflow.status in ACTIVE:
                    return {"status": "pending", "message": "正在等待风险融合结果。", "revisions": []}
                return {"status": "unavailable", "message": "此审查记录尚无风险审查结果。", "revisions": []}
            return revisions_view(snapshot, read_revision_payload(db, key))

    @router.post("/risks/{risk_id}/revision")
    def generate_revision(review_id: UUID, risk_id: str):
        return service.generate(str(review_id), risk_id)

    return router
