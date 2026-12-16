"""依据检索节点：只通过白名单检索工具访问本机混合知识库，并记录候选来源。"""
import logging
from time import monotonic

from .limits import MAX_QUERY_RESULTS, RETRIEVAL_LIMITS
from .tools import AgentDeadlineExceeded, AgentSignal, AgentToolError, AgentToolbox


logger = logging.getLogger(__name__)
_ITEM_FIELDS = (
    "id", "category", "title", "version", "body", "contract_types", "applicable_conditions",
    "clause_anchor", "source", "rank", "score", "keyword_rank", "vector_rank", "matched_by",
)


def _snapshot_item(item: dict) -> dict:
    result = {}
    for key in _ITEM_FIELDS:
        if key in item:
            result[key] = dict(item[key]) if key == "source" and isinstance(item[key], dict) else item[key]
    return result


def _query_for(finding: dict) -> str:
    anchors = finding.get("evidence", {}).get("anchors", [])
    quote = anchors[0].get("text", "") if anchors else ""
    text = f'{finding.get("title", "")} {finding.get("trigger", "")} {quote}'.strip()
    return text[:200] or finding.get("source_id", "合同风险")


def run_retrieval_stage(*, review_id: str, contract_type: str, semantic: dict,
                        searcher_loader, stop_check, limits=RETRIEVAL_LIMITS) -> dict:
    started = monotonic()
    findings = semantic.get("findings") or []
    if not findings:
        if semantic.get("status") == "completed":
            return {
                "status": "skipped", "reason": "no_semantic_findings",
                "message": "语义审查未发现需核验的风险，跳过依据检索。",
                "version": None, "mode": "hybrid", "items": [], "by_finding": {},
                "queries": [], "tool_calls": 0, "audit": [],
            }
        return {
            "status": "skipped", "reason": "semantic_not_completed",
            "message": "语义审查未完成，未执行依据检索；已保留本地规则结果。",
            "version": None, "mode": "hybrid", "items": [], "by_finding": {},
            "queries": [], "tool_calls": 0, "audit": [],
        }
    deadline = started + limits.timeout_seconds
    audit: list[dict] = []
    cache = {"searcher": None, "version": None}

    def search_knowledge(query, contract_type, limit):
        if cache["searcher"] is None:
            searcher = searcher_loader()
            cache["searcher"] = searcher
            cache["version"] = getattr(getattr(searcher, "verified", None), "version", None)
        return cache["searcher"].search(
            query, mode="hybrid", contract_type=contract_type, limit=limit,
        )

    toolbox = AgentToolbox(
        "retrieval", {"search_knowledge": search_knowledge},
        max_calls=limits.tool_calls, deadline=deadline, audit=audit,
    )
    items: dict[str, dict] = {}
    by_finding: dict[str, list[str]] = {}
    queries = []
    knowledge_type = contract_type if contract_type in {"sale", "service", "lease"} else "common"
    queried = 0
    try:
        for finding in findings:
            stop_check()
            source_id = finding.get("source_id", "")
            if toolbox.calls >= limits.tool_calls:
                break
            results = toolbox.call(
                "search_knowledge", query=_query_for(finding), contract_type=knowledge_type,
                limit=MAX_QUERY_RESULTS,
            )
            queried += 1
            ids = []
            for item in results:
                snapshot = _snapshot_item(item)
                item_id = snapshot.get("id")
                if not isinstance(item_id, str) or not item_id:
                    continue
                items.setdefault(item_id, snapshot)
                if item_id not in ids:
                    ids.append(item_id)
            by_finding[source_id] = ids
            queries.append({
                "source_id": source_id, "result_count": len(ids), "item_ids": ids,
            })
    except AgentSignal:
        raise
    except AgentDeadlineExceeded:
        logger.info("依据检索 review=%s status=failed reason=timeout", review_id)
        return {
            "status": "failed", "reason": "timeout",
            "message": "依据检索超出总时长限制，依据核验未完成；已保留本地规则结果。",
            "version": cache["version"], "mode": "hybrid", "items": list(items.values()),
            "by_finding": by_finding, "queries": queries, "tool_calls": toolbox.calls, "audit": audit,
        }
    except AgentToolError:
        logger.info("依据检索 review=%s status=failed reason=tool_error", review_id)
        return {
            "status": "failed", "reason": "retrieval_unavailable",
            "message": "法律知识库检索不可用，依据核验未完成；已保留本地规则结果。",
            "version": cache["version"], "mode": "hybrid", "items": list(items.values()),
            "by_finding": by_finding, "queries": queries, "tool_calls": toolbox.calls, "audit": audit,
        }
    except Exception as error:
        logger.info("依据检索 review=%s status=failed reason=retrieval_unavailable error=%s",
                    review_id, type(error).__name__)
        return {
            "status": "failed", "reason": "retrieval_unavailable",
            "message": "法律知识库检索不可用，依据核验未完成；已保留本地规则结果。",
            "version": cache["version"], "mode": "hybrid", "items": list(items.values()),
            "by_finding": by_finding, "queries": queries, "tool_calls": toolbox.calls, "audit": audit,
        }
    unqueried = len(findings) - queried
    if items:
        message = f"已为 {queried} 项语义风险检索到 {len(items)} 条候选依据。"
        if unqueried > 0:
            message += f"另有 {unqueried} 项超出单次检索上限，将标记待复核。"
    else:
        message = "依据检索未找到可引用资料，相关风险将标记待复核。"
    logger.info("依据检索 review=%s status=completed queries=%s items=%s",
                review_id, queried, len(items))
    return {
        "status": "completed", "reason": None, "message": message,
        "version": cache["version"], "mode": "hybrid", "items": list(items.values()),
        "by_finding": by_finding, "queries": queries, "tool_calls": toolbox.calls, "audit": audit,
    }
