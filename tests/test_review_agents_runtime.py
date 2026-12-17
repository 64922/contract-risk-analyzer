"""受控审查智能体取消、旧库升级与主存储真实检索测试。"""
import asyncio
import json
import os
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import httpx
import pytest

from backend.agents.retrieval import run_retrieval_stage
from backend.agents.verification import run_verification_stage
from backend.app import create_app
from backend.database import connect, migrate
from contract_knowledge import DEFAULT_VERSION
from contract_knowledge.searcher import load_searcher
from knowledge_support import built_storage
from test_review_agents import app_for, configure_cloud, start_review


def test_cloud_call_cancel_stops_workflow_without_waiting_for_timeout(
    tmp_path, monkeypatch, built_storage,
):
    from threading import Event

    configure_cloud(monkeypatch)
    entered = Event()

    async def hang(request):
        entered.set()
        await asyncio.Future()

    db = tmp_path / "cancel.sqlite3"
    migrate(db)
    with TestClient(
        app_for(db, built_storage, cloud_transport=httpx.MockTransport(hang), cloud_timeout=10),
        base_url="http://127.0.0.1",
    ) as client:
        review_id = start_review(client)
        url = f"/api/reviews/{review_id}/workflow"
        assert entered.wait(10)
        assert client.put(f"{url}/cancel").status_code == 200
        deadline = time.monotonic() + 5
        snapshot = client.get(url).json()
        while snapshot["status"] not in {"cancelled", "failed"} and time.monotonic() < deadline:
            time.sleep(0.05)
            snapshot = client.get(url).json()
        assert snapshot["status"] == "cancelled", snapshot
        assert snapshot["nodes"]["semantics"]["status"] == "cancelled"
        assert snapshot["nodes"]["result"]["status"] == "skipped"


def test_upgrade_from_0007_preserves_old_records_and_agent_api_reports_unavailable(tmp_path):
    db = tmp_path / "legacy.sqlite3"
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "backend/migrations"))
    engine = connect(db)
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0007_review_risks")
    engine.dispose()
    key = str(uuid4())
    original = "采购合同\n第一条 付款\n付款日期另行约定。"
    excerpt = "付款日期另行约定。"
    start = original.index(excerpt)
    finding = {
        "rule_id": "PAY-01", "category": "payment", "title": "付款期限待确定", "party": "party_b",
        "severity": "medium", "source": "本地规则", "trigger": "缺少期限",
        "evidence": {"kind": "excerpt", "anchors": [{"start": start, "end": len(original), "text": excerpt}]},
    }
    run = {
        "status": "available", "version": "legacy", "coverage": "full", "message": "旧规则结果",
        "evaluated_rule_ids": ["PAY-01"], "findings": [finding],
    }
    with sqlite3.connect(db) as connection:
        connection.execute(
            "INSERT INTO documents (id, filename, original, body, parsed) VALUES (?, ?, ?, ?, NULL)",
            (key, "旧合同.txt", original.encode(), original),
        )
        connection.execute(
            "INSERT INTO reviews (id, document_id, contract_type, party_a, party_b, stance, created_at, "
            "cloud_enabled) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (key, key, "sale", "甲", "乙", "neutral", "2026-12-16T00:00:00+00:00", 0),
        )
        connection.execute("INSERT INTO review_rule_runs VALUES (?, ?)", (key, json.dumps(run, ensure_ascii=False)))
        connection.execute(
            "INSERT INTO review_risk_snapshots VALUES (?, ?, ?)",
            (key, json.dumps({"status": "available", "coverage": "full", "message": "旧规则结果",
                              "score": 16, "uncapped_score": 16, "high_count": 0, "risks": []}),
             json.dumps({})),
        )
    migrate(db)
    with sqlite3.connect(db) as connection:
        version = connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        assert version == "0010_contract_qa"
        columns = [row[1] for row in connection.execute("PRAGMA table_info(review_agent_runs)")]
        assert columns == ["review_id", "payload"]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    with TestClient(create_app(db), base_url="http://127.0.0.1") as client:
        path = f"/api/reviews/{key}"
        assert client.get(path + "/rules").json() == run
        assert client.get(path + "/risks").json()["score"] == 16
        agents = client.get(path + "/agents").json()
        assert agents["status"] == "unavailable" and agents["message"]
        assert client.delete(path).status_code == 200


@pytest.mark.parametrize("elapsed,expected", [(25.125, "completed"), (61, "failed")])
def test_first_hybrid_search_includes_model_startup(monkeypatch, elapsed, expected):
    from backend.agents import retrieval, tools

    now = 0.0
    monkeypatch.setattr(retrieval, "monotonic", lambda: now)
    monkeypatch.setattr(tools, "monotonic", lambda: now)

    class Searcher:
        def search(self, query, **kwargs):
            nonlocal now
            now += elapsed
            return [{"id": "law-1"}]

    stage = run_retrieval_stage(
        review_id="cold", contract_type="sale", semantic={"findings": [{"source_id": "sem-1"}]},
        searcher_loader=Searcher, stop_check=lambda: None,
    )
    assert stage["status"] == expected
    if expected == "completed":
        assert stage["by_finding"] == {"sem-1": ["law-1"]}
    else:
        assert stage["reason"] == "timeout" and not stage["items"]


def test_real_knowledge_retrieval_and_verification_with_main_storage(monkeypatch):
    root = os.environ.get("CONTRACT_RISK_TEST_ARTIFACTS")
    if not root:
        pytest.skip("未设置 CONTRACT_RISK_TEST_ARTIFACTS，跳过主存储真实检索")
    searcher = load_searcher(Path(root), DEFAULT_VERSION)
    body = "第一条 付款\n甲方应支付货款。\n第二条 违约\n甲方不承担任何违约责任。"
    quote = "甲方应支付货款。"
    start = body.index(quote)
    finding = {
        "source": "语义审查", "source_id": "sem-real", "category": "payment",
        "title": "付款期限未明确", "party": "party_b", "severity": "medium",
        "trigger": "未约定付款期限", "evidence": {
            "kind": "excerpt", "anchors": [{"start": start, "end": start + len(quote), "text": quote}],
        },
        "verification": {"status": "pending_review", "note": "等待依据核验。", "citations": []},
    }
    semantic = {"status": "completed", "findings": [finding]}
    stop = lambda: None
    retrieval = run_retrieval_stage(
        review_id="real", contract_type="sale", semantic=semantic,
        searcher_loader=lambda: searcher, stop_check=stop,
    )
    assert retrieval["status"] == "completed" and retrieval["version"] == DEFAULT_VERSION
    assert retrieval["items"] and retrieval["by_finding"]["sem-real"]
    verification = run_verification_stage(
        review_id="real", body=body, contract_type="sale", semantic=semantic,
        retrieval=retrieval, searcher_loader=lambda: searcher, stop_check=stop,
    )
    result = verification["results"][0]
    assert result["status"] == "verified" and result["citations"]
    for citation in result["citations"]:
        real_item = searcher.get_item(citation["item_id"])
        assert citation["quote"] in real_item["body"]
        assert citation["source"]["snapshot_sha256"] == real_item["source"]["snapshot_sha256"]
