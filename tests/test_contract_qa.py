"""合同智能问答的范围隔离、引用校验、SSE、取消、降级与持久化测试。"""
from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from knowledge_support import HashingEmbedder, built_storage  # noqa: F401 供 pytest fixture 使用


BODY = (
    "采购合同\n"
    "第一条 合同价款\n合同总金额为人民币 128,000 元（含税）。\n"
    "第二条 付款\n甲方应于交付验收合格后31日内付款。\n"
    "第三条 保密\n双方应对履约中知悉的商业秘密保密，期限为合同终止后2年。\n"
    "第四条 违约\n甲方不承担任何违约责任。"
)

API_SETTINGS = {
    "contract_type": "sale", "parties": ["测试采购方", "测试供货方"],
    "party_roles": ["买方", "卖方"], "stance": "neutral", "cloud_enabled": False,
}


def configure_cloud(monkeypatch, *, key="sk-test-qa-secret", pricing=True):
    if key is None:
        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    else:
        monkeypatch.setenv("DEEPSEEK_API_KEY", key)
    if pricing:
        monkeypatch.setenv("DEEPSEEK_PRICING_VERIFIED_AT", datetime.now(UTC).isoformat())
    else:
        monkeypatch.delenv("DEEPSEEK_PRICING_VERIFIED_AT", raising=False)


def cloud_response(content):
    return httpx.Response(200, json={
        "model": "deepseek-flash",
        "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70},
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
    })


def parse_sse(text: str):
    """解析本项目 SSE：保留事件序号、事件名、JSON 数据，忽略注释心跳。"""
    events = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        lines = [line for line in block.splitlines() if line and not line.startswith(":")]
        if not lines:
            continue
        event_id = None
        event = "message"
        data_lines = []
        for line in lines:
            field, _, value = line.partition(":")
            value = value[1:] if value.startswith(" ") else value
            if field == "id":
                event_id = int(value)
            elif field == "event":
                event = value
            elif field == "data":
                data_lines.append(value)
        assert data_lines, block
        events.append((event_id, event, json.loads("\n".join(data_lines))))
    return events


def app_for(db, artifact_root, **options):
    from backend.app import create_app

    options.setdefault("qa_chunk_delay", 0)
    return create_app(
        db, artifact_root=artifact_root, knowledge_embedder=HashingEmbedder(), **options,
    )


def start_review(client, body=BODY, name="合同问答测试.txt", **overrides):
    from test_documents import upload

    document = upload(client, name, body.encode()).json()
    settings = API_SETTINGS | overrides
    response = client.put(f'/api/documents/{document["id"]}/confirmation', json=settings)
    assert response.status_code == 200, response.text
    return response.json()["id"], response.json()["document_id"]


def wait_review(client, review_id):
    from test_workflow import events

    return events(client.get(f"/api/reviews/{review_id}/workflow/events"))[-1][1]


def ask(client, review_id, question):
    response = client.post(f"/api/reviews/{review_id}/qa/questions", json={"question": question})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return parse_sse(response.text)


def test_migration_0010_fresh_upgrade_and_cascade(tmp_path):
    import sqlite3
    from uuid import uuid4

    from alembic import command
    from alembic.config import Config

    from backend.app import create_app
    from backend.database import connect, migrate

    fresh = tmp_path / "fresh.sqlite3"
    migrate(fresh)
    with sqlite3.connect(fresh) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0010_contract_qa"
        columns = [row[1] for row in connection.execute("PRAGMA table_info(review_qa_messages)")]
        assert columns == [
            "id", "review_id", "sequence", "question", "answer", "status",
            "citations", "payload", "created_at", "updated_at",
        ]
        foreign_keys = connection.execute("PRAGMA foreign_key_list(review_qa_messages)").fetchall()
        assert any(row[2] == "reviews" and row[3] == "review_id" and row[6].upper() == "CASCADE"
                   for row in foreign_keys)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    legacy = tmp_path / "legacy.sqlite3"
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "backend/migrations"))
    engine = connect(legacy)
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0009_review_revisions")
    engine.dispose()
    key = str(uuid4())
    original = "采购合同\n第一条 付款\n甲方应于验收合格后付款。"
    excerpt = "甲方应于验收合格后付款。"
    start = original.index(excerpt)
    anchor = {"start": start, "end": len(original), "text": excerpt}
    finding = {
        "rule_id": "PAY-01", "category": "payment", "title": "付款期限待确定", "party": "party_b",
        "severity": "medium", "source": "本地规则", "trigger": "缺少期限",
        "evidence": {"kind": "excerpt", "anchors": [anchor]},
    }
    risk = {
        "id": "b" * 64, "party": "party_b", "category": "payment", "title": "付款期限待确定",
        "severity": "medium", "points": 16, "location": {"kind": "excerpt", "start": start, "end": len(original)},
        "sources": [finding],
    }
    run = {
        "status": "available", "version": "legacy", "coverage": "full", "message": "旧规则结果",
        "evaluated_rule_ids": ["PAY-01"], "findings": [finding],
    }
    with sqlite3.connect(legacy) as connection:
        connection.execute(
            "INSERT INTO documents (id, filename, original, body, parsed) VALUES (?, ?, ?, ?, NULL)",
            (key, "旧问答合同.txt", original.encode(), original),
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
            }, ensure_ascii=False), "{}"),
        )
        connection.execute(
            "INSERT INTO review_revisions VALUES (?, ?)",
            (key, json.dumps({"risks": {}}, ensure_ascii=False)),
        )
        connection.execute(
            "INSERT INTO review_agent_runs VALUES (?, ?)",
            (key, json.dumps({"status": "unavailable", "message": "旧智能体记录"}, ensure_ascii=False)),
        )
    migrate(legacy)
    with sqlite3.connect(legacy) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0010_contract_qa"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    with TestClient(create_app(legacy), base_url="http://127.0.0.1") as client:
        path = f"/api/reviews/{key}"
        assert client.get(path + "/risks").json()["score"] == 16
        assert client.get(path + "/revisions").json()["status"] == "available"
        assert client.get(path + "/agents").json()["message"] == "旧智能体记录"
        history = client.get(path + "/qa").json()
        assert history["status"] == "available" and history["messages"] == []
        assert client.delete(path).status_code == 200
    with sqlite3.connect(legacy) as connection:
        for table in ("review_qa_messages", "review_revisions", "review_risk_snapshots", "review_agent_runs"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table} WHERE review_id = ?", (key,)).fetchone()[0] == 0
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_cloud_disabled_answers_with_local_retrieval_only_and_zero_egress(
    tmp_path, monkeypatch, built_storage, caplog,
):
    from backend.database import migrate

    configure_cloud(monkeypatch)
    sent = []

    async def handle(request):
        sent.append(request)
        return cloud_response("{}")

    db = tmp_path / "local-only.sqlite3"
    migrate(db)
    with TestClient(
        app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, _ = start_review(client)
        wait_review(client, review_id)
        events = ask(client, review_id, "合同金额是多少？")
        assert [event_id for event_id, _, _ in events] == list(range(1, len(events) + 1))
        assert events[0][1] == "start" and events[1][1] == "phase"
        assert any(name == "retrieval" for _, name, _ in events)
        assert any(name == "citation" for _, name, _ in events)
        deltas = [data["delta"] for _, name, data in events if name == "delta"]
        assert len(deltas) >= 2
        terminal_id, terminal_name, terminal = events[-1]
        assert terminal_name == "done"
        assert terminal["status"] == "completed" and terminal["mode"] == "local"
        assert terminal["answer"] == "".join(deltas)
        assert "未开启云端增强" in terminal["notice"] and "未发送任何内容" in terminal["notice"]
        assert terminal["cloud_enabled"] is False
        assert terminal["error"] is None
        assert terminal["evidence_status"] == "sufficient"
        citations = terminal["citations"]
        assert any(c["kind"] == "contract" for c in citations)
        contract = next(c for c in citations if c["kind"] == "contract")
        assert BODY[contract["start"]:contract["end"]] == contract["text"]
        assert "128,000" in contract["text"]
        segment = client.get(f"/api/reviews/{review_id}").json()["parsed"]["segments"][contract["paragraph"]["row"]]
        assert segment["original"][0] <= contract["start"] < contract["end"] <= segment["original"][1]
        knowledge = [c for c in citations if c["kind"] == "knowledge"]
        if knowledge:
            item = client.get(f"/api/knowledge/items/{knowledge[0]['item_id']}").json()["item"]
            assert knowledge[0]["quote"] in item["body"]
            assert knowledge[0]["source"]["snapshot_sha256"] == item["source"]["snapshot_sha256"]
            assert knowledge[0]["source"]["summary"] == item["source"]["summary"]
            assert "sale" in item["contract_types"] or "common" in item["contract_types"]
        emitted = [data["citation"] for _, name, data in events if name == "citation"]
        assert emitted == citations
        assert sent == []
        assert not (db.parent / "runtime" / "deepseek-budget.sqlite3").exists()
        history = client.get(f"/api/reviews/{review_id}/qa").json()
        assert history["cloud_enabled"] is False
        assert len(history["messages"]) == 1
        saved = history["messages"][0]
        assert saved["question"] == "合同金额是多少？"
        assert saved["answer"] == terminal["answer"]
        assert saved["citations"] == citations
        assert saved["sequence"] == 1 and saved["status"] == "completed"
        assert saved["completed_at"]
        # 日志不记录问题、回答或合同正文。
        logs = "\n".join(record.getMessage() for record in caplog.records)
        assert "合同金额是多少" not in logs and "128,000" not in logs
        assert "甲方应于交付验收合格" not in logs
