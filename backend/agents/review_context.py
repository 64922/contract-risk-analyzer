"""本机本地规则与要素提取上下文摘要：只保留标识、类别、位置与标签，供受控选择使用。"""
from __future__ import annotations

MAX_RULES = 100
MAX_ANCHORS = 10
MAX_ENTITIES = 200
MAX_CLAUSES = 200
MAX_TITLE_CHARS = 160
MAX_TRIGGER_CHARS = 300


def _span(start: object, end: object) -> dict | None:
    if (
        isinstance(start, int) and not isinstance(start, bool)
        and isinstance(end, int) and not isinstance(end, bool)
        and 0 <= start < end
    ):
        return {"start": start, "end": end}
    return None


def _text(value: object, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def summarize_local_review_context(rule_payload: object, extraction_payload: object) -> dict:
    rules: list[dict] = []
    if isinstance(rule_payload, dict):
        findings = rule_payload.get("findings")
        for finding in findings if isinstance(findings, list) else []:
            if not isinstance(finding, dict) or len(rules) >= MAX_RULES:
                continue
            anchors: list[dict] = []
            missing = False
            evidence = finding.get("evidence")
            if isinstance(evidence, dict):
                missing = evidence.get("kind") == "missing"
                raw_anchors = evidence.get("anchors")
                for anchor in raw_anchors if isinstance(raw_anchors, list) else []:
                    if len(anchors) >= MAX_ANCHORS:
                        break
                    if isinstance(anchor, dict):
                        span = _span(anchor.get("start"), anchor.get("end"))
                        if span is not None:
                            anchors.append(span)
            rules.append({
                "rule_id": _text(finding.get("rule_id"), 32),
                "category": _text(finding.get("category"), 40),
                "title": _text(finding.get("title"), MAX_TITLE_CHARS),
                "severity": _text(finding.get("severity"), 16),
                "party": _text(finding.get("party"), 16),
                "trigger": _text(finding.get("trigger"), MAX_TRIGGER_CHARS),
                "anchors": anchors,
                "missing": missing,
            })
    entities: list[dict] = []
    clauses: list[dict] = []
    extraction_status = "unavailable"
    if isinstance(extraction_payload, dict):
        status = extraction_payload.get("status")
        if status in {"available", "unavailable", "pending"}:
            extraction_status = status
        if extraction_status == "available":
            raw_entities = extraction_payload.get("entities")
            for entity in raw_entities if isinstance(raw_entities, list) else []:
                if len(entities) >= MAX_ENTITIES or not isinstance(entity, dict):
                    continue
                span = _span(entity.get("start"), entity.get("end"))
                if span is None:
                    continue
                entities.append({
                    "label": _text(entity.get("label"), 32),
                    "start": span["start"], "end": span["end"],
                    "source": _text(entity.get("source"), 16),
                })
            raw_clauses = extraction_payload.get("clauses")
            for clause in raw_clauses if isinstance(raw_clauses, list) else []:
                if len(clauses) >= MAX_CLAUSES or not isinstance(clause, dict):
                    continue
                span = _span(clause.get("start"), clause.get("end"))
                raw_labels = clause.get("labels")
                labels = [
                    label.strip()[:40] for label in raw_labels
                    if isinstance(label, str) and label.strip()
                ] if isinstance(raw_labels, list) else []
                if span is None or not labels:
                    continue
                sources = clause.get("sources")
                clauses.append({
                    "start": span["start"], "end": span["end"],
                    "labels": labels[:20],
                    "sources": sorted(str(key)[:40] for key in sources)[:20]
                    if isinstance(sources, dict) else [],
                })
    return {
        "version": _text(rule_payload.get("version"), 64) if isinstance(rule_payload, dict) else "",
        "coverage": _text(rule_payload.get("coverage"), 16) if isinstance(rule_payload, dict) else "",
        "rules": rules,
        "extraction": {"status": extraction_status, "entities": entities, "clauses": clauses},
    }
