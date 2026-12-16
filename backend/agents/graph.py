"""使用 LangGraph 真实图编排语义审查、融合、检索与依据核验节点。"""
from copy import deepcopy
import logging
from pathlib import Path
from time import monotonic
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from backend.knowledge_runtime import KnowledgeRepository
from backend.models import (
    Document, Review, ReviewAgentRun, ReviewExtraction, ReviewRiskSnapshot, ReviewRuleRun, Workflow,
)
from backend.review_risks import persist_snapshot
from backend.sensitive import review_sensitive_values

from .review_context import summarize_local_review_context

from .retrieval import run_retrieval_stage
from .semantics import run_semantic_stage
from .store import read_agent_payload, save_stage, save_summary
from .tools import AgentSignal
from .verification import (
    apply_verification_to_snapshot, run_verification_stage, summarize_agent_run,
)


logger = logging.getLogger(__name__)
AGENT_NODES = ("semantics", "merge", "retrieval", "verification")
CLOUD_REASONS = {
    "semantics": "未开启云端增强，跳过语义审查。",
    "retrieval": "未开启云端增强，跳过依据检索。",
    "verification": "未开启云端增强，跳过依据核验。",
}


class AgentGraphState(TypedDict, total=False):
    semantic: dict
    retrieval: dict
    verification: dict


def _now_elapsed(started: float | None) -> int | None:
    return None if started is None else max(0, round((monotonic() - started) * 1000))


def _is_legacy_skipped(summary: str) -> bool:
    return any(marker in (summary or "") for marker in ("尚未接入", "旧版本"))


class WorkflowAgentRunner:
    """把工作流节点的状态持久化与受控智能体连接起来，图节点只做本阶段工作。"""

    def __init__(self, worker, review_id: str):
        self.worker = worker
        self.review_id = review_id
        self.engine = worker.engine
        self.storage_root = worker.storage_root
        self.knowledge_root = worker.knowledge_root
        self.knowledge_embedder = worker.knowledge_embedder
        self.cloud_transport = worker.cloud_transport
        self.cloud_timeout = worker.cloud_timeout
        self.knowledge = KnowledgeRepository(
            Path(self.knowledge_root), embedder=self.knowledge_embedder,
        )
        self.graph = build_agent_graph(self)

    # ---- 控制与快照 ----

    def stop_check(self) -> None:
        with Session(self.engine) as db:
            workflow = db.get(Workflow, self.review_id)
            if workflow is not None and workflow.status == "cancelling":
                raise AgentSignal("cancelled", "审查已取消。")
        if self.worker.stopping.is_set():
            raise AgentSignal("failed", "本机服务停止，当前步骤未完成。")

    def _check_in_tx(self, db, workflow, message: str = "本机服务停止，后续步骤未执行。") -> None:
        if workflow is None:
            raise AgentSignal("failed", "审查任务不存在。")
        if workflow.status == "cancelling":
            raise AgentSignal("cancelled", "审查已取消。")
        if self.worker.stopping.is_set():
            raise AgentSignal("failed", message)

    def _begin_node(self, name: str) -> str:
        from backend.workflow import publish

        with self.worker.transaction() as db:
            workflow = db.get(Workflow, self.review_id)
            if workflow is None:
                return "missing"
            self._check_in_tx(db, workflow)
            snapshot = deepcopy(workflow.snapshot)
            node = snapshot["nodes"][name]
            if node["status"] == "completed":
                return "completed"
            if node["status"] == "skipped" and name != "merge" and not _is_legacy_skipped(node.get("summary", "")):
                return "skipped"
            node.update(status="running", summary="", elapsed_ms=None)
            publish(db, workflow, snapshot, "running")
            return "run"

    def _skip_node(self, name: str, summary: str, db_callback=None) -> None:
        from backend.workflow import publish

        with self.worker.transaction() as db:
            workflow = db.get(Workflow, self.review_id)
            if workflow is None:
                return
            self._check_in_tx(db, workflow)
            snapshot = deepcopy(workflow.snapshot)
            node = snapshot["nodes"][name]
            changed = node["status"] != "completed"
            if node["status"] == "waiting":
                node.update(status="skipped", summary=summary, elapsed_ms=None)
            if db_callback is not None:
                db_callback(db)
            if changed:
                publish(db, workflow, snapshot, "running")

    def _finish_node(self, name: str, status: str, summary: str, started: float, db_callback=None) -> None:
        from backend.workflow import publish

        with self.worker.transaction() as db:
            workflow = db.get(Workflow, self.review_id)
            if workflow is None:
                return
            if workflow.status == "cancelling":
                raise AgentSignal("cancelled", "审查已取消。")
            if self.worker.stopping.is_set():
                raise AgentSignal("failed", "本机服务停止，当前步骤未完成。")
            snapshot = deepcopy(workflow.snapshot)
            node = snapshot["nodes"][name]
            node.update(
                status=status, summary=summary,
                elapsed_ms=None if status == "skipped" else _now_elapsed(started),
            )
            if db_callback is not None:
                db_callback(db)
            publish(db, workflow, snapshot, "running")

    # ---- 数据与检索 ----

    def _context(self) -> dict:
        with Session(self.engine) as db:
            review = db.get(Review, self.review_id)
            if review is None:
                raise AgentSignal("failed", "审查任务不存在。")
            document = db.scalar(
                select(Document).options(defer(Document.original)).where(Document.id == review.document_id)
            )
            if document is None:
                raise AgentSignal("failed", "合同不可用。")
            return {
                "body": document.body, "parsed": document.parsed,
                "cloud_enabled": bool(review.cloud_enabled),
                "contract_type": review.contract_type, "stance": review.stance,
                "sensitive": review_sensitive_values(review),
            }

    def _node_state(self, name: str) -> dict:
        with Session(self.engine) as db:
            workflow = db.get(Workflow, self.review_id)
            if workflow is None:
                return {"status": "waiting", "summary": "", "elapsed_ms": None}
            return dict(workflow.snapshot["nodes"][name])

    def _agent_payload(self) -> dict | None:
        with Session(self.engine) as db:
            return read_agent_payload(db, self.review_id)

    def local_review_context(self) -> dict:
        with Session(self.engine) as db:
            run = db.get(ReviewRuleRun, self.review_id)
            extraction = db.get(ReviewExtraction, self.review_id)
            return summarize_local_review_context(
                run.payload if run is not None else None,
                extraction.payload if extraction is not None else None,
            )

    def get_searcher(self):
        return self.knowledge.get()

    # ---- LangGraph 节点 ----

    def node_semantics(self, state: AgentGraphState) -> AgentGraphState:
        context = self._context()
        node_state = self._node_state("semantics")
        if node_state["status"] == "completed":
            payload = self._agent_payload() or {}
            return {"semantic": payload.get("semantic", {"status": "completed", "message": node_state["summary"]})}
        if node_state["status"] == "skipped":
            if not context["cloud_enabled"] or not _is_legacy_skipped(node_state["summary"]):
                payload = self._agent_payload() or {}
                stage = payload.get("semantic")
                if stage is None:
                    stage = {
                        "status": "skipped", "reason": "cloud_disabled",
                        "message": "未开启云端增强，跳过语义审查，仅保留本地规则结果。",
                        "findings": [], "rejected": {"count": 0, "reasons": {}},
                        "filtered_by_stance": 0, "raw_count": 0, "model_calls": 0,
                        "tool_calls": 0, "audit": [],
                    }
                return {"semantic": stage}
        if not context["cloud_enabled"]:
            stage = {
                "status": "skipped", "reason": "cloud_disabled",
                "message": "未开启云端增强，跳过语义审查，仅保留本地规则结果。",
                "findings": [], "rejected": {"count": 0, "reasons": {}},
                "filtered_by_stance": 0, "raw_count": 0, "model_calls": 0,
                "tool_calls": 0, "audit": [],
            }
            self._skip_node(
                "semantics", CLOUD_REASONS["semantics"],
                db_callback=lambda db: save_stage(db, self.review_id, False, "semantic", stage),
            )
            return {"semantic": stage}
        self._begin_node("semantics")
        started = monotonic()
        stage = run_semantic_stage(
            review_id=self.review_id, body=context["body"], stance=context["stance"],
            sensitive=context["sensitive"], storage_root=self.storage_root,
            cloud_transport=self.cloud_transport, cloud_timeout=self.cloud_timeout,
            stop_check=self.stop_check, poll_control=self.stop_check,
            local_context_loader=self.local_review_context,
        )

        def persist(db):
            save_stage(db, self.review_id, True, "semantic", stage)

        status = "completed" if stage["status"] == "completed" else "failed"
        self._finish_node("semantics", status, stage["message"], started, db_callback=persist)
        return {"semantic": stage}

    def node_merge(self, state: AgentGraphState) -> AgentGraphState:
        from backend.workflow import publish

        context = self._context()
        node_state = self._node_state("merge")
        if node_state["status"] == "completed":
            return state
        status = self._begin_node("merge")
        if status in {"completed", "missing"}:
            return state
        started = monotonic()
        self.stop_check()
        with self.worker.transaction() as db:
            workflow = db.get(Workflow, self.review_id)
            if workflow is None:
                return state
            self._check_in_tx(db, workflow, "本机服务停止，当前步骤未完成。")
            review = db.get(Review, self.review_id)
            run = db.get(ReviewRuleRun, self.review_id)
            if review is None or run is None:
                raise AgentSignal("failed", "未找到风险融合所需的审查或规则结果。")
            document = db.execute(select(Document.body, Document.parsed).where(
                Document.id == review.document_id,
            )).one()
            semantic = state.get("semantic")
            if semantic is None:
                payload = read_agent_payload(db, self.review_id) or {}
                semantic = payload.get("semantic", {})
            findings = semantic.get("findings", []) if context["cloud_enabled"] else []
            try:
                merged = persist_snapshot(db, review, document.body, run.payload, document.parsed, findings)
            except (KeyError, TypeError, ValueError, IndexError) as error:
                logger.warning("风险融合失败 %s %s", self.review_id, type(error).__name__)
                raise AgentSignal("failed", "风险证据或修改建议与原文不一致。") from None
            summary = (
                f'已融合 {len(merged.payload["risks"])} 项风险，'
                f'其中高风险 {merged.payload["high_count"]} 项。'
            )
            snapshot = deepcopy(workflow.snapshot)
            snapshot["nodes"]["merge"].update(
                status="completed", summary=summary, elapsed_ms=_now_elapsed(started),
            )
            publish(db, workflow, snapshot, "running")
        return state

    def node_retrieval(self, state: AgentGraphState) -> AgentGraphState:
        context = self._context()
        semantic = state.get("semantic")
        if semantic is None:
            payload = self._agent_payload() or {}
            semantic = payload.get("semantic", {})
        node_state = self._node_state("retrieval")
        if node_state["status"] == "completed":
            payload = self._agent_payload() or {}
            return {"retrieval": payload.get("retrieval", {"status": "completed", "message": node_state["summary"]})}
        if node_state["status"] == "skipped" and not (
            context["cloud_enabled"] and _is_legacy_skipped(node_state["summary"])
        ):
            payload = self._agent_payload() or {}
            stage = payload.get("retrieval")
            if stage is None:
                stage = {
                    "status": "skipped", "reason": "cloud_disabled",
                    "message": "未开启云端增强，跳过依据检索。",
                    "version": None, "mode": "hybrid", "items": [], "by_finding": {},
                    "queries": [], "tool_calls": 0, "audit": [],
                }
            return {"retrieval": stage}
        if not context["cloud_enabled"]:
            stage = {
                "status": "skipped", "reason": "cloud_disabled",
                "message": "未开启云端增强，跳过依据检索。",
                "version": None, "mode": "hybrid", "items": [], "by_finding": {},
                "queries": [], "tool_calls": 0, "audit": [],
            }
            self._skip_node(
                "retrieval", CLOUD_REASONS["retrieval"],
                db_callback=lambda db: save_stage(db, self.review_id, False, "retrieval", stage),
            )
            return {"retrieval": stage}
        findings = semantic.get("findings") or []
        if not findings:
            reason = "no_semantic_findings" if semantic.get("status") == "completed" else "semantic_not_completed"
            message = (
                "语义审查未发现需核验的风险，跳过依据检索。" if reason == "no_semantic_findings"
                else "语义审查未完成，未执行依据检索；已保留本地规则结果。"
            )
            stage = {
                "status": "skipped", "reason": reason, "message": message,
                "version": None, "mode": "hybrid", "items": [], "by_finding": {},
                "queries": [], "tool_calls": 0, "audit": [],
            }
            self._skip_node(
                "retrieval", message,
                db_callback=lambda db: save_stage(db, self.review_id, True, "retrieval", stage),
            )
            return {"retrieval": stage}
        self._begin_node("retrieval")
        started = monotonic()
        stage = run_retrieval_stage(
            review_id=self.review_id, contract_type=context["contract_type"], semantic=semantic,
            searcher_loader=self.get_searcher, stop_check=self.stop_check,
        )

        def persist(db):
            save_stage(db, self.review_id, True, "retrieval", stage)

        status = "completed" if stage["status"] == "completed" else (
            "failed" if stage["status"] == "failed" else "skipped"
        )
        self._finish_node("retrieval", status, stage["message"], started, db_callback=persist)
        return {"retrieval": stage}

    def node_verification(self, state: AgentGraphState) -> AgentGraphState:
        context = self._context()
        payload = self._agent_payload() or {}
        semantic = state.get("semantic") or payload.get("semantic", {})
        retrieval = state.get("retrieval") or payload.get("retrieval", {})
        node_state = self._node_state("verification")
        if node_state["status"] == "completed":
            payload = self._agent_payload() or {}
            return {"verification": payload.get("verification", {"status": "completed", "message": node_state["summary"]})}
        if node_state["status"] == "skipped" and not (
            context["cloud_enabled"] and _is_legacy_skipped(node_state["summary"])
        ):
            payload = self._agent_payload() or {}
            stage = payload.get("verification")
            if stage is None:
                stage = {
                    "status": "skipped", "reason": "cloud_disabled",
                    "message": "未开启云端增强，跳过依据核验。",
                    "results": [], "tool_calls": 0, "audit": [],
                }
            return {"verification": stage}
        if not context["cloud_enabled"]:
            stage = {
                "status": "skipped", "reason": "cloud_disabled",
                "message": "未开启云端增强，跳过依据核验。",
                "results": [], "tool_calls": 0, "audit": [],
            }

            def persist_disabled(db):
                save_stage(db, self.review_id, False, "verification", stage)
                save_summary(
                    db, self.review_id, False, "disabled",
                    "未开启云端增强，已跳过语义审查、依据检索与依据核验，仅保留本地规则结果。",
                )

            self._skip_node("verification", CLOUD_REASONS["verification"], db_callback=persist_disabled)
            return {"verification": stage}
        findings = semantic.get("findings") or []
        if not findings and semantic.get("status") != "completed":
            stage = {
                "status": "skipped", "reason": "semantic_not_completed",
                "message": "语义审查未完成，未执行依据核验；相关来源标记待复核。",
                "results": [], "tool_calls": 0, "audit": [],
            }

            def persist_semantic_failed(db):
                save_stage(db, self.review_id, True, "verification", stage)
                current = read_agent_payload(db, self.review_id) or {}
                status, message, _ = summarize_agent_run(current)
                save_summary(db, self.review_id, True, status, message)
                review = db.get(Review, self.review_id)
                snapshot = db.get(ReviewRiskSnapshot, self.review_id)
                saved = read_agent_payload(db, self.review_id) or current
                apply_verification_to_snapshot(review, snapshot, saved)

            self._skip_node("verification", stage["message"], db_callback=persist_semantic_failed)
            return {"verification": stage}
        self._begin_node("verification")
        started = monotonic()
        stage = run_verification_stage(
            review_id=self.review_id, body=context["body"], contract_type=context["contract_type"],
            semantic=semantic, retrieval=retrieval, searcher_loader=self.get_searcher,
            stop_check=self.stop_check,
        )

        def persist_verification(db):
            current = save_stage(db, self.review_id, True, "verification", stage)
            status, message, _ = summarize_agent_run(current)
            save_summary(db, self.review_id, True, status, message)
            review = db.get(Review, self.review_id)
            snapshot = db.get(ReviewRiskSnapshot, self.review_id)
            saved = read_agent_payload(db, self.review_id) or current
            apply_verification_to_snapshot(review, snapshot, saved)

        status = "completed" if stage["status"] == "completed" else (
            "failed" if stage["status"] == "failed" else "skipped"
        )
        self._finish_node("verification", status, stage["message"], started, db_callback=persist_verification)
        return {"verification": stage}

    def run(self) -> None:
        self.graph.invoke({})


def build_agent_graph(runner: WorkflowAgentRunner):
    graph = StateGraph(AgentGraphState)
    graph.add_node("semantics", runner.node_semantics)
    graph.add_node("merge", runner.node_merge)
    graph.add_node("retrieval", runner.node_retrieval)
    graph.add_node("verification", runner.node_verification)
    graph.add_edge(START, "semantics")
    graph.add_edge("semantics", "merge")
    graph.add_edge("merge", "retrieval")
    graph.add_edge("retrieval", "verification")
    graph.add_edge("verification", END)
    return graph.compile()
