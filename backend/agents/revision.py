"""按需条款修订智能体：用 LangGraph 编排上下文读取、示范条款检索、受控生成与依据组装。"""
import asyncio
from datetime import datetime, timezone
import logging
from pathlib import Path
from time import monotonic
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from backend.cloud import Operation, SensitiveValues
from backend.cloud.service import build_cloud_client
from contract_nlp.clauses import line_segments

from .cloud_call import complete_guarded
from .failures import message_for, normalize_reason
from .limits import REVISION_LIMITS
from .revision_support import (
    MAX_REVISION_CITATIONS, build_basis, build_outbound_fragments, citation_for,
    evidence_text, finding_view, query_for, risk_sources_summary, select_anchor,
)
from .tools import AgentDeadlineExceeded, AgentSignal, AgentToolError, AgentToolbox
from .validation import InvalidModelOutput, validate_revision_output


logger = logging.getLogger(__name__)
MESSAGES = {
    "disabled": "未开启云端增强，条款修订未执行，未发送任何内容。",
    "missing_key": "未检测到本机 DEEPSEEK_API_KEY，条款修订未发送任何内容；请配置密钥后重试。",
    "unknown_pricing": "尚未配置有效期内已核验的云端计价，条款修订未发送任何内容；请核对官方计价后重试。",
    "unsafe_fragments": "合同原文片段未通过本地脱敏校验，条款修订未发送任何内容；请人工修改。",
    "timeout": "云端条款修订超时或超出总时长限制，未生成修订草案；请稍后重试或人工修改。",
    "request_failed": "云端条款修订调用失败，未生成修订草案；请稍后重试或人工修改。",
    "invalid_response": "云端返回格式不符合约定，条款修订未完成；请重试或人工修改。",
    "invalid_output": "模型输出未通过结构化校验，已丢弃，未生成修订草案；请重试或人工修改。",
    "invalid_anchor": "风险证据锚点与合同原文不一致或缺失，无法生成修订草案；请重新审查。",
    "unsupported_risk": "缺失条款风险没有可定位的替换原文，暂不支持自动生成修订草案；请人工补充约定。",
    "unavailable": "云端增强当前不可用，条款修订未执行，未发送任何内容；请稍后重试。",
    "tool_error": "条款修订本地工具调用失败，未生成修订草案；请重试。",
}
NON_RETRYABLE = frozenset({"disabled", "unsafe_fragments", "invalid_anchor", "unsupported_risk"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def revision_failure(reason: str, *, detail: str | None = None, message: str | None = None,
                     audit: list | None = None, model_calls: int = 0, tool_calls: int = 0) -> dict:
    normalized = normalize_reason(reason)
    text = message or message_for(MESSAGES, normalized)
    retryable = normalized not in NON_RETRYABLE
    return {
        "status": "failed", "reason": normalized, "detail": detail, "message": text,
        "draft": None,
        "error": {
            "code": normalized, "detail": detail, "message": text, "retryable": retryable,
        },
        "model_calls": model_calls, "tool_calls": tool_calls, "audit": audit or [],
    }


class RevisionState(TypedDict, total=False):
    anchor: dict
    verification: list
    pending: bool
    citations: list
    retrieval: dict
    validated: dict
    failure: dict
    result: dict


class RevisionRunner:
    """持有单次修订的阶段状态、工具箱与 LangGraph 节点。"""

    def __init__(
        self, *, review_id: str, body: str, contract_type: str, stance: str, risk: object,
        sensitive: SensitiveValues, storage_root: Path, searcher_loader, cloud_transport,
        cloud_timeout: float, limits=REVISION_LIMITS, stop_check=None, poll_control=None,
    ):
        self.review_id = review_id
        self.body = body
        self.contract_type = contract_type
        self.stance = stance
        self.risk = risk
        self.sensitive = sensitive
        self.storage_root = storage_root
        self.searcher_loader = searcher_loader
        self.cloud_transport = cloud_transport
        self.cloud_timeout = cloud_timeout
        self.limits = limits
        self.started = monotonic()
        self.deadline = self.started + limits.timeout_seconds
        self.stop_check = stop_check or (lambda: None)
        self.poll_control = poll_control or self.stop_check
        self.audit: list[dict] = []
        self.model_calls = 0
        self.anchor: dict | None = None
        self.summaries: list[dict] = []
        self.pending = True
        self.searcher_cache: dict = {"searcher": None}
        self.toolbox = AgentToolbox(
            "revision",
            {
                "read_revision_context": self._read_revision_context,
                "search_model_clauses": self._search,
                "get_knowledge_item": self._get_item,
            },
            max_calls=limits.tool_calls, deadline=self.deadline, audit=self.audit,
        )
        self.graph = build_revision_graph(self)

    def _read_revision_context(self) -> dict:
        anchor = self.anchor or {}
        line_count = sum(
            1 for start, end, _ in line_segments(self.body)
            if start <= anchor.get("start", -1) and anchor.get("end", -1) <= end
        )
        return {
            "anchor": dict(anchor), "line_count": line_count,
            "source_count": len(self.summaries), "pending_review": self.pending,
            "verification_statuses": sorted({
                item.get("status", "unverified")
                for item in self.summaries if isinstance(item, dict)
            }),
        }

    def _searcher(self):
        searcher = self.searcher_cache.get("searcher")
        if searcher is None:
            searcher = self.searcher_loader()
            self.searcher_cache["searcher"] = searcher
        return searcher

    def _search(self, query, contract_type, limit):
        return self._searcher().search(
            query, mode="hybrid", category="model_clause",
            contract_type=contract_type, limit=limit,
        )

    def _get_item(self, item_id):
        return self._searcher().get_item(item_id)

    # ---- LangGraph 节点 ----

    def node_context(self, state: RevisionState) -> RevisionState:
        if state.get("failure"):
            return {}
        self.stop_check()
        if not isinstance(self.risk, dict):
            return {"failure": {"reason": "invalid_anchor"}}
        anchor, anchor_reason = select_anchor(self.risk, self.body)
        if anchor is None:
            return {"failure": {"reason": anchor_reason or "invalid_anchor"}}
        self.anchor = anchor
        self.summaries, self.pending = risk_sources_summary(self.risk)
        self.toolbox.call("read_revision_context")
        fragments, fragment_error = build_outbound_fragments(
            anchor, self.stance, self.sensitive, self.summaries, [],
        )
        # 先检查立场与锚点脱敏边界，无需检索即可判定不安全的锚点。
        if fragments is None and fragment_error in {"anchor_unsafe"}:
            return {"failure": {"reason": "unsafe_fragments", "detail": fragment_error}}
        return {
            "anchor": anchor, "verification": self.summaries, "pending": self.pending,
        }

    def node_retrieval(self, state: RevisionState) -> RevisionState:
        if state.get("failure"):
            return {}
        citations: list[dict] = []
        retrieval: dict = {"status": "skipped", "version": None, "note": "未检索示范条款依据。"}
        if self.limits.model_calls > 0:
            self.stop_check()
            try:
                query = query_for(self.risk, state["anchor"])
                knowledge_type = (
                    self.contract_type if self.contract_type in {"sale", "service", "lease"} else None
                )
                candidates = self.toolbox.call(
                    "search_model_clauses", query=query, contract_type=knowledge_type, limit=3,
                )
                version = getattr(getattr(self.searcher_cache["searcher"], "verified", None), "version", None)
                retrieval = {
                    "status": "completed", "version": version,
                    "note": "已检索示范条款并核对可回查来源。" if candidates else "未检索到可回查的示范条款依据。",
                }
                finding = finding_view(self.risk, state["anchor"])
                context = evidence_text(self.risk, state["anchor"], self.body)
                for snapshot in candidates[:MAX_REVISION_CITATIONS]:
                    if not isinstance(snapshot, dict):
                        continue
                    item_id = snapshot.get("id")
                    if not isinstance(item_id, str) or not item_id:
                        continue
                    try:
                        real = self.toolbox.call("get_knowledge_item", item_id=item_id)
                    except (AgentDeadlineExceeded, AgentSignal):
                        raise
                    except Exception:
                        continue
                    citation = citation_for(
                        real, snapshot, item_id, self.contract_type, finding, context,
                    )
                    if citation is not None:
                        citations.append(citation)
            except (AgentDeadlineExceeded, AgentSignal):
                raise
            except AgentToolError as error:
                retrieval = {
                    "status": "failed", "version": None,
                    "note": "条款修订工具调用受限，未取得示范条款依据。",
                }
                logger.info("条款修订 review=%s retrieval_limited=%s", self.review_id, type(error).__name__)
            except Exception as error:
                retrieval = {
                    "status": "failed", "version": None,
                    "note": "法律知识库不可用，未取得示范条款依据。",
                }
                logger.info("条款修订 review=%s retrieval_error=%s", self.review_id, type(error).__name__)
        return {"citations": citations, "retrieval": retrieval}

    def node_generate(self, state: RevisionState) -> RevisionState:
        if state.get("failure"):
            return {}
        anchor = state["anchor"]
        citations = state.get("citations", [])
        fragments, fragment_error = build_outbound_fragments(
            anchor, self.stance, self.sensitive, state.get("verification", []), citations,
        )
        if fragments is None:
            reason = "unsafe_fragments" if fragment_error in {"anchor_unsafe", "context_unsafe"} else "invalid_anchor"
            return {"failure": {"reason": reason, "detail": fragment_error}}
        if self.limits.model_calls <= 0:
            return {"failure": {"reason": "tool_error", "message": "条款修订未配置模型调用额度。"}}
        self.stop_check()
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise AgentDeadlineExceeded("条款修订超出总时长限制")
        client = build_cloud_client(
            Path(self.storage_root), enabled=True, timeout=self.cloud_timeout,
            transport=self.cloud_transport,
        )
        call_started = monotonic()
        result, guard_failure = asyncio.run(complete_guarded(
            client, Operation.REVISION, fragments, self.sensitive, remaining,
            self.poll_control, cancel_message="条款修订已取消。",
        ))
        self.model_calls = 1
        status = result.status if result is not None else guard_failure
        self.audit.append({
            "kind": "model", "agent": "revision", "seq": self.model_calls, "operation": "revision",
            "status": status, "elapsed_ms": max(0, round((monotonic() - call_started) * 1000)),
            "fragment_count": len(fragments), "fragment_chars": sum(map(len, fragments)),
        })
        if status != "ok":
            logger.info("条款修订 review=%s status=failed reason=%s calls=%s", self.review_id, status, self.model_calls)
            return {"failure": {"reason": status}}
        try:
            validated = validate_revision_output(result.content, self.body, anchor)
        except InvalidModelOutput as error:
            logger.info("条款修订 review=%s status=failed reason=invalid_output detail=%s",
                        self.review_id, error.detail)
            return {"failure": {"reason": "invalid_output", "detail": error.detail}}
        return {"validated": validated}

    def node_basis(self, state: RevisionState) -> RevisionState:
        failure = state.get("failure")
        if failure:
            return {"result": revision_failure(
                failure.get("reason", "request_failed"), detail=failure.get("detail"),
                message=failure.get("message"), audit=self.audit,
                model_calls=self.model_calls, tool_calls=self.toolbox.calls,
            )}
        anchor = state["anchor"]
        citations = state.get("citations", [])
        retrieval = state.get("retrieval", {"status": "skipped", "version": None, "note": "未检索示范条款依据。"})
        validated = state["validated"]
        basis = build_basis(
            anchor, self.risk, citations, retrieval,
            state.get("verification", []), state.get("pending", True),
        )
        draft = {
            "source": "条款修订智能体",
            "generated_at": _now(),
            "suggestion": {
                "start": anchor["start"], "end": anchor["end"], "text": anchor["text"],
                "replacement": validated["replacement"],
            },
            "reason": validated["reason"],
            "impact": validated["impact"],
            "basis": basis,
            "model_calls": self.model_calls,
            "tool_calls": self.toolbox.calls,
        }
        logger.info("条款修订 review=%s status=completed basis=%s citations=%s",
                    self.review_id, basis["status"], len(citations))
        return {"result": {
            "status": "completed", "reason": None, "detail": None,
            "message": "已生成条款修订草案，请核对原文差异与依据后决定是否采纳。",
            "draft": draft, "error": None, "model_calls": self.model_calls,
            "tool_calls": self.toolbox.calls, "audit": self.audit,
        }}


def run_revision_stage(
    *, review_id: str, body: str, contract_type: str, stance: str, risk: dict,
    sensitive: SensitiveValues, storage_root: Path, searcher_loader, cloud_transport,
    cloud_timeout: float, limits=REVISION_LIMITS, stop_check=None, poll_control=None,
) -> dict:
    runner = RevisionRunner(
        review_id=review_id, body=body, contract_type=contract_type, stance=stance, risk=risk,
        sensitive=sensitive, storage_root=storage_root, searcher_loader=searcher_loader,
        cloud_transport=cloud_transport, cloud_timeout=cloud_timeout, limits=limits,
        stop_check=stop_check, poll_control=poll_control,
    )
    try:
        final = runner.graph.invoke({})
        result = final.get("result") if isinstance(final, dict) else None
        if not isinstance(result, dict):
            raise RuntimeError("修订图未返回终态结果")
        return result
    except AgentDeadlineExceeded:
        logger.info("条款修订 review=%s status=failed reason=timeout", review_id)
        return revision_failure(
            "timeout", audit=runner.audit, model_calls=runner.model_calls,
            tool_calls=runner.toolbox.calls,
            message="条款修订超出总时长限制，未生成修订草案；请稍后重试或人工修改。",
        )
    except AgentSignal as signal:
        logger.info("条款修订 review=%s status=failed reason=%s", review_id, type(signal).__name__)
        return revision_failure(
            signal.status if signal.status in {"timeout", "request_failed"} else "request_failed",
            message=signal.message, audit=runner.audit, model_calls=runner.model_calls,
            tool_calls=runner.toolbox.calls,
        )
    except AgentToolError:
        logger.info("条款修订 review=%s status=failed reason=tool_error", review_id)
        return revision_failure(
            "tool_error", audit=runner.audit, model_calls=runner.model_calls,
            tool_calls=runner.toolbox.calls,
        )


def build_revision_graph(runner):
    graph = StateGraph(RevisionState)
    graph.add_node("context", runner.node_context)
    graph.add_node("retrieval", runner.node_retrieval)
    graph.add_node("generate", runner.node_generate)
    graph.add_node("basis", runner.node_basis)
    graph.add_edge(START, "context")
    graph.add_edge("context", "retrieval")
    graph.add_edge("retrieval", "generate")
    graph.add_edge("generate", "basis")
    graph.add_edge("basis", END)
    return graph.compile()
