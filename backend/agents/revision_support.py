"""条款修订的本地上下文、引用核验与受控外发片段组装。"""
from backend.cloud.redaction import safe_excerpt

from .evidence import quote_for, relevant, validate_citation
from .limits import MAX_FRAGMENT_CHARS, MAX_FRAGMENTS_PER_CALL, MAX_TOTAL_FRAGMENT_CHARS
from .validation import InvalidModelOutput, validate_revision_anchor


STANCE_LABELS = {"party_a": "甲方", "party_b": "乙方", "neutral": "双方"}
MAX_REVISION_CITATIONS = 2
MAX_QUERY_CHARS = 200
STATUS_LABELS = {"verified": "已核验", "pending_review": "待复核", "unverified": "未核验"}


def select_anchor(risk: dict, body: str) -> tuple[dict | None, str | None]:
    location = risk.get("location")
    if not isinstance(location, dict) or location.get("kind") != "excerpt":
        return None, "unsupported_risk"
    anchors = []
    sources = risk.get("sources")
    if not isinstance(sources, list):
        return None, "invalid_anchor"
    for source in sources:
        evidence = source.get("evidence") if isinstance(source, dict) else None
        raw_anchors = evidence.get("anchors") if isinstance(evidence, dict) else None
        if not isinstance(raw_anchors, list) or not raw_anchors:
            continue
        for raw in raw_anchors:
            try:
                anchors.append(validate_revision_anchor(body, raw))
            except InvalidModelOutput:
                return None, "invalid_anchor"
    if not anchors:
        return None, "invalid_anchor"
    return anchors[0], None


def risk_sources_summary(risk: dict) -> tuple[list[dict], bool]:
    summaries = []
    pending = False
    sources = risk.get("sources") if isinstance(risk.get("sources"), list) else []
    for source in sources:
        if not isinstance(source, dict):
            continue
        verification = source.get("verification")
        if isinstance(verification, dict) and verification.get("status") in STATUS_LABELS:
            status = verification["status"]
            note = verification.get("note") if isinstance(verification.get("note"), str) else ""
            citations = verification.get("citations") if isinstance(verification.get("citations"), list) else []
            citation_ids = [
                item.get("item_id") for item in citations
                if isinstance(item, dict) and isinstance(item.get("item_id"), str)
            ]
        else:
            status, note, citation_ids = "unverified", "未记录依据核验状态。", []
        if status != "verified":
            pending = True
        identifier = source.get("rule_id") or source.get("source_id")
        summaries.append({
            "source": source.get("source") if isinstance(source.get("source"), str) else "未知来源",
            "identifier": identifier if isinstance(identifier, str) else None,
            "title": source.get("title") if isinstance(source.get("title"), str) else "",
            "status": status, "note": note, "citation_ids": citation_ids,
        })
    if not summaries:
        pending = True
    return summaries, pending


def query_for(risk: dict, anchor: dict) -> str:
    parts = [risk.get("title"), risk.get("category"), anchor.get("text")]
    for source in risk.get("sources") or []:
        if isinstance(source, dict):
            parts.extend([source.get("title"), source.get("trigger")])
    text = " ".join(item for item in parts if isinstance(item, str) and item).strip()
    return text[:MAX_QUERY_CHARS] or "合同示范条款"


def finding_view(risk: dict, anchor: dict) -> dict:
    triggers = [
        source.get("trigger") for source in risk.get("sources") or []
        if isinstance(source, dict) and isinstance(source.get("trigger"), str)
    ]
    return {
        "title": risk.get("title") if isinstance(risk.get("title"), str) else "",
        "trigger": " ".join(triggers), "evidence": {"anchors": [anchor]},
    }


def evidence_text(risk: dict, anchor: dict, body: str) -> str:
    parts = [body, anchor.get("text", "")]
    parts.append(risk.get("title") if isinstance(risk.get("title"), str) else "")
    for source in risk.get("sources") or []:
        if isinstance(source, dict):
            parts.extend([
                source.get("title") if isinstance(source.get("title"), str) else "",
                source.get("trigger") if isinstance(source.get("trigger"), str) else "",
            ])
    return "\n".join(part for part in parts if part)


def citation_for(real, snapshot, item_id: str, contract_type: str, finding: dict,
                 context: str) -> dict | None:
    ok, _reason = validate_citation(
        real, snapshot, item_id, contract_type, evidence_text=context, strict_fields=True,
    )
    if not ok or not isinstance(real, dict) or not relevant(finding, real):
        return None
    quote = quote_for(real.get("body"))
    if quote is None:
        return None
    return {
        "item_id": item_id, "title": real["title"], "category": real["category"],
        "version": real["version"], "clause_anchor": real["clause_anchor"],
        "applicable_conditions": real["applicable_conditions"], "quote": quote,
        "source": dict(real["source"]),
    }


def _context_fragment(summaries: list[dict], citations: list[dict], budget: int,
                      sensitive) -> str:
    labels = []
    for item in summaries:
        label = STATUS_LABELS.get(item.get("status") if isinstance(item, dict) else None, "未核验")
        if label not in labels:
            labels.append(label)
    if not labels:
        labels = ["未核验"]
    status_text = "核验，" + "，".join(labels)
    pending = not citations or any(
        not isinstance(item, dict) or item.get("status") != "verified" for item in summaries
    )
    basis_label = "待复核" if pending else "已核验"
    prefix = status_text + "；示范条款，"
    suffix = "；依据，" + basis_label
    available = budget - len(prefix) - len(suffix)
    excerpts: list[str] = []
    remaining = available
    for citation in citations[:MAX_REVISION_CITATIONS]:
        if remaining <= 0:
            break
        quote = citation.get("quote") if isinstance(citation, dict) else ""
        excerpt = safe_excerpt(quote if isinstance(quote, str) else "", max_chars=min(160, remaining))
        if excerpt:
            needed = len(excerpt) + (1 if excerpts else 0)
            if needed > remaining:
                break
            excerpts.append(excerpt)
            remaining -= needed
    body = "；".join(excerpts) if excerpts else "待复核"
    context = prefix + body + suffix
    if available <= 0 or len(context) > budget:
        context = "核验，待复核；示范条款，待复核"
    if len(context) > MAX_FRAGMENT_CHARS:
        context = context[:MAX_FRAGMENT_CHARS]
    return context


def build_outbound_fragments(anchor: dict, stance: str, sensitive, summaries: list[dict],
                             citations: list[dict]) -> tuple[tuple[str, ...] | None, str | None]:
    stance_token = STANCE_LABELS.get(stance)
    if stance_token is None:
        raise ValueError("未知审查立场")
    text = anchor.get("text")
    if (
        not isinstance(text, str) or not text or len(text) > MAX_FRAGMENT_CHARS
        or any(char in text for char in "\n\r\t")
    ):
        return None, "anchor_unsafe"
    from backend.cloud.redaction import redact

    if redact((text,), sensitive) is None:
        return None, "anchor_unsafe"
    budget = min(MAX_FRAGMENT_CHARS, MAX_TOTAL_FRAGMENT_CHARS - len(stance_token) - len(text))
    context = _context_fragment(summaries, citations, budget, sensitive)
    if redact((context,), sensitive) is None:
        context = "核验，待复核；示范条款，待复核"
    fragments = (stance_token, context, text)
    if (
        len(fragments) > MAX_FRAGMENTS_PER_CALL
        or sum(map(len, fragments)) > MAX_TOTAL_FRAGMENT_CHARS
        or redact(fragments, sensitive) is None
    ):
        return None, "context_unsafe"
    return fragments, None


def build_basis(anchor: dict, risk: dict, citations: list[dict], retrieval: dict,
                summaries: list[dict] | None = None, pending: bool | None = None) -> dict:
    if summaries is None or pending is None:
        summaries, pending = risk_sources_summary(risk)
    if not citations:
        status = "insufficient"
        note = "无充分依据：未检索到可回查的示范条款依据，修改建议仅供复核，请人工核对。"
        if pending:
            note += "风险来源依据待复核。"
        note += "不构成法律意见。"
    elif pending:
        status = "pending_review"
        note = "待复核：已检索到可回查的示范条款，但风险来源依据核验尚未通过或待复核；修改建议仅供参考，请人工核对。"
    else:
        status = "sufficient"
        note = "依据充分：合同原文、风险来源核验与示范条款均可回查；修改建议仅供参考，不构成法律意见。"
    return {
        "status": status, "sufficient": status == "sufficient", "note": note,
        "contract_evidence": [dict(anchor)], "risk_sources": summaries,
        "citations": citations, "retrieval": retrieval,
    }
