"""依据核验智能体：只用本次检索结果与白名单回查工具确认引用，不足即标待复核。"""
import copy
import logging
from time import monotonic

from .evidence import (
    finding_evidence_text, quote_for, relevant, valid_anchor, validate_citation,
)
from .limits import MAX_CITATIONS_PER_FINDING, VERIFICATION_LIMITS
from .tools import AgentDeadlineExceeded, AgentSignal, AgentToolError, AgentToolbox


logger = logging.getLogger(__name__)


def run_verification_stage(*, review_id: str, body: str, contract_type: str, semantic: dict,
                          retrieval: dict, searcher_loader, stop_check,
                          limits=VERIFICATION_LIMITS) -> dict:
    started = monotonic()
    findings = semantic.get("findings") or []
    if not findings:
        if semantic.get("status") == "completed":
            return {
                "status": "completed", "reason": None,
                "message": "未发现需核验的语义风险。", "results": [],
                "tool_calls": 0, "audit": [],
            }
        return {
            "status": "skipped", "reason": "semantic_not_completed",
            "message": "语义审查未完成，未执行依据核验；相关来源标记待复核。",
            "results": [], "tool_calls": 0, "audit": [],
        }
    deadline = started + limits.timeout_seconds
    audit: list[dict] = []
    cache = {"searcher": None}

    def get_knowledge_item(item_id):
        if cache["searcher"] is None:
            cache["searcher"] = searcher_loader()
        return cache["searcher"].get_item(item_id)

    toolbox = AgentToolbox(
        "verification", {"get_knowledge_item": get_knowledge_item},
        max_calls=limits.tool_calls, deadline=deadline, audit=audit,
    )
    retrieval_items = {
        item.get("id"): item for item in retrieval.get("items", []) if isinstance(item, dict) and item.get("id")
    }
    by_finding = retrieval.get("by_finding", {}) if isinstance(retrieval.get("by_finding"), dict) else {}
    retrieval_failed = retrieval.get("status") == "failed"
    results = []
    try:
        for finding in findings:
            stop_check()
            source_id = finding.get("source_id", "")
            anchors = finding.get("evidence", {}).get("anchors", [])
            if not anchors or any(not valid_anchor(anchor, body) for anchor in anchors):
                results.append({
                    "source_id": source_id, "status": "pending_review",
                    "note": "原文证据无法回查，待复核。", "citations": [], "rejected_citations": 0,
                })
                continue
            candidate_ids = by_finding.get(source_id, []) if not retrieval_failed else []
            citations = []
            rejected = 0
            rejected_reasons: list[str] = []
            tool_limited = False
            evidence_text = finding_evidence_text(finding, body)
            for item_id in candidate_ids[:MAX_CITATIONS_PER_FINDING]:
                if len(citations) >= MAX_CITATIONS_PER_FINDING:
                    break
                snapshot = retrieval_items.get(item_id)
                if not isinstance(snapshot, dict):
                    rejected += 1
                    rejected_reasons.append("引用与检索快照不一致。")
                    continue
                try:
                    real = toolbox.call("get_knowledge_item", item_id=item_id)
                except (AgentDeadlineExceeded, AgentSignal):
                    raise
                except Exception as error:
                    rejected += 1
                    tool_limited = tool_limited or isinstance(error, AgentToolError)
                    continue
                ok, reason = validate_citation(
                    real, snapshot, item_id, contract_type,
                    evidence_text=evidence_text, strict_fields=True,
                )
                if not ok or not isinstance(real, dict) or not relevant(finding, real):
                    rejected += 1
                    rejected_reasons.append(reason or "引用与风险内容无关。")
                    continue
                quote = quote_for(real.get("body"))
                if quote is None:
                    rejected += 1
                    rejected_reasons.append("引用正文片段无效。")
                    continue
                citations.append({
                    "item_id": item_id, "title": real["title"], "category": real["category"],
                    "version": real["version"], "clause_anchor": real["clause_anchor"],
                    "applicable_conditions": real["applicable_conditions"], "quote": quote,
                    "source": dict(real["source"]),
                })
            if citations:
                status = "verified"
                note = "依据核验通过，已核对检索来源。"
            else:
                status = "pending_review"
                if retrieval_failed:
                    note = "依据检索未完成，待复核。"
                elif rejected:
                    detail = rejected_reasons[0] if rejected_reasons else ""
                    note = "引用不足、无法回查或与检索结果不一致，已忽略并标记待复核。"
                    if detail:
                        note += detail
                elif candidate_ids:
                    note = "引用不足，待复核。"
                elif tool_limited:
                    note = "依据核验工具调用受限，待复核。"
                else:
                    note = "未检索到可回查依据，待复核。"
            results.append({
                "source_id": source_id, "status": status, "note": note,
                "citations": citations, "rejected_citations": rejected,
            })
    except AgentDeadlineExceeded:
        logger.info("依据核验 review=%s status=failed reason=timeout", review_id)
        return {
            "status": "failed", "reason": "timeout",
            "message": "依据核验超出总时长限制，未完成检查；相关来源将标记待复核。",
            "results": results, "tool_calls": toolbox.calls, "audit": audit,
        }
    verified = sum(item["status"] == "verified" for item in results)
    pending = len(results) - verified
    if retrieval_failed:
        message = f"依据检索不可用，{len(results)} 项语义风险已标记待复核。"
    else:
        message = f"依据核验完成：{verified} 项已核验，{pending} 项待复核。"
    logger.info("依据核验 review=%s status=completed verified=%s pending=%s",
                review_id, verified, pending)
    return {
        "status": "completed", "reason": None, "message": message,
        "results": results, "tool_calls": toolbox.calls, "audit": audit,
    }


def summarize_agent_run(payload: dict) -> tuple[str, str, bool]:
    cloud_enabled = bool(payload.get("cloud_enabled"))
    semantic = payload.get("semantic", {})
    retrieval = payload.get("retrieval", {})
    verification = payload.get("verification", {})
    if not cloud_enabled:
        return (
            "disabled",
            "未开启云端增强，已跳过语义审查、依据检索与依据核验，仅保留本地规则结果。",
            False,
        )
    results = verification.get("results", [])
    verified = sum(item.get("status") == "verified" for item in results)
    pending = len(results) - verified
    incomplete = (
        semantic.get("status") != "completed"
        or verification.get("status") != "completed"
        or retrieval.get("status") == "failed"
    )
    if incomplete:
        if semantic.get("status") != "completed":
            message = semantic.get("message") or "语义审查未完成。"
        elif retrieval.get("status") == "failed":
            message = retrieval.get("message") or "依据检索未完成。"
        else:
            message = verification.get("message") or "依据核验未完成。"
        if results:
            message += f" 已核验 {verified} 项，待复核 {pending} 项。"
        if "已保留本地规则结果" not in message and "保留本地规则结果" not in message:
            message += " 已保留本地规则结果。"
        return "partial", message, True
    if not results:
        return "available", "语义审查已完成，未发现需核验的语义风险。", False
    return "available", f"语义审查已完成，依据核验完成：{verified} 项已核验，{pending} 项待复核。", False


def apply_verification_to_snapshot(review, snapshot, payload: dict) -> None:
    if snapshot is None or not payload.get("cloud_enabled"):
        return
    results_by_source = {
        item.get("source_id"): item for item in payload.get("verification", {}).get("results", [])
        if isinstance(item, dict)
    }
    verification_completed = payload.get("verification", {}).get("status") == "completed"
    snapshot_payload = copy.deepcopy(snapshot.payload)
    for risk in snapshot_payload.get("risks", []):
        for source in risk.get("sources", []):
            if source.get("source") == "语义审查":
                result = results_by_source.get(source.get("source_id"))
                if verification_completed and isinstance(result, dict) and result.get("status") == "verified":
                    source["verification"] = {
                        "status": "verified", "note": result.get("note", "依据核验通过，已核对检索来源。"),
                        "citations": copy.deepcopy(result.get("citations", [])),
                    }
                else:
                    note = (result or {}).get("note") or "依据核验未完成，待复核。"
                    citations = (result or {}).get("citations") or []
                    source["verification"] = {
                        "status": "pending_review", "note": note,
                        "citations": copy.deepcopy(citations),
                    }
            else:
                if verification_completed:
                    source["verification"] = {
                        "status": "verified", "note": "本地规则原文证据已核对。", "citations": [],
                    }
                else:
                    source["verification"] = {
                        "status": "pending_review", "note": "云端依据核验未完成，请复核。", "citations": [],
                    }
    _status, agent_message, incomplete = summarize_agent_run(payload)
    snapshot_payload["rule_message"] = snapshot_payload.get("rule_message", snapshot_payload.get("message", ""))
    snapshot_payload["rule_coverage"] = snapshot_payload.get("rule_coverage", snapshot_payload.get("coverage", "reduced"))
    snapshot_payload["agent_message"] = agent_message
    if incomplete:
        snapshot_payload["coverage"] = "reduced"
        base = snapshot_payload["rule_message"].strip()
        snapshot_payload["message"] = (base + " " if base else "") + agent_message
    else:
        snapshot_payload["coverage"] = snapshot_payload["rule_coverage"]
        snapshot_payload["message"] = snapshot_payload["rule_message"]
    review.risk_coverage = snapshot_payload["coverage"]
    snapshot.payload = snapshot_payload
