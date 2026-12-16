"""合同问答消息的 SQLite 持久化、视图组装与中断恢复。"""
from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import func, inspect, select, text as sql_text
from sqlalchemy.orm import Session

from backend.agents.qa_messages import CLOUD_REVIEW_NOTICE
from backend.models import Review, ReviewQaMessage


TERMINAL = frozenset({"completed", "failed", "cancelled"})


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def empty_payload(*, mode: str, cloud_enabled: bool) -> dict:
    return {
        "mode": mode,
        "cloud_enabled": bool(cloud_enabled),
        "evidence_status": None,
        "review_required": False,
        "notice": "",
        "error": None,
        "retrieval": None,
        "rejected_citations": {"count": 0, "reasons": {}},
        "audit": [],
        "model_calls": 0,
        "completed_at": None,
    }


def message_view(row: ReviewQaMessage) -> dict:
    payload = row.payload if isinstance(row.payload, dict) else {}
    citations = row.citations if isinstance(row.citations, list) else []
    rejected = payload.get("rejected_citations")
    notice = payload.get("notice")
    evidence_status = payload.get("evidence_status")
    review_required = bool(payload.get("review_required", False))
    if row.status == "completed" and payload.get("mode") == "cloud" and evidence_status == "sufficient":
        # 旧记录的依据状态仅核对了引用锚点，读出时按现有问答语义展示。
        evidence_status, review_required, notice = "pending_review", True, CLOUD_REVIEW_NOTICE
    return {
        "id": row.id,
        "review_id": row.review_id,
        "sequence": row.sequence,
        "question": row.question,
        "answer": row.answer,
        "status": row.status,
        "mode": payload.get("mode"),
        "cloud_enabled": bool(payload.get("cloud_enabled", False)),
        "evidence_status": evidence_status,
        "review_required": review_required,
        "notice": notice if isinstance(notice, str) else "",
        "citations": deepcopy(citations),
        "rejected_citations": deepcopy(rejected) if isinstance(rejected, dict) else {"count": 0, "reasons": {}},
        "error": deepcopy(payload.get("error")),
        "retrieval": deepcopy(payload.get("retrieval")),
        "audit": deepcopy(payload.get("audit")) if isinstance(payload.get("audit"), list) else [],
        "model_calls": int(payload.get("model_calls", 0) or 0),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "completed_at": payload.get("completed_at"),
    }


def review_cloud_enabled(engine, review_id: str) -> bool | None:
    with Session(engine) as db:
        review = db.get(Review, review_id)
        return None if review is None else bool(review.cloud_enabled)


def create_message(engine, review_id: str, question: str, *, cloud_enabled: bool) -> dict | None:
    with Session(engine) as db:
        db.execute(sql_text("BEGIN IMMEDIATE"))
        review = db.get(Review, review_id)
        if review is None:
            db.rollback()
            return None
        sequence = (db.scalar(
            select(func.max(ReviewQaMessage.sequence)).where(ReviewQaMessage.review_id == review_id)
        ) or 0) + 1
        timestamp = now()
        row = ReviewQaMessage(
            id=str(uuid4()), review_id=review_id, sequence=sequence, question=question,
            answer="", status="running", citations=[],
            payload=empty_payload(mode="cloud" if cloud_enabled else "local", cloud_enabled=cloud_enabled),
            created_at=timestamp, updated_at=timestamp,
        )
        db.add(row)
        db.commit()
        return message_view(row)


def checkpoint_message(
    engine, review_id: str, message_id: str, *,
    answer: str | None = None,
    citations: list | None = None,
    payload_updates: dict | None = None,
) -> dict | None:
    """仅更新仍在运行的问答消息进度；终态不会被流式进度覆盖。"""
    with Session(engine) as db:
        db.execute(sql_text("BEGIN IMMEDIATE"))
        row = db.get(ReviewQaMessage, message_id)
        if row is None or row.review_id != review_id:
            db.rollback()
            return None
        if row.status != "running":
            db.rollback()
            return message_view(row)
        if answer is not None:
            row.answer = answer
        if citations is not None:
            row.citations = deepcopy(citations)
        payload = deepcopy(row.payload) if isinstance(row.payload, dict) else {}
        if payload_updates:
            payload.update(deepcopy(payload_updates))
        row.payload = payload
        row.updated_at = now()
        db.commit()
        return message_view(row)


def finalize_message(
    engine, review_id: str, message_id: str, *,
    status: str,
    answer: str | None = None,
    citations: list | None = None,
    payload_updates: dict | None = None,
) -> dict | None:
    """原子写入终态：已有 completed/failed/cancelled 时直接返回既有终态，不覆盖。"""
    if status not in TERMINAL:
        raise ValueError("问答消息终态无效")
    with Session(engine) as db:
        db.execute(sql_text("BEGIN IMMEDIATE"))
        row = db.get(ReviewQaMessage, message_id)
        if row is None or row.review_id != review_id:
            db.rollback()
            return None
        if row.status in TERMINAL:
            db.rollback()
            return message_view(row)
        row.status = status
        if answer is not None:
            row.answer = answer
        if citations is not None:
            row.citations = deepcopy(citations)
        payload = deepcopy(row.payload) if isinstance(row.payload, dict) else {}
        if payload_updates:
            payload.update(deepcopy(payload_updates))
        timestamp = now()
        if not payload.get("completed_at"):
            payload["completed_at"] = timestamp
        row.payload = payload
        row.updated_at = timestamp
        db.commit()
        return message_view(row)


def cancel_message_atomic(engine, review_id: str, message_id: str) -> dict | None:
    """取消落库：保留最新已保存的部分回答与引用，只把 running 转为 cancelled。"""
    with Session(engine) as db:
        db.execute(sql_text("BEGIN IMMEDIATE"))
        row = db.get(ReviewQaMessage, message_id)
        if row is None or row.review_id != review_id:
            db.rollback()
            return None
        if row.status in TERMINAL:
            db.rollback()
            return message_view(row)
        payload = deepcopy(row.payload) if isinstance(row.payload, dict) else {}
        if not row.answer:
            payload["mode"] = "local"
        if row.answer:
            payload["notice"] = "回答已取消，已保留已生成的部分内容。"
        elif row.citations:
            payload["notice"] = "回答已取消，已保留本机检索线索。"
        else:
            payload["notice"] = "回答已取消。"
        timestamp = now()
        payload["error"] = None
        payload["completed_at"] = payload.get("completed_at") or timestamp
        row.status = "cancelled"
        row.payload = payload
        row.updated_at = timestamp
        db.commit()
        return message_view(row)


def read_message(engine, review_id: str, message_id: str) -> dict | None:
    with Session(engine) as db:
        row = db.get(ReviewQaMessage, message_id)
        if row is None or row.review_id != review_id:
            return None
        return message_view(row)


def list_messages(engine, review_id: str) -> list[dict]:
    with Session(engine) as db:
        rows = db.scalars(
            select(ReviewQaMessage)
            .where(ReviewQaMessage.review_id == review_id)
            .order_by(ReviewQaMessage.sequence, ReviewQaMessage.id)
        ).all()
        return [message_view(row) for row in rows]


def recover_interrupted(engine) -> int:
    """服务重启后把未完成的回答标为失败，保留已有部分内容与引用。"""
    if not inspect(engine).has_table("review_qa_messages"):
        return 0
    with Session(engine) as db:
        rows = db.scalars(
            select(ReviewQaMessage).where(ReviewQaMessage.status == "running")
        ).all()
        timestamp = now()
        for row in rows:
            payload = deepcopy(row.payload) if isinstance(row.payload, dict) else {}
            payload["mode"] = "local"
            payload["error"] = {
                "code": "interrupted",
                "message": "本机服务重启，回答未完成。",
                "retryable": True,
            }
            payload["notice"] = "本机服务重启，回答未完成；已保留本机检索线索，可重新提问。"
            payload["completed_at"] = timestamp
            row.status = "failed"
            row.payload = payload
            row.updated_at = timestamp
        db.commit()
        return len(rows)
