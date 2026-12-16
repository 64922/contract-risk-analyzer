"""按原文位置融合风险。评分与证据留在快照中，处置独立保存。"""
from bisect import bisect_right
from hashlib import sha256
import json
import re

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.models import Document, Review, ReviewRiskSnapshot, ReviewRuleRun, Workflow
from contract_nlp.clauses import line_segments


POINTS = {"high": 32, "medium": 16, "low": 6}


def numbered_sections(body, parsed):
    segments = (parsed or {}).get("segments", ())
    headings = [index for index, segment in enumerate(segments) if segment["kind"] == "heading"]
    sections = []
    for first, stop in zip(headings, headings[1:] + [len(segments)]):
        start, heading_end = segments[first]["original"]
        end = segments[stop - 1]["original"][1]
        if (0 <= start < heading_end <= end <= len(body)
                and re.match(r"第[一二三四五六七八九十百千零〇\d]+条", body[start:heading_end].lstrip())):
            sections.append((start, end))
    return sections


def fuse_findings(review_id, body, findings, parsed=None):
    clauses = [(start, end) for start, end, _ in line_segments(body)]
    starts = [start for start, _ in clauses]
    sections = numbered_sections(body, parsed)
    section_starts = [start for start, _ in sections]
    groups = {}
    for finding in findings:
        evidence = finding["evidence"]
        for anchor in evidence["anchors"]:
            if not 0 <= anchor["start"] < anchor["end"] <= len(body) or body[anchor["start"]:anchor["end"]] != anchor["text"]:
                raise ValueError("风险证据与合同原文不一致")
        if evidence["kind"] == "missing":
            scope = evidence["scope"]
            if not 0 <= scope["start"] < scope["end"] <= len(body):
                raise ValueError("缺失条款核查范围超出原文")
            location = ("missing", scope["clause_label"])
        else:
            # 跨段检查以首个主证据所在条款归组，其余证据只提供补充定位。
            anchor = evidence["anchors"][0]
            index = bisect_right(starts, anchor["start"]) - 1
            if index < 0:
                raise ValueError("风险证据不在合同条款内")
            start, end = clauses[index]
            if not start <= anchor["start"] < end:
                raise ValueError("风险证据不在合同条款内")
            section_index = bisect_right(section_starts, anchor["start"]) - 1
            if section_index >= 0 and anchor["end"] <= sections[section_index][1]:
                start, end = sections[section_index]
            location = ("excerpt", start, end)
        key = (location, finding["party"], finding["category"])
        sources = groups.setdefault(key, [])
        if finding not in sources:
            sources.append(finding)

    risks = []
    for (location, party, category), sources in groups.items():
        sources.sort(key=lambda source: (
            -POINTS[source["severity"]], source["source"], source.get("rule_id") or "", source["title"],
        ))
        strongest = sources[0]
        identifier = sha256(json.dumps((review_id, location, party, category)).encode()).hexdigest()
        risk = {
            "id": identifier, "party": party, "category": category, "title": strongest["title"],
            "severity": strongest["severity"], "points": POINTS[strongest["severity"]],
            "location": {"kind": "excerpt", "start": location[1], "end": location[2]}
            if location[0] == "excerpt" else {"kind": "missing", "clause_label": location[1]},
            "sources": sources,
        }
        for source in sources:
            suggestion = source.get("suggestion")
            if suggestion is None:
                continue
            start, end = suggestion["start"], suggestion["end"]
            if (not 0 <= start < end <= len(body) or body[start:end] != suggestion["text"]
                    or not isinstance(suggestion["replacement"], str)):
                raise ValueError("建议所引用的内容与合同原文不一致")
            risk.setdefault("suggestion", suggestion)
        risks.append(risk)
    return sorted(risks, key=lambda risk: (risk["location"].get("start", len(body)), risk["id"]))


def persist_snapshot(db, review, body, run, parsed=None, semantic_findings=None):
    findings = list(run["findings"])
    if semantic_findings:
        findings.extend(semantic_findings)
    risks = fuse_findings(review.id, body, findings, parsed)
    if review.cloud_enabled:
        # 开启云端增强时，每项来源都保留核验状态；后续核验节点会更新。
        for risk in risks:
            for source in risk["sources"]:
                source.setdefault("verification", {
                    "status": "pending_review", "note": "等待依据核验。", "citations": [],
                })
    raw = sum(risk["points"] for risk in risks)
    high = sum(risk["severity"] == "high" for risk in risks)
    payload = {
        "status": "available", "coverage": run["coverage"], "message": run.get("message", ""),
        "rule_message": run.get("message", ""), "rule_coverage": run["coverage"],
        "rule_version": run.get("version"), "score": min(100, raw), "uncapped_score": raw,
        "high_count": high, "risks": risks,
    }
    existing = db.get(ReviewRiskSnapshot, review.id)
    if existing is None:
        snapshot = ReviewRiskSnapshot(review_id=review.id, payload=payload, decisions={})
        db.add(snapshot)
    else:
        snapshot = existing
        # 重试补齐语义结果时重建风险清单，保留既有处理决定并按风险标识重新关联。
        snapshot.payload = payload
    review.risk_level = max((risk["severity"] for risk in risks), key=POINTS.__getitem__, default="low")
    review.score = snapshot.payload["score"]
    review.risk_count = len(risks)
    review.risk_coverage = run["coverage"]
    review.pending_count = sum(
        snapshot.decisions.get(risk["id"], {}).get("state", "pending") == "pending" for risk in risks
    )
    return snapshot


def backfill_snapshots(engine):
    # 旧库只回填已保存的规则结果，无规则结果的历史记录仍显示结果未就绪。
    with Session(engine) as db, db.begin():
        rows = db.execute(
            select(Review, Document.body, ReviewRuleRun.payload, Document.parsed)
            .join(ReviewRuleRun, ReviewRuleRun.review_id == Review.id)
            .join(Document, Review.document_id == Document.id)
            .outerjoin(ReviewRiskSnapshot, ReviewRiskSnapshot.review_id == Review.id)
            .outerjoin(Workflow, Workflow.review_id == Review.id)
            .where(ReviewRiskSnapshot.review_id.is_(None),
                   or_(Workflow.review_id.is_(None), Workflow.status.in_(("completed", "partial"))))
        ).yield_per(50)
        for review, body, run, parsed in rows:
            persist_snapshot(db, review, body, run, parsed)


def read_snapshot(snapshot):
    risks = [risk | {"state": "pending", "revision": 0, "adoption": None} | snapshot.decisions.get(risk["id"], {})
             for risk in snapshot.payload["risks"]]
    return snapshot.payload | {
        "risks": risks,
        "pending_count": sum(risk["state"] == "pending" for risk in risks),
    }
