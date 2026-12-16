"""条款修订测试共用配置、样例风险与客户端辅助。"""
from datetime import UTC, datetime
import json

import httpx

from knowledge_support import HashingEmbedder


BODY = (
    "采购合同\n第一条 付款\n甲方应于交付验收合格后31日内付款。\n"
    "第二条 违约\n甲方不承担任何违约责任。"
)
ANCHOR_TEXT = "甲方应于交付验收合格后31日内付款。"
ANCHOR_START = BODY.index(ANCHOR_TEXT)
ANCHOR = {"start": ANCHOR_START, "end": ANCHOR_START + len(ANCHOR_TEXT), "text": ANCHOR_TEXT}


def configure_cloud(monkeypatch, *, key="sk-test-revision-secret", pricing=True):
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


VALID_REVISION = json.dumps({
    "replacement": "甲方应于验收合格后十个工作日内付款。",
    "reason": "明确付款起算节点与期限，避免回款周期过长。",
    "impact": "甲方需在验收后十日内付款，逾期应协商违约责任。",
}, ensure_ascii=False)


def sample_risk(*, verification="verified"):
    return {
        "id": "a" * 64, "party": "party_b", "category": "payment", "title": "付款周期较长",
        "severity": "medium", "points": 16,
        "location": {"kind": "excerpt", "start": ANCHOR_START, "end": ANCHOR_START + len(ANCHOR_TEXT)},
        "sources": [{
            "rule_id": "PAY-02", "source": "本地规则", "title": "付款周期较长",
            "trigger": "约定 31 日内付款，超过 30 日的回款复核线。",
            "evidence": {"kind": "excerpt", "anchors": [dict(ANCHOR)]},
            "verification": {"status": verification, "note": "本地规则原文证据已核对。", "citations": []},
        }],
    }


API_SETTINGS = {
    "contract_type": "sale", "parties": ["测试采购方", "测试供货方"],
    "party_roles": ["买方", "卖方"], "stance": "neutral", "cloud_enabled": True,
}


def app_for(db, artifact_root, **options):
    from backend.app import create_app

    return create_app(
        db, artifact_root=artifact_root, knowledge_embedder=HashingEmbedder(), **options,
    )


def start_review(client, body=BODY, name="条款修订合同.txt", **overrides):
    from test_documents import upload

    document = upload(client, name, body.encode()).json()
    payload = API_SETTINGS | overrides
    response = client.put(f'/api/documents/{document["id"]}/confirmation', json=payload)
    assert response.status_code == 200, response.text
    return response.json()["id"], response.json()["document_id"]


def wait_review(client, review_id):
    from test_workflow import events

    return events(client.get(f"/api/reviews/{review_id}/workflow/events"))[-1][1]
