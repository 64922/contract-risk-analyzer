"""语义审查读取本机规则/要素结果并据此选择合同片段。"""
import json
from datetime import UTC, datetime

import httpx

from backend.cloud import SensitiveValues
from test_review_revisions import cloud_response


BODY = "\n".join([
    "甲方应支付货款。",
    "甲方应支付服务费。",
    "乙方应承担保密义务。",
    "甲方应承担违约责任。",
    "甲方应按时交付货物。",
    "乙方应于验收合格后付款。",
    "甲方应支付赔偿损失。",
    "双方应协商争议。",
    "合同签订后生效。",
    "乙方应返还场地。",
])
ANCHOR_TEXT = "乙方应返还场地。"
ANCHOR_START = BODY.index(ANCHOR_TEXT)


def configure(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-semantic-context")
    monkeypatch.setenv("DEEPSEEK_PRICING_VERIFIED_AT", datetime.now(UTC).isoformat())


def run_stage(tmp_path, monkeypatch, loader, *, key="ctx"):
    from backend.agents.semantics import run_semantic_stage
    from backend.agents.limits import AgentLimits

    configure(monkeypatch)
    sent = []

    async def handle(request):
        sent.append(request)
        return cloud_response("[]")

    stage = run_semantic_stage(
        review_id=key, body=BODY, stance="neutral",
        sensitive=SensitiveValues(empty_categories_verified=True),
        storage_root=tmp_path, cloud_transport=httpx.MockTransport(handle),
        cloud_timeout=5.0, stop_check=lambda: None,
        limits=AgentLimits(model_calls=1, tool_calls=4, timeout_seconds=5.0),
        local_context_loader=loader,
    )
    assert stage["status"] == "completed", stage
    assert len(sent) == 1
    fragments = json.loads(json.loads(sent[0].content)["messages"][1]["content"])
    return stage, fragments


def test_semantic_stage_reads_local_rules_and_extraction_to_select_fragments(
    tmp_path, monkeypatch, caplog,
):
    from backend.agents.review_context import summarize_local_review_context

    calls = []
    local_context = summarize_local_review_context(
        {
            "version": "local-rules-1", "coverage": "full",
            "findings": [{
                "rule_id": "PAY-02", "category": "payment", "title": "付款周期较长",
                "severity": "medium", "party": "party_b", "trigger": "本机规则触发说明",
                "evidence": {"kind": "excerpt", "anchors": [{
                    "start": ANCHOR_START, "end": ANCHOR_START + len(ANCHOR_TEXT),
                    "text": ANCHOR_TEXT,
                }]},
            }],
        },
        {
            "status": "available",
            "entities": [{"label": "PARTY", "start": 0, "end": 2, "text": "甲方", "source": "model"}],
            "clauses": [{"start": 0, "end": 8, "labels": ["PAYMENT"], "sources": {"PAYMENT": ["rule"]}}],
        },
    )

    def loader():
        calls.append(1)
        return local_context

    stage, fragments = run_stage(tmp_path, monkeypatch, loader, key="with-rules")
    assert calls == [1]
    assert ANCHOR_TEXT in fragments, "规则证据所在片段应优先进入外发候选"
    assert len(fragments) == 3
    assert any(line in fragments for line in ("乙方应于验收合格后付款。", "甲方应支付赔偿损失。"))
    tools = [entry for entry in stage["audit"] if entry["kind"] == "tool"]
    assert [entry["tool"] for entry in tools] == [
        "read_contract_fragments", "read_local_review_context",
    ]
    assert all(entry["status"] == "ok" for entry in tools)
    assert stage["tool_calls"] == 2
    serialized = json.dumps(stage["audit"], ensure_ascii=False)
    for line in BODY.splitlines():
        assert line not in serialized
    assert ANCHOR_TEXT not in caplog.text and "本机规则触发说明" not in caplog.text

    # 相同合同片段在无本地规则上下文时不会优先选中该低线索片段，证明本地结果实际影响选择。
    _, plain = run_stage(
        tmp_path, monkeypatch, lambda: summarize_local_review_context(None, None), key="plain",
    )
    assert ANCHOR_TEXT not in plain

    # 要素/条款标签同样参与片段优先级：无规则证据时带多个条款标签的低线索片段进入候选。
    extraction_only = summarize_local_review_context(
        None,
        {
            "status": "available",
            "entities": [],
            "clauses": [{
                "start": ANCHOR_START, "end": ANCHOR_START + len(ANCHOR_TEXT),
                "labels": ["PAYMENT", "BREACH", "ACCEPTANCE", "CONFIDENTIALITY"],
                "sources": {"PAYMENT": ["rule"]},
            }],
        },
    )
    _, labeled = run_stage(tmp_path, monkeypatch, lambda: extraction_only, key="labels")
    assert ANCHOR_TEXT in labeled


def test_local_review_context_summary_omits_body_and_caps_metadata():
    from backend.agents.review_context import summarize_local_review_context

    summary = summarize_local_review_context(
        {
            "version": "local-rules-1", "coverage": "full",
            "findings": [{
                "rule_id": "PAY-01", "category": "payment", "title": "标题" * 100,
                "severity": "medium", "party": "party_b", "trigger": "触发" * 200,
                "evidence": {"kind": "excerpt", "anchors": [{
                    "start": 0, "end": 4, "text": "合同正文原文",
                }]},
            }] * 120,
        },
        {
            "status": "available",
            "entities": [{
                "label": "AMOUNT", "start": 0, "end": 4, "text": "128,000",
                "normalized": {"value": "128000", "currency": "CNY"}, "source": "model",
            }] * 240,
            "clauses": [{
                "start": 0, "end": 4, "text": "合同正文原文", "labels": ["PAYMENT"],
                "sources": {"PAYMENT": ["rule"]},
            }] * 220,
        },
    )
    serialized = json.dumps(summary, ensure_ascii=False)
    assert len(summary["rules"]) == 100
    assert len(summary["extraction"]["entities"]) == 200
    assert len(summary["extraction"]["clauses"]) == 200
    assert "合同正文原文" not in serialized and "128,000" not in serialized
    assert "text" not in summary["rules"][0]["anchors"][0]
    assert summary["rules"][0]["rule_id"] == "PAY-01"
    assert summary["extraction"]["clauses"][0]["labels"] == ["PAYMENT"]
