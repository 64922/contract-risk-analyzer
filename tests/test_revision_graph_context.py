"""修订智能体 LangGraph 编排与核验/示范条款上下文外发测试。"""
from datetime import UTC, datetime
import json

import httpx

from backend.cloud import SensitiveValues
from revision_support import (
    ANCHOR, ANCHOR_START, ANCHOR_TEXT, BODY, VALID_REVISION, cloud_response, configure_cloud,
    sample_risk,
)


def fake_searcher(body=None, *, title="买卖合同示范条款", applicable_conditions="适用于买卖合同的付款期限约定参考。"):
    if body is None:
        body = "付款期限，甲方应于验收合格后付款；违约金不超过约定金额。"
    item = {
        "id": "model-sales-payment",
        "category": "model_clause",
        "title": title,
        "version": "test-v1",
        "body": body,
        "contract_types": ["sale"],
        "applicable_conditions": applicable_conditions,
        "clause_anchor": "第二条 付款",
        "source": {
            "publisher": "国家市场监督管理总局", "title": "示范文本",
            "url": "https://example.invalid/clause", "snapshot": "sources/contracts/sales.html",
            "snapshot_sha256": "a" * 64, "retrieved_at": "2026-12-14", "summary": "示范文本。",
        },
        "source_verified": True,
    }

    class Searcher:
        verified = type("Verified", (), {"version": "test-v1"})()

        def search(self, query, **kwargs):
            return [dict(item, rank=1, score=1.0, matched_by=["keyword"])]

        def get_item(self, item_id):
            assert item_id == item["id"]
            return dict(item)

    return Searcher()


def test_revision_graph_uses_real_langgraph_nodes_in_order():
    from backend.agents.revision import build_revision_graph

    class Runner:
        def __init__(self):
            self.order = []

        def node_context(self, state):
            self.order.append("context")
            return {"anchor": {"start": 0, "end": 1, "text": "甲"}}

        def node_retrieval(self, state):
            self.order.append("retrieval")
            return {"citations": []}

        def node_generate(self, state):
            self.order.append("generate")
            return {"validated": {"replacement": "新", "reason": "原因", "impact": "影响"}}

        def node_basis(self, state):
            self.order.append("basis")
            return {"result": {"status": "completed"}}

    runner = Runner()
    graph = build_revision_graph(runner)
    assert type(graph).__module__.startswith("langgraph")
    nodes = set(graph.get_graph().nodes)
    assert {"context", "retrieval", "generate", "basis"} <= nodes
    final = graph.invoke({})
    assert runner.order == ["context", "retrieval", "generate", "basis"]
    assert final["result"]["status"] == "completed"


def test_revision_outbound_includes_verification_and_model_clause_context(
    tmp_path, monkeypatch, caplog,
):
    from backend.agents.revision import run_revision_stage

    configure_cloud(monkeypatch)
    sent = []

    async def send(request):
        sent.append(request)
        return cloud_response(VALID_REVISION)

    searcher = fake_searcher()
    stage = run_revision_stage(
        review_id="review-1", body=BODY, contract_type="sale", stance="party_b",
        risk=sample_risk(), sensitive=SensitiveValues(parties=("测试采购方",), empty_categories_verified=True),
        storage_root=tmp_path, searcher_loader=lambda: searcher,
        cloud_transport=httpx.MockTransport(send), cloud_timeout=5.0,
    )
    assert stage["status"] == "completed", stage
    assert stage["draft"]["basis"]["status"] == "sufficient"
    assert len(sent) == 1
    payload = json.loads(sent[0].content)
    fragments = json.loads(payload["messages"][1]["content"])
    assert len(fragments) == 3
    assert fragments[0] == "乙方"
    assert "核验" in fragments[1] and "已核验" in fragments[1] and "示范条款" in fragments[1]
    assert "付款" in fragments[1] or "违约金" in fragments[1]
    assert fragments[1].endswith("依据,已核验")
    assert fragments[2] == "甲方应于交付验收合格后【数值】日内付款。"
    system = payload["messages"][0]["content"]
    assert "核验结果与相关示范条款摘要" in system and "仅作资料" in system
    raw = sent[0].content.decode("utf-8")
    assert "测试采购方" not in raw and "sk-test-revision-secret" not in raw
    assert "31" not in raw and "【数值】" in raw
    assert "联系人" not in raw and "张三" not in raw
    assert json.dumps(stage["audit"], ensure_ascii=False).count("付款") == 0
    assert ANCHOR_TEXT not in json.dumps(stage["audit"], ensure_ascii=False)


def test_revision_rejects_citation_when_applicable_conditions_or_snapshot_mismatch(
    tmp_path, monkeypatch,
):
    from backend.agents.revision import run_revision_stage

    configure_cloud(monkeypatch)
    sent = []

    async def send(request):
        sent.append(request)
        return cloud_response(VALID_REVISION)

    # 适用条件要求「定金担保」，当前合同与风险证据无法核实 → 拒绝引用并标无充分依据。
    condition_mismatch = fake_searcher(
        body="付款期限，甲方应支付款项。",
        applicable_conditions="适用于买卖合同的定金担保参考。",
    )
    stage = run_revision_stage(
        review_id="review-1", body=BODY, contract_type="sale", stance="neutral",
        risk=sample_risk(), sensitive=SensitiveValues(empty_categories_verified=True),
        storage_root=tmp_path, searcher_loader=lambda: condition_mismatch,
        cloud_transport=httpx.MockTransport(send), cloud_timeout=5.0,
    )
    assert stage["status"] == "completed"
    assert stage["draft"]["basis"]["status"] == "insufficient"
    assert stage["draft"]["basis"]["citations"] == []
    assert "无充分依据" in stage["draft"]["basis"]["note"]
    fragments = json.loads(json.loads(sent[0].content)["messages"][1]["content"])
    assert "待复核" in fragments[1] and "定金" not in fragments[1]

    # 检索快照被篡改（与真实条目正文不一致）时同样拒绝引用。
    base = fake_searcher(body="付款期限，甲方应于验收合格后付款。")

    class TamperedSearcher:
        verified = base.verified

        def search(self, query, **kwargs):
            item = base.search(query, **kwargs)[0]
            item["body"] = "被篡改的正文。"
            return [item]

        def get_item(self, item_id):
            return base.get_item(item_id)

    sent.clear()
    stage = run_revision_stage(
        review_id="review-1", body=BODY, contract_type="sale", stance="neutral",
        risk=sample_risk(), sensitive=SensitiveValues(empty_categories_verified=True),
        storage_root=tmp_path, searcher_loader=lambda: TamperedSearcher(),
        cloud_transport=httpx.MockTransport(send), cloud_timeout=5.0,
    )
    assert stage["status"] == "completed"
    assert stage["draft"]["basis"]["status"] == "insufficient"
    assert stage["draft"]["basis"]["citations"] == []


def test_revision_outbound_marks_pending_verification_and_unsafe_clause_fallback(
    tmp_path, monkeypatch,
):
    from backend.agents.revision import run_revision_stage

    configure_cloud(monkeypatch)
    sent = []

    async def send(request):
        sent.append(request)
        return cloud_response(VALID_REVISION)

    # 示范条款正文含未在白名单内的自由文本：不原样外发，只保留明确的待复核提示。
    searcher = fake_searcher(body="机密未知词甲", applicable_conditions="适用于买卖合同付款约定参考。")
    stage = run_revision_stage(
        review_id="review-1", body=BODY, contract_type="sale", stance="neutral",
        risk=sample_risk(verification="pending_review"),
        sensitive=SensitiveValues(empty_categories_verified=True),
        storage_root=tmp_path, searcher_loader=lambda: searcher,
        cloud_transport=httpx.MockTransport(send), cloud_timeout=5.0,
    )
    assert stage["status"] == "completed", stage
    assert stage["draft"]["basis"]["status"] == "pending_review"
    assert stage["draft"]["basis"]["citations"]
    payload = json.loads(sent[0].content)
    fragments = json.loads(payload["messages"][1]["content"])
    assert "待复核" in fragments[1] and "示范条款" in fragments[1]
    raw = sent[0].content.decode("utf-8")
    assert "机密未知词甲" not in raw
    assert "未找到" not in raw and "未经核实" not in raw

    # 知识库不可用时仍按既有降级返回草案，但明确无充分依据且不伪造引用。
    sent.clear()

    def broken_loader():
        raise RuntimeError("知识库不可用")

    stage = run_revision_stage(
        review_id="review-1", body=BODY, contract_type="sale", stance="neutral",
        risk=sample_risk(), sensitive=SensitiveValues(empty_categories_verified=True),
        storage_root=tmp_path, searcher_loader=broken_loader,
        cloud_transport=httpx.MockTransport(send), cloud_timeout=5.0,
    )
    assert stage["status"] == "completed"
    basis = stage["draft"]["basis"]
    assert basis["status"] == "insufficient" and basis["citations"] == []
    assert "无充分依据" in basis["note"]
    fragments = json.loads(json.loads(sent[0].content)["messages"][1]["content"])
    assert "示范条款" in fragments[1] and "待复核" in fragments[1]
    assert "依据,待复核" in fragments[1]
    assert all(citation["item_id"] == "model-sales-payment" for citation in basis["citations"])
