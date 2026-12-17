"""仿真合同的脱敏证据回查与本机事实问答。"""
import json

import httpx
from fastapi.testclient import TestClient

from backend.agents.semantics import run_semantic_stage
from backend.cloud import SensitiveValues
from backend.database import migrate
from knowledge_support import built_storage  # noqa: F401
from test_contract_qa import app_for, ask, cloud_response, configure_cloud, start_review, wait_review


def test_redacted_evidence(tmp_path, monkeypatch):
    configure_cloud(monkeypatch)
    original = "甲方应在验收合格后 180 日内支付全部合同款项。"

    async def handle(request):
        fragments = json.loads(json.loads(request.content)["messages"][1]["content"])
        assert "180" not in str(fragments)
        return cloud_response(json.dumps([{
            "category": "payment", "party": "party_b", "severity": "medium",
            "title": "付款期限", "trigger": "应核对回款条件", "quotes": [fragments[0]],
        }], ensure_ascii=False))

    def review(body):
        return run_semantic_stage(
            review_id="demo", body=body, stance="party_b",
            sensitive=SensitiveValues(empty_categories_verified=True),
            storage_root=tmp_path, cloud_transport=httpx.MockTransport(handle),
            cloud_timeout=5, stop_check=lambda: None,
        )

    result = review(original)
    assert result["status"] == "completed"
    assert result["findings"][0]["evidence"]["anchors"] == [
        {"start": 0, "end": len(original), "text": original}
    ]
    assert review(original + "\n" + original.replace("180", "90"))["status"] == "failed"


def test_demo_questions(tmp_path, monkeypatch, built_storage):
    configure_cloud(monkeypatch)
    db = tmp_path / "demo.sqlite3"
    migrate(db)
    body = ("办公设备采购合同\n第三条 合同价款\n双方确认合同总金额为人民币 128,000 元（含税）。\n"
            "第六条 保密义务\n双方应对履行中知悉的商业秘密保密，期限为合同终止后 2 年。\n"
            "第八条 违约责任\n乙方逾期履行的，按合同总额每日 0.5% 支付违约金。")

    async def handle(request):
        assert "evidence" not in json.loads(request.content)["messages"][0]["content"]
        return cloud_response("[]")

    with TestClient(app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
                    base_url="http://127.0.0.1") as client:
        review_id, _ = start_review(client, body=body, cloud_enabled=True)
        wait_review(client, review_id)
        for query, answer in [("合同金额是多少？", "128,000 元"), ("保密期限有多久？", "2 年"),
                              ("违约金怎么算？", "0.5%")]:
            result = ask(client, review_id, query)[-1][2]
            assert result["status"] == "completed" and result["mode"] == "local"
            assert answer in result["answer"] and answer in result["citations"][0]["text"]
