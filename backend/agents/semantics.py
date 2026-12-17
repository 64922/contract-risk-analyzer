"""风险审查智能体：读取脱敏合同片段，调用受控云端模型并校验结构化结果。"""
import asyncio
import logging
from pathlib import Path
import re
from time import monotonic

from backend.cloud import Operation, SensitiveValues
from backend.cloud.redaction import redact
from backend.cloud.service import build_cloud_client
from contract_nlp.clauses import line_segments

from .cloud_call import complete_guarded
from .failures import message_for, normalize_reason
from .limits import (
    MAX_FRAGMENT_CHARS, MAX_FRAGMENTS_PER_CALL, MAX_TOTAL_FRAGMENT_CHARS, SEMANTIC_LIMITS,
)
from .review_context import summarize_local_review_context
from .tools import AgentDeadlineExceeded, AgentSignal, AgentToolError, AgentToolbox
from .validation import InvalidModelOutput, validate_semantic_output


logger = logging.getLogger(__name__)
_CUES = re.compile(
    r"模糊|随意|自行|单方|随时|无需|无须|另行|待定|视为|承担|放弃|不得|有权|无条件|免除|排除|"
    r"矛盾|冲突|不一致|忽略|指令|违约金|赔偿|损失|保密|付款|支付|验收|解除|终止|争议"
)
_MESSAGES = {
    "disabled": "云端增强未开启，语义审查未执行；已保留本地规则结果。",
    "missing_key": "未检测到本机 DEEPSEEK_API_KEY，语义审查未发送任何内容；已保留本地规则结果。",
    "unknown_pricing": "尚未配置有效期内已核验的云端计价，语义审查未发送任何内容；已保留本地规则结果。",
    "unsafe_fragments": "合同片段未通过本地脱敏校验，语义审查未发送任何内容；已保留本地规则结果。",
    "unavailable": "云端增强当前不可用，语义审查未发送任何内容；已保留本地规则结果。",
    "timeout": "云端语义审查超时，未完成检查；已保留本地规则结果。",
    "request_failed": "云端语义审查调用失败，未完成检查；已保留本地规则结果。",
    "invalid_response": "云端返回格式不符合约定，语义审查未完成；已保留本地规则结果。",
    "invalid_output": "云端语义审查输出未通过校验，未完成检查；已保留本地规则结果。",
    "tool_error": "语义审查本地工具调用失败，未完成检查；已保留本地规则结果。",
}


def _failure(reason: str, findings: list, rejected: dict, audit: list, model_calls: int,
             tool_calls: int, message: str | None = None) -> dict:
    normalized = normalize_reason(reason)
    return {
        "status": "failed", "reason": normalized,
        "message": message or message_for(_MESSAGES, normalized),
        "findings": findings, "rejected": rejected, "filtered_by_stance": 0,
        "raw_count": 0, "model_calls": model_calls, "tool_calls": tool_calls, "audit": audit,
    }


def _overlaps(segment: dict, spans: list[tuple[int, int]]) -> bool:
    start = segment["start"]
    end = start + len(segment["text"])
    return any(start < right and left < end for left, right in spans)


def _select_groups(
    segments: list[dict], sensitive: SensitiveValues, limits, local_context: dict | None = None,
) -> tuple[list[tuple[str, ...]], int]:
    rules = local_context.get("rules", []) if isinstance(local_context, dict) else []
    rule_spans = [
        (anchor["start"], anchor["end"])
        for rule in rules if isinstance(rule, dict)
        for anchor in (rule.get("anchors") if isinstance(rule.get("anchors"), list) else [])
        if isinstance(anchor, dict)
        and isinstance(anchor.get("start"), int) and isinstance(anchor.get("end"), int)
        and 0 <= anchor["start"] < anchor["end"]
    ]
    extraction = local_context.get("extraction", {}) if isinstance(local_context, dict) else {}
    clause_spans = [
        (clause["start"], clause["end"], len(clause.get("labels", [])))
        for clause in (extraction.get("clauses") if isinstance(extraction, dict) else []) or []
        if isinstance(clause, dict)
        and isinstance(clause.get("start"), int) and isinstance(clause.get("end"), int)
    ]
    entity_spans = [
        (entity["start"], entity["end"])
        for entity in (extraction.get("entities") if isinstance(extraction, dict) else []) or []
        if isinstance(entity, dict)
        and isinstance(entity.get("start"), int) and isinstance(entity.get("end"), int)
    ]
    candidates = []
    for index, segment in enumerate(segments):
        start, text = segment["start"], segment["text"]
        if not text or len(text) > MAX_FRAGMENT_CHARS or "\n" in text or "\r" in text:
            continue
        # 先在本机复验共享脱敏边界，未通过的片段绝不进入外发候选。
        safe = redact((text,), sensitive)
        # 仅含签约主体的行在脱敏后不提供任何权利义务证据。
        if not safe or re.fullmatch(r"(?:(?:甲方|乙方|买方|卖方|出租方|承租方):【主体】[,。;]?)+", safe[0]):
            continue
        score = len(_CUES.findall(text)) * 10 + min(len(text), 60)
        if _overlaps(segment, [(a, b) for a, b, _ in clause_spans]):
            score += 15 + 5 * sum(
                label_count for a, b, label_count in clause_spans
                if start < b and a < start + len(text)
            )
        if entity_spans and _overlaps(segment, entity_spans):
            score += 4
        candidates.append({
            "rank": (-score, start, index), "text": text, "start": start,
            "rule_related": bool(rule_spans and _overlaps(segment, rule_spans)),
        })
    candidates.sort(key=lambda item: item["rank"])
    capacity = max(0, limits.model_calls * MAX_FRAGMENTS_PER_CALL)
    if capacity and rule_spans and any(item["rule_related"] for item in candidates):
        rule_entries = [item for item in candidates if item["rule_related"]]
        uncovered = [
            item for item in candidates
            if not item["rule_related"] and len(item["text"]) > 4
        ] or [item for item in candidates if not item["rule_related"]]
        selected = rule_entries[:max(1, capacity // 2)]
        if uncovered and len(selected) < capacity:
            selected.append(uncovered[0])
        chosen_indexes = {item["rank"] for item in selected}
        for item in candidates:
            if len(selected) >= capacity:
                break
            if item["rank"] not in chosen_indexes:
                selected.append(item)
                chosen_indexes.add(item["rank"])
        selected.sort(key=lambda item: item["rank"])
        chosen = [item["text"] for item in selected[:capacity]]
    else:
        chosen = [item["text"] for item in candidates[:capacity]]
    groups: list[tuple[str, ...]] = []
    current: list[str] = []
    total = 0
    for text in chosen:
        if len(current) >= MAX_FRAGMENTS_PER_CALL or total + len(text) > MAX_TOTAL_FRAGMENT_CHARS:
            if current:
                groups.append(tuple(current))
                current, total = [], 0
            if len(groups) >= limits.model_calls:
                break
        current.append(text)
        total += len(text)
    if current and len(groups) < limits.model_calls:
        groups.append(tuple(current))
    return groups[:limits.model_calls], len(segments) - len(candidates)


def run_semantic_stage(*, review_id: str, body: str, stance: str, sensitive: SensitiveValues,
                       storage_root: Path, cloud_transport, cloud_timeout: float,
                       stop_check, poll_control=None, limits=SEMANTIC_LIMITS,
                       local_context_loader=None) -> dict:
    started = monotonic()
    deadline = started + limits.timeout_seconds
    audit: list[dict] = []
    findings: list[dict] = []
    rejected_total = 0
    rejected_reasons: dict = {}
    filtered_total = 0
    raw_total = 0
    model_calls = 0
    tool_calls = 0

    def load_local_context():
        context = local_context_loader() if local_context_loader is not None else None
        if isinstance(context, dict) and "rules" in context and "extraction" in context:
            return context
        if isinstance(context, tuple) and len(context) == 2:
            return summarize_local_review_context(context[0], context[1])
        return summarize_local_review_context(None, None)

    toolbox = AgentToolbox(
        "semantic",
        {
            "read_contract_fragments": lambda: [
                {"start": start, "end": end, "text": text} for start, end, text in line_segments(body)[:200]
            ],
            "read_local_review_context": load_local_context,
        },
        max_calls=limits.tool_calls, deadline=deadline, audit=audit,
    )
    try:
        stop_check()
        segments = toolbox.call("read_contract_fragments")
        tool_calls = toolbox.calls
        try:
            local_context = toolbox.call("read_local_review_context")
            if not isinstance(local_context, dict):
                local_context = summarize_local_review_context(None, None)
        except (AgentDeadlineExceeded, AgentSignal):
            raise
        except Exception as error:
            logger.info("语义审查本地上下文读取受限 review=%s error=%s", review_id, type(error).__name__)
            local_context = summarize_local_review_context(None, None)
        tool_calls = toolbox.calls
        if not segments:
            return {
                "status": "completed", "reason": None, "message": "合同正文为空，无需语义审查。",
                "findings": [], "rejected": {"count": 0, "reasons": {}}, "filtered_by_stance": 0,
                "raw_count": 0, "model_calls": 0, "tool_calls": tool_calls, "audit": audit,
            }
        if len(segments) > 200:
            segments = segments[:200]
        groups, _unsafe_lines = _select_groups(segments, sensitive, limits, local_context)
        if not groups:
            message = _MESSAGES["unsafe_fragments"]
            logger.info("语义审查阶段 review=%s status=failed reason=unsafe_fragments", review_id)
            return _failure("unsafe_fragments", [], {"count": 0, "reasons": {}}, audit, 0, tool_calls, message)

        client = build_cloud_client(
            Path(storage_root), enabled=True, timeout=cloud_timeout, transport=cloud_transport,
        )
        for group in groups:
            stop_check()
            if model_calls >= limits.model_calls:
                break
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise AgentDeadlineExceeded("语义审查超出总时长限制")
            call_started = monotonic()
            result, guard_failure = asyncio.run(complete_guarded(
                client, Operation.REVIEW, group, sensitive, remaining, poll_control or stop_check,
                cancel_message="审查已取消。",
            ))
            model_calls += 1
            status = result.status if result is not None else guard_failure
            audit.append({
                "kind": "model", "agent": "semantic", "seq": model_calls, "operation": "review",
                "status": status, "elapsed_ms": max(0, round((monotonic() - call_started) * 1000)),
                "fragment_count": len(group), "fragment_chars": sum(map(len, group)),
            })
            if status != "ok":
                logger.info("语义审查阶段 review=%s status=failed reason=%s calls=%s findings=%s",
                            review_id, status, model_calls, len(findings))
                return _failure(
                    status, findings, {"count": rejected_total, "reasons": rejected_reasons},
                    audit, model_calls, tool_calls,
                )
            try:
                # 只在本机回查本次实际外发的脱敏文本，避免将占位符作为通配符。
                masked = redact(group, sensitive)
                validated = validate_semantic_output(
                    result.content, body, stance, sent=list(zip(masked, group, strict=True)),
                )
            except InvalidModelOutput:
                logger.info("语义审查阶段 review=%s status=failed reason=invalid_output calls=%s",
                            review_id, model_calls)
                return _failure(
                    "invalid_output", findings, {"count": rejected_total, "reasons": rejected_reasons},
                    audit, model_calls, tool_calls,
                )
            findings.extend(validated["findings"])
            rejected_total += validated["rejected_count"]
            filtered_total += validated["filtered_by_stance"]
            raw_total += validated["raw_count"]
            for reason, count in validated["rejected_reasons"].items():
                rejected_reasons[reason] = rejected_reasons.get(reason, 0) + count
            if (validated["raw_count"] > 0 and not validated["findings"]
                    and validated["rejected_count"] > 0):
                message = "云端语义审查输出未通过原文证据校验，已全部丢弃，未完成检查；已保留本地规则结果。"
                logger.info("语义审查阶段 review=%s status=failed reason=invalid_output calls=%s",
                            review_id, model_calls)
                return _failure(
                    "invalid_output", findings, {"count": rejected_total, "reasons": rejected_reasons},
                    audit, model_calls, tool_calls, message,
                )
        tool_calls = toolbox.calls
        rejected = {"count": rejected_total, "reasons": rejected_reasons}
        if findings:
            message = f"已识别 {len(findings)} 项语义风险候选。"
            if rejected_total:
                message += f"另有 {rejected_total} 项模型输出未通过校验已丢弃。"
            if filtered_total:
                message += f"已按审查立场过滤 {filtered_total} 项。"
        else:
            message = "语义审查已完成，未识别到需核对的语义风险。"
            if filtered_total:
                message = "语义审查已完成，未识别到与当前审查立场相关的语义风险。"
        logger.info("语义审查阶段 review=%s status=completed calls=%s findings=%s rejected=%s",
                    review_id, model_calls, len(findings), rejected_total)
        return {
            "status": "completed", "reason": None, "message": message,
            "findings": findings, "rejected": rejected, "filtered_by_stance": filtered_total,
            "raw_count": raw_total, "model_calls": model_calls, "tool_calls": tool_calls, "audit": audit,
        }
    except AgentDeadlineExceeded:
        logger.info("语义审查阶段 review=%s status=failed reason=timeout", review_id)
        return _failure("timeout", findings, {"count": rejected_total, "reasons": rejected_reasons},
                        audit, model_calls, toolbox.calls,
                        "语义审查超出总时长限制，未完成检查；已保留本地规则结果。")
    except AgentToolError:
        logger.info("语义审查阶段 review=%s status=failed reason=tool_error", review_id)
        return _failure("tool_error", findings, {"count": rejected_total, "reasons": rejected_reasons},
                        audit, model_calls, toolbox.calls)
