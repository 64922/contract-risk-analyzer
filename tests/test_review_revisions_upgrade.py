"""条款修订 0008 旧库升级、级联清理与历史记录保留测试。"""
import json

from fastapi.testclient import TestClient
import httpx
import pytest

from backend.cloud import SensitiveValues
from knowledge_support import HashingEmbedder, built_storage  # noqa: F401 供 pytest fixture 使用
from revision_support import (
    ANCHOR, ANCHOR_START, ANCHOR_TEXT, API_SETTINGS, BODY, VALID_REVISION, app_for,
    cloud_response, configure_cloud, sample_risk, start_review, wait_review,
)


def test_upgrade_from_0008_preserves_records_and_delete_cascades(tmp_path):
    from pathlib import Path
    import sqlite3
    from uuid import uuid4

    from alembic import command
    from alembic.config import Config
    from backend.app import create_app
    from backend.database import connect, migrate

    db = tmp_path / "legacy.sqlite3"
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "backend/migrations"))
    engine = connect(db)
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0008_review_agents")
    engine.dispose()
    key = str(uuid4())
    original = "采购合同\n第一条 付款\n甲方应于验收合格后付款。"
    excerpt = "甲方应于验收合格后付款。"
    start = original.index(excerpt)
    anchor = {"start": start, "end": len(original), "text": excerpt}
    suggestion = anchor | {"replacement": "甲方应于验收合格后十日内付款。"}
    finding = {
        "rule_id": "PAY-01", "category": "payment", "title": "付款期限待确定", "party": "party_b",
        "severity": "medium", "source": "本地规则", "trigger": "缺少期限",
        "evidence": {"kind": "excerpt", "anchors": [anchor]},
    }
    risk = {
        "id": "b" * 64, "party": "party_b", "category": "payment", "title": "付款期限待确定",
        "severity": "medium", "points": 16, "location": {"kind": "excerpt", "start": start, "end": len(original)},
        "sources": [finding], "suggestion": suggestion,
    }
    run = {
        "status": "available", "version": "legacy", "coverage": "full", "message": "旧规则结果",
        "evaluated_rule_ids": ["PAY-01"], "findings": [finding],
    }
    decisions = {risk["id"]: {
        "state": "adopted", "revision": 1,
        "adoption": {"suggestion": suggestion, "adopted_at": "2026-12-16T00:00:00+00:00"},
    }}
    with sqlite3.connect(db) as connection:
        connection.execute(
            "INSERT INTO documents (id, filename, original, body, parsed) VALUES (?, ?, ?, ?, NULL)",
            (key, "旧修订合同.txt", original.encode(), original),
        )
        connection.execute(
            "INSERT INTO reviews (id, document_id, contract_type, party_a, party_b, stance, created_at, "
            "cloud_enabled) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (key, key, "sale", "甲", "乙", "neutral", "2026-12-16T00:00:00+00:00", 0),
        )
        connection.execute("INSERT INTO review_rule_runs VALUES (?, ?)", (key, json.dumps(run, ensure_ascii=False)))
        connection.execute(
            "INSERT INTO review_risk_snapshots VALUES (?, ?, ?)",
            (key, json.dumps({
                "status": "available", "coverage": "full", "message": "旧规则结果",
                "score": 16, "uncapped_score": 16, "high_count": 0, "risks": [risk],
            }, ensure_ascii=False), json.dumps(decisions, ensure_ascii=False)),
        )
        connection.execute(
            "INSERT INTO review_agent_runs VALUES (?, ?)",
            (key, json.dumps({"status": "unavailable", "message": "旧智能体记录"}, ensure_ascii=False)),
        )
    migrate(db)
    with sqlite3.connect(db) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0010_contract_qa"
        columns = [row[1] for row in connection.execute("PRAGMA table_info(review_revisions)")]
        assert columns == ["review_id", "payload"]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    with TestClient(create_app(db), base_url="http://127.0.0.1") as client:
        path = f"/api/reviews/{key}"
        risks = client.get(path + "/risks").json()
        assert risks["risks"][0]["state"] == "adopted"
        assert risks["risks"][0]["adoption"] == decisions[risk["id"]]["adoption"]
        view = client.get(path + "/revisions").json()
        entry = view["revisions"][0]
        assert entry["state"] == "adopted" and entry["local_suggestion"] == suggestion
        assert entry["draft"] is None and entry["error"] is None and entry["status"] == "none"
        assert client.get(path + "/agents").json()["message"] == "旧智能体记录"
        assert client.delete(path).status_code == 200
    with sqlite3.connect(db) as connection:
        for table in ("review_revisions", "review_risk_snapshots", "review_agent_runs", "review_rule_runs"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table} WHERE review_id = ?", (key,)).fetchone()[0] == 0
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
