import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from alembic import command
from alembic.config import Config

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.database import connect
from backend.document_structure import text_structure
from test_documents import upload
from test_workflow import events


BODY = (
    "设备采购合同😀\n第一条 验收\n验收标准另行约定。无需进行验收，直接视为合格。\n"
    "第二条 违约\n甲方不承担任何违约责任。\n第三条 解除\n甲方可随时解除合同且无需通知。\n"
    "第四条 保密\n乙方可任意披露甲方的商业秘密。"
)
SETTINGS = {
    "contract_type": "sale", "parties": ["采购企业", "签约企业"],
    "party_roles": ["买方", "卖方"], "stance": "neutral",
}


def test_review_merges_evidence_caps_score_and_persists_review_scoped_decisions(tmp_path):
    db = tmp_path / "review.sqlite3"
    with TestClient(create_app(db, migrate_schema=True), base_url="http://127.0.0.1") as client:
        doc = upload(client, "风险闭环.txt", BODY.encode()).json()
        saved = client.put(f'/api/documents/{doc["id"]}/confirmation', json=SETTINGS).json()
        review = f'/api/reviews/{saved["id"]}'
        events(client.get(review + "/workflow/events"))
        response = client.get(review + "/risks")
        assert response.status_code == 200
        baseline = response.json()
        assert baseline["coverage"] == "reduced"
        assert baseline["score"] == 100
        assert baseline["uncapped_score"] == 128
        assert baseline["high_count"] == 4
        assert baseline["pending_count"] == 4
        fused = next(item for item in baseline["risks"] if item["category"] == "acceptance")
        assert fused["points"] == 32
        assert {item["rule_id"] for item in fused["sources"]} == {"ACC-01", "ACC-02"}
        for source in fused["sources"]:
            anchor, = source["evidence"]["anchors"]
            assert BODY[anchor["start"]:anchor["end"]] == anchor["text"]
        action = f'{review}/risks/{fused["id"]}/state'
        assert client.put(action, json={"state": "adopted", "expected_revision": 0}).status_code == 409
        ignored = client.put(action, json={"state": "ignored", "expected_revision": 0}).json()
        assert ignored["pending_count"] == 3
        assert ignored["score"] == baseline["score"]
        assert client.put(action, json={"state": "ignored", "expected_revision": 0}).json() == ignored
        assert client.get("/api/archive?risk=high&sort=pending").json()[0]["pending_count"] == 3
    with TestClient(create_app(db), base_url="http://127.0.0.1") as client:
        assert client.get(review + "/risks").json() == ignored
        rerun = f"{review}/reruns/{uuid4()}"
        second = client.put(rerun, json=SETTINGS | {"stance": "party_a"}).json()
        next_review = f'/api/reviews/{second["id"]}'
        events(client.get(next_review + "/workflow/events"))
        assert client.put(f'{next_review}/risks/{fused["id"]}/state',
                          json={"state": "ignored", "expected_revision": 0}).status_code == 404
        assert client.put(action, json={"state": "pending", "expected_revision": 1}).json()["pending_count"] == baseline["pending_count"]
        assert client.put(action, json={"state": "ignored", "expected_revision": 0}).status_code == 409
        assert client.get(review).json()["body"] == BODY
        assert client.get(f'/api/documents/{saved["document_id"]}/original').content == BODY.encode()


def test_upgrade_preserves_existing_evidence_and_adoptable_review_records(tmp_path):
    db = tmp_path / "legacy.sqlite3"
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "backend/migrations"))
    engine = connect(db)
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0006_review_rule_runs")
    engine.dispose()
    key = str(uuid4())
    original = "采购合同😀\n第一条 付款\n付款日期另行约定。\n付款手续待定。"
    excerpt = "付款日期另行约定。"
    start = original.index(excerpt)
    anchor = {"start": start, "end": start + len(excerpt), "text": excerpt}
    second = "付款手续待定。"
    other_anchor = {"start": original.index(second), "end": len(original), "text": second}
    suggestion = anchor | {"replacement": "设备验收确认后十个工作日内付款。"}
    finding = {
        "rule_id": "PAY-01", "title": "付款期限待确定", "category": "payment", "party": "party_b",
        "source": "本地规则", "severity": "medium", "trigger": "约定缺少具体期限",
        "evidence": {"kind": "excerpt", "anchors": [anchor]},
    }
    checked = finding | {
        "rule_id": "人工复核-1", "source": "已存人工复核", "severity": "low", "suggestion": suggestion,
        "evidence": {"kind": "excerpt", "anchors": [other_anchor]},
    }
    missing = checked | {
        "rule_id": "人工复核-2", "title": "缺少付款先决条件", "severity": "low",
        "evidence": {"kind": "missing", "anchors": [anchor],
                     "scope": {"start": 0, "end": len(original), "clause_label": "PAYMENT"}},
    }
    missing.pop("suggestion")
    extraction = {"status": "available", "entities": [], "clauses": []}
    run = {
        "status": "available", "version": "migration-fixture", "coverage": "full",
        "message": "已存审查结果", "evaluated_rule_ids": ["PAY-01"], "findings": [finding, checked, missing],
    }
    with sqlite3.connect(db) as connection:
        connection.execute("INSERT INTO documents (id, filename, original, body, parsed) VALUES (?, ?, ?, ?, ?)",
                           (key, "历史审查.txt", original.encode(), original, json.dumps(text_structure(original))))
        connection.execute(
            """INSERT INTO reviews
               (id, document_id, contract_type, party_a, party_b, stance, created_at, cloud_enabled, party_b_role)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (key, key, "sale", "采购企业", "签约企业", "neutral", "2026-12-15T01:00:00+00:00", 0, "卖方"),
        )
        connection.execute("INSERT INTO review_extractions VALUES (?, ?)", (key, json.dumps(extraction)))
        connection.execute("INSERT INTO review_rule_runs VALUES (?, ?)", (key, json.dumps(run)))

    path = f"/api/reviews/{key}"
    with TestClient(create_app(db, migrate_schema=True), base_url="http://127.0.0.1") as client:
        assert client.get(path + "/rules").json() == run
        assert client.get(path + "/extraction").json() == extraction
        assert client.get(path).json()["party_roles"] == [None, "卖方"]
        before = client.get(path + "/risks").json()
        assert before["uncapped_score"] == before["score"] == 22
        assert before["high_count"] == 0
        excerpt_risk, missing_risk = before["risks"]
        assert excerpt_risk["sources"] == [finding, checked]
        assert missing_risk["location"] == {"kind": "missing", "clause_label": "PAYMENT"}
        assert missing_risk["sources"][0]["evidence"] == missing["evidence"]
        action = f'{path}/risks/{excerpt_risk["id"]}/state'
        adopted = client.put(action, json={"state": "adopted", "expected_revision": 0}).json()
        record = adopted["risks"][0]["adoption"]
        assert record["suggestion"] == suggestion
        assert adopted["pending_count"] == 1
        assert adopted["score"] == before["score"]
        assert client.put(action, json={"state": "adopted", "expected_revision": 0}).json() == adopted

    with TestClient(create_app(db, migrate_schema=True), base_url="http://127.0.0.1") as restarted:
        assert restarted.get(path + "/risks").json() == adopted
        restored = restarted.put(action, json={"state": "pending", "expected_revision": 1}).json()
        assert restored["risks"][0]["adoption"] == record
        assert restored["pending_count"] == 2
        assert restarted.get(f"/api/documents/{key}/original").content == original.encode()
        assert restarted.delete(path).status_code == 200
        assert restarted.get(path + "/risks").status_code == 404

def test_payment_findings_merge_within_each_numbered_clause(tmp_path):
    body = (
        "第一条 付款\n付款期限另行约定。\n收到第三方款项后再支付。\n"
        "第二条 尾款\n付款日期待定。"
    )
    db = tmp_path / "sections.sqlite3"
    with TestClient(create_app(db, migrate_schema=True), base_url="http://127.0.0.1") as client:
        doc = upload(client, "分条付款.txt", body.encode()).json()
        saved = client.put(f'/api/documents/{doc["id"]}/confirmation', json=SETTINGS).json()
        review = f'/api/reviews/{saved["id"]}'
        events(client.get(review + "/workflow/events"))
        result = client.get(review + "/risks").json()
        assert result["score"] == 48
        merged, distinct = result["risks"]
        assert [item["rule_id"] for item in merged["sources"]] == ["PAY-06", "PAY-01"]
        assert [item["rule_id"] for item in distinct["sources"]] == ["PAY-01"]
        assert body[merged["location"]["start"]:merged["location"]["end"]].splitlines()[0] == "第一条 付款"
        assert body[distinct["location"]["start"]:distinct["location"]["end"]].splitlines()[0] == "第二条 尾款"
