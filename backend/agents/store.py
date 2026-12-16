"""受控智能体运行结果的持久化载荷。"""
from sqlalchemy.orm import Session

from backend.models import ReviewAgentRun

STAGE_KEYS = ("semantic", "retrieval", "verification")


def empty_stage() -> dict:
    return {"status": "waiting", "reason": None, "message": ""}


def new_agent_payload(cloud_enabled: bool) -> dict:
    return {
        "status": "pending",
        "message": "正在执行语义审查与依据核验。",
        "cloud_enabled": bool(cloud_enabled),
        "semantic": {
            "status": "waiting", "reason": None, "message": "",
            "findings": [], "rejected": {"count": 0, "reasons": {}}, "filtered_by_stance": 0,
            "model_calls": 0, "tool_calls": 0, "audit": [],
        },
        "retrieval": {
            "status": "waiting", "reason": None, "message": "",
            "version": None, "mode": "hybrid", "items": [], "by_finding": {},
            "queries": [], "tool_calls": 0, "audit": [],
        },
        "verification": {
            "status": "waiting", "reason": None, "message": "",
            "results": [], "tool_calls": 0, "audit": [],
        },
    }


def get_or_create_agent_run(db: Session, review_id: str, cloud_enabled: bool) -> ReviewAgentRun:
    row = db.get(ReviewAgentRun, review_id)
    if row is None:
        row = ReviewAgentRun(review_id=review_id, payload=new_agent_payload(cloud_enabled))
        db.add(row)
        db.flush()
    return row


def read_agent_payload(db: Session, review_id: str) -> dict | None:
    row = db.get(ReviewAgentRun, review_id)
    return row.payload if row is not None else None


def save_stage(db: Session, review_id: str, cloud_enabled: bool, stage: str, value: dict) -> dict:
    if stage not in STAGE_KEYS:
        raise ValueError("未知智能体阶段")
    row = get_or_create_agent_run(db, review_id, cloud_enabled)
    payload = dict(row.payload)
    payload[stage] = value
    row.payload = payload
    db.flush()
    return payload


def save_summary(db: Session, review_id: str, cloud_enabled: bool, status: str, message: str) -> dict:
    row = get_or_create_agent_run(db, review_id, cloud_enabled)
    payload = dict(row.payload)
    payload["status"] = status
    payload["message"] = message
    payload["cloud_enabled"] = bool(cloud_enabled)
    row.payload = payload
    db.flush()
    return payload
