"""条款修订草案的持久化、视图与采纳快照。"""
from copy import deepcopy

from sqlalchemy.orm import Session

from backend.models import ReviewRevision


def new_revision_payload() -> dict:
    return {"risks": {}}


def read_revision_payload(db: Session, review_id: str) -> dict | None:
    row = db.get(ReviewRevision, review_id)
    if row is None or not isinstance(row.payload, dict):
        return None
    return deepcopy(row.payload)


def get_revision_entry(payload: dict | None, risk_id: str) -> dict | None:
    if not isinstance(payload, dict):
        return None
    risks = payload.get("risks")
    if not isinstance(risks, dict):
        return None
    entry = risks.get(risk_id)
    return deepcopy(entry) if isinstance(entry, dict) else None


def save_revision_entry(db: Session, review_id: str, risk_id: str, entry: dict) -> dict:
    row = db.get(ReviewRevision, review_id)
    payload = deepcopy(row.payload) if row is not None and isinstance(row.payload, dict) else new_revision_payload()
    risks = payload.get("risks")
    if not isinstance(risks, dict):
        risks = {}
        payload["risks"] = risks
    risks[risk_id] = deepcopy(entry)
    if row is None:
        row = ReviewRevision(review_id=review_id, payload=payload)
        db.add(row)
    else:
        row.payload = payload
    db.flush()
    return deepcopy(entry)


def completed_revision_draft(db: Session, review_id: str, risk_id: str) -> dict | None:
    entry = get_revision_entry(read_revision_payload(db, review_id), risk_id)
    if entry is None or entry.get("status") != "completed":
        return None
    draft = entry.get("draft")
    if not isinstance(draft, dict) or not isinstance(draft.get("suggestion"), dict):
        return None
    return deepcopy(draft)


def revision_entry(risk: dict, decision: dict, persisted: dict | None) -> dict:
    decision = decision if isinstance(decision, dict) else {}
    state = decision.get("state", "pending")
    revision = decision.get("revision", 0)
    adoption = decision.get("adoption")
    persisted = persisted if isinstance(persisted, dict) else None
    status = persisted.get("status") if persisted and persisted.get("status") in {"completed", "failed"} else "none"
    draft = persisted.get("draft") if status == "completed" and isinstance(persisted.get("draft"), dict) else None
    error = persisted.get("error") if status == "failed" and isinstance(persisted.get("error"), dict) else None
    return {
        "risk_id": risk["id"],
        "risk_title": risk.get("title", "") if isinstance(risk.get("title"), str) else "",
        "risk_severity": risk.get("severity") if isinstance(risk.get("severity"), str) else None,
        "risk_category": risk.get("category") if isinstance(risk.get("category"), str) else None,
        "local_suggestion": deepcopy(risk.get("suggestion")) if isinstance(risk.get("suggestion"), dict) else None,
        "status": status,
        "draft": deepcopy(draft),
        "error": deepcopy(error),
        "attempts": int(persisted.get("attempts", 0)) if persisted else 0,
        "updated_at": persisted.get("updated_at") if persisted else None,
        "audit": deepcopy(persisted.get("audit", [])) if persisted else [],
        "model_calls": int(persisted.get("model_calls", 0)) if persisted else 0,
        "tool_calls": int(persisted.get("tool_calls", 0)) if persisted else 0,
        "state": state,
        "revision": revision,
        "adoption": deepcopy(adoption),
    }


def revisions_view(snapshot, payload: dict | None = None) -> dict:
    decisions = snapshot.decisions if isinstance(snapshot.decisions, dict) else {}
    entries = []
    for risk in snapshot.payload.get("risks", []):
        if not isinstance(risk, dict) or not isinstance(risk.get("id"), str):
            continue
        decision = decisions.get(risk["id"], {"state": "pending", "revision": 0, "adoption": None})
        persisted = get_revision_entry(payload, risk["id"])
        entries.append(revision_entry(risk, decision, persisted))
    return {
        "status": "available",
        "message": "已读取条款修订草案与处理记录。",
        "revisions": entries,
    }


def agent_adoption(draft: dict, adopted_at: str) -> dict:
    suggestion = deepcopy(draft["suggestion"])
    return {
        "suggestion": suggestion,
        "diff": {"original": suggestion.get("text", ""), "replacement": suggestion.get("replacement", "")},
        "adopted_at": adopted_at,
        "source": draft.get("source") if isinstance(draft.get("source"), str) else "条款修订智能体",
        "reason": draft.get("reason", ""),
        "impact": draft.get("impact", ""),
        "basis": deepcopy(draft.get("basis")),
        "generated_at": draft.get("generated_at"),
    }


def local_adoption(suggestion: dict, adopted_at: str) -> dict:
    stored = deepcopy(suggestion)
    return {
        "suggestion": stored,
        "diff": {"original": stored.get("text", ""), "replacement": stored.get("replacement", "")},
        "adopted_at": adopted_at,
        "source": "本地规则",
    }
