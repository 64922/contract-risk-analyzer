"""语义风险模型输出的结构化解析与逐项证据校验。"""
from hashlib import sha256
import json
import re

from contract_nlp.clauses import line_segments


RULE_CATEGORIES = frozenset({
    "payment", "acceptance", "breach", "termination", "confidentiality", "dispute", "performance",
})
SEMANTIC_CATEGORIES = frozenset({"imbalance", "vague", "implicit_burden", "contradiction"})
CATEGORIES = RULE_CATEGORIES | SEMANTIC_CATEGORIES
SEVERITIES = frozenset({"high", "medium", "low"})
PARTIES = frozenset({"party_a", "party_b", "both"})
MAX_TITLE = 120
MAX_TRIGGER = 400
MAX_QUOTE = 400
MAX_QUOTES = 3
_FENCE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL | re.IGNORECASE)


class InvalidModelOutput(ValueError):
    def __init__(self, message: str, detail: str | None = None):
        super().__init__(message)
        self.detail = detail


def decode_model_json(content: str) -> list:
    if not isinstance(content, str) or not content.strip():
        raise InvalidModelOutput("模型输出为空")
    text = content.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1).strip()
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        raise InvalidModelOutput("模型输出不是有效 JSON") from None
    if isinstance(data, dict):
        data = data.get("risks")
    if not isinstance(data, list):
        raise InvalidModelOutput("模型输出不是 JSON 数组")
    return data


def _line_spans(body: str) -> list[tuple[int, int]]:
    return [(start, end) for start, end, _ in line_segments(body)]


def _locate_quote(quote: str, body: str, lines: list[tuple[int, int]]) -> tuple[int, int] | None:
    if not isinstance(quote, str) or not quote or quote != quote.strip() or len(quote) > MAX_QUOTE:
        return None
    if "\n" in quote or "\r" in quote:
        return None
    start = body.find(quote)
    if start < 0:
        return None
    end = start + len(quote)
    if body[start:end] != quote:
        return None
    for line_start, line_end in lines:
        if line_start <= start and end <= line_end:
            return start, end
    return None


def _quotes_from_item(item: dict) -> list | None:
    if "quotes" in item:
        quotes = item["quotes"]
    elif "quote" in item:
        quotes = [item["quote"]]
    else:
        return None
    if not isinstance(quotes, list) or not 1 <= len(quotes) <= MAX_QUOTES:
        return None
    return quotes


def validate_semantic_output(content: str, body: str, stance: str, *,
                             sent: list[tuple[str, str]] | None = None) -> dict:
    """返回已通过校验的发现；不合法条目不进入风险，也不伪造锚点。"""
    raw_items = decode_model_json(content)
    if stance not in {"neutral", "party_a", "party_b"}:
        raise ValueError("未知审查立场")
    lines = _line_spans(body)
    findings = []
    rejected = {}
    filtered = 0
    seen = set()

    def reject(reason: str) -> None:
        rejected[reason] = rejected.get(reason, 0) + 1

    for item in raw_items:
        if not isinstance(item, dict):
            reject("not_object")
            continue
        category = item.get("category")
        severity = item.get("severity")
        party = item.get("party")
        title = item.get("title")
        trigger = item.get("trigger")
        if not isinstance(category, str) or category not in CATEGORIES:
            reject("invalid_category")
            continue
        if not isinstance(severity, str) or severity not in SEVERITIES:
            reject("invalid_severity")
            continue
        if not isinstance(party, str) or party not in PARTIES:
            reject("invalid_party")
            continue
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > MAX_TITLE:
            reject("invalid_title")
            continue
        if not isinstance(trigger, str) or not trigger.strip() or len(trigger.strip()) > MAX_TRIGGER:
            reject("invalid_trigger")
            continue
        quotes = _quotes_from_item(item)
        if quotes is None:
            reject("invalid_quotes")
            continue
        anchors = []
        quote_invalid = False
        for quote in quotes:
            if sent is not None and isinstance(quote, str):
                originals = [original for masked, original in sent if masked == quote]
                if len(originals) > 1 or (originals and body.count(originals[0]) != 1):
                    quote_invalid = True
                    break
                if originals:
                    quote = originals[0]
            located = _locate_quote(quote, body, lines)
            if located is None:
                quote_invalid = True
                break
            start, end = located
            anchor = {"start": start, "end": end, "text": body[start:end]}
            if anchor not in anchors:
                anchors.append(anchor)
        if quote_invalid or not anchors:
            reject("quote_not_in_contract")
            continue
        if stance != "neutral" and party != "both" and party != stance:
            filtered += 1
            continue
        title = title.strip()
        trigger = trigger.strip()
        digest = sha256(json.dumps(
            [party, category, title, trigger, [(a["start"], a["end"]) for a in anchors]],
            ensure_ascii=False,
        ).encode("utf-8")).hexdigest()
        source_id = "sem-" + digest[:24]
        if source_id in seen:
            reject("duplicate")
            continue
        seen.add(source_id)
        findings.append({
            "source": "语义审查",
            "source_id": source_id,
            "category": category,
            "title": title,
            "party": party,
            "severity": severity,
            "trigger": trigger,
            "evidence": {"kind": "excerpt", "anchors": anchors},
            "verification": {"status": "pending_review", "note": "等待依据核验。", "citations": []},
        })
    return {
        "findings": findings,
        "rejected_count": sum(rejected.values()),
        "rejected_reasons": rejected,
        "filtered_by_stance": filtered,
        "raw_count": len(raw_items),
    }


REVISION_FIELDS = frozenset({"replacement", "reason", "impact"})
MAX_REPLACEMENT = 500
MAX_REVISION_TEXT = 400
_UNSAFE_REVISION_TEXT = re.compile(r"[\x00-\x1f\x7f<>]")


def _revision_text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        raise InvalidModelOutput("模型输出字段类型不正确", "invalid_field")
    text = value.strip()
    if not text:
        raise InvalidModelOutput("模型输出字段为空", "empty_field")
    if len(text) > limit or _UNSAFE_REVISION_TEXT.search(text):
        raise InvalidModelOutput("模型输出字段包含不安全字符或超长", "unsafe_text")
    return text


def validate_revision_anchor(body: str, anchor: object) -> dict:
    """核对草案替换目标的精确锚点，非法锚点不会被补齐。"""
    if not isinstance(anchor, dict):
        raise InvalidModelOutput("缺少可定位的原文锚点", "invalid_anchor")
    start, end, text = anchor.get("start"), anchor.get("end"), anchor.get("text")
    if (
        not isinstance(body, str)
        or not isinstance(start, int) or isinstance(start, bool)
        or not isinstance(end, int) or isinstance(end, bool)
        or not isinstance(text, str) or not text
        or not 0 <= start < end <= len(body)
        or body[start:end] != text
    ):
        raise InvalidModelOutput("原文锚点与合同原文不一致", "invalid_anchor")
    return {"start": start, "end": end, "text": text}


def validate_revision_output(content: str, body: str, anchor: object) -> dict:
    """严格校验修订模型输出；锚点、依据与来源均由服务端本地生成。"""
    checked_anchor = validate_revision_anchor(body, anchor)
    if not isinstance(content, str) or not content.strip():
        raise InvalidModelOutput("模型输出为空", "empty_output")
    text = content.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1).strip()
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        raise InvalidModelOutput("模型输出不是有效 JSON", "bad_json") from None
    if not isinstance(data, dict):
        raise InvalidModelOutput("模型输出不是 JSON 对象", "not_object")
    keys = set(data)
    if keys - REVISION_FIELDS:
        raise InvalidModelOutput("模型输出包含未允许字段", "unexpected_field")
    if REVISION_FIELDS - keys:
        raise InvalidModelOutput("模型输出缺少必填字段", "missing_field")
    replacement = _revision_text(data["replacement"], MAX_REPLACEMENT)
    if replacement == checked_anchor["text"]:
        raise InvalidModelOutput("替换文本与原片段相同", "unchanged")
    reason = _revision_text(data["reason"], MAX_REVISION_TEXT)
    impact = _revision_text(data["impact"], MAX_REVISION_TEXT)
    return {"replacement": replacement, "reason": reason, "impact": impact}


QUESTION_FIELDS = frozenset({"answer", "evidence"})
MAX_ANSWER = 1200
_UNSAFE_ANSWER = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f<>]")


def validate_question_output(content: str, evidence_count: int) -> dict:
    """校验合同问答模型输出；引用编号必须落在本次发送的合同片段范围内。"""
    if not isinstance(content, str) or not content.strip():
        raise InvalidModelOutput("模型输出为空", "empty_output")
    text = content.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1).strip()
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        raise InvalidModelOutput("模型输出不是有效 JSON", "bad_json") from None
    if not isinstance(data, dict):
        raise InvalidModelOutput("模型输出不是 JSON 对象", "not_object")
    keys = set(data)
    if keys - QUESTION_FIELDS:
        raise InvalidModelOutput("模型输出包含未允许字段", "unexpected_field")
    if QUESTION_FIELDS - keys:
        raise InvalidModelOutput("模型输出缺少必填字段", "missing_field")
    answer = data["answer"]
    if not isinstance(answer, str):
        raise InvalidModelOutput("模型输出字段类型不正确", "invalid_field")
    answer = answer.strip()
    if not answer:
        raise InvalidModelOutput("模型输出字段为空", "empty_field")
    if len(answer) > MAX_ANSWER or _UNSAFE_ANSWER.search(answer):
        raise InvalidModelOutput("模型输出字段包含不安全字符或超长", "unsafe_text")
    evidence = data["evidence"]
    if not isinstance(evidence, list):
        raise InvalidModelOutput("模型引用字段类型不正确", "invalid_evidence")
    valid: list[int] = []
    rejected: dict[str, int] = {}

    def reject(reason: str) -> None:
        rejected[reason] = rejected.get(reason, 0) + 1

    for entry in evidence:
        if isinstance(entry, bool) or not isinstance(entry, int):
            reject("invalid_index")
            continue
        if not 1 <= entry <= evidence_count:
            reject("out_of_range")
            continue
        if entry not in valid:
            valid.append(entry)
    return {
        "answer": answer,
        "evidence": valid,
        "rejected_evidence": {"count": sum(rejected.values()), "reasons": rejected},
    }
