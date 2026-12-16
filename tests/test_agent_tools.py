"""智能体工具白名单、调用限制、结构化校验与融合单元测试。"""
import pytest

from backend.agents.tools import (
    AgentDeadlineExceeded, AgentToolbox, ToolLimitExceeded, ToolNotAllowed,
)
from backend.agents.validation import (
    InvalidModelOutput, decode_model_json, validate_semantic_output,
)
from backend.review_risks import POINTS, fuse_findings
from knowledge_support import HashingEmbedder, built_storage


def test_toolbox_enforces_whitelist_call_count_deadline_and_metadata_only_audit():
    from time import monotonic

    audit = []
    secret_text = "甲方应支付货款。"
    calls = []
    toolbox = AgentToolbox(
        "semantic",
        {
            "read_contract_fragments": lambda: calls.append(1) or [secret_text],
            "slow": lambda: __import__("time").sleep(0.05),
        },
        max_calls=1, deadline=monotonic() + 0.2, audit=audit,
    )
    with pytest.raises(ToolNotAllowed):
        toolbox.call("network_fetch", url="https://example.invalid")
    assert audit[-1]["status"] == "denied" and audit[-1]["tool"] == "network_fetch"
    assert toolbox.call("read_contract_fragments") == [secret_text]
    assert audit[-1]["status"] == "ok" and audit[-1]["result_count"] == 1
    with pytest.raises(ToolLimitExceeded):
        toolbox.call("read_contract_fragments")
    assert audit[-1]["status"] == "limit"
    serialized = repr(audit)
    assert secret_text not in serialized and "example.invalid" not in serialized
    assert all(set(entry) == {"kind", "agent", "seq", "tool", "status", "elapsed_ms", "result_count"}
               for entry in audit)

    short = AgentToolbox("semantic", {"slow": lambda: __import__("time").sleep(0.05)},
                         max_calls=2, deadline=monotonic() + 0.01, audit=[])
    with pytest.raises(AgentDeadlineExceeded):
        short.call("slow")


def test_langgraph_pipeline_uses_real_graph_nodes_in_order():
    from backend.agents.graph import build_agent_graph

    class Runner:
        def __init__(self):
            self.order = []

        def node_semantics(self, state):
            self.order.append("semantics")
            return {"semantic": {"status": "completed"}}

        def node_merge(self, state):
            self.order.append("merge")
            return state

        def node_retrieval(self, state):
            self.order.append("retrieval")
            return {"retrieval": {"status": "completed"}}

        def node_verification(self, state):
            self.order.append("verification")
            return {"verification": {"status": "completed"}}

    runner = Runner()
    graph = build_agent_graph(runner)
    assert type(graph).__module__.startswith("langgraph")
    nodes = set(graph.get_graph().nodes)
    assert {"semantics", "merge", "retrieval", "verification"}.issubset(nodes)
    final = graph.invoke({})
    assert runner.order == ["semantics", "merge", "retrieval", "verification"]
    assert final["semantic"]["status"] == "completed"


def test_semantic_output_validation_rejects_bad_json_anchors_and_fields():
    body = "设备合同😀\n第一条 付款\n甲方应支付货款。\n第二条 违约\n甲方应承担违约责任。"
    quote = "甲方应支付货款。"
    valid = {
        "category": "vague", "severity": "medium", "party": "party_b",
        "title": "付款表述模糊", "trigger": "未写付款期限", "quotes": [quote],
    }
    result = validate_semantic_output(__import__("json").dumps([valid], ensure_ascii=False), body, "neutral")
    assert len(result["findings"]) == 1
    finding = result["findings"][0]
    anchor, = finding["evidence"]["anchors"]
    assert body[anchor["start"]:anchor["end"]] == anchor["text"] == quote
    assert finding["source"] == "语义审查" and finding["source_id"].startswith("sem-")
    assert finding["verification"]["status"] == "pending_review"

    with pytest.raises(InvalidModelOutput):
        decode_model_json("不是 JSON")
    with pytest.raises(InvalidModelOutput):
        decode_model_json('{"risks": "错误"}')

    bad_cases = [
        valid | {"quotes": ["绝对不存在的原文。"]},                 # 不匹配原文
        valid | {"quotes": ["甲方应支付货款。\n第二条 违约"]},        # 跨行
        valid | {"category": "unknown"},
        valid | {"severity": "critical"},
        valid | {"party": "party_c"},
        valid | {"title": " "},
        valid | {"trigger": ""},
        valid | {"quotes": []},
    ]
    for item in bad_cases:
        checked = validate_semantic_output(__import__("json").dumps([item], ensure_ascii=False), body, "neutral")
        assert checked["findings"] == [] and checked["rejected_count"] == 1, item

    # 跨条款矛盾允许两个不同原文锚点；立场过滤对立主体。
    contradiction = valid | {
        "category": "contradiction", "severity": "high", "party": "both",
        "quotes": ["甲方应支付货款。", "甲方应承担违约责任。"],
    }
    checked = validate_semantic_output(__import__("json").dumps([contradiction], ensure_ascii=False), body, "neutral")
    assert len(checked["findings"][0]["evidence"]["anchors"]) == 2
    filtered = validate_semantic_output(
        __import__("json").dumps([valid], ensure_ascii=False), body, "party_a",
    )
    assert filtered["findings"] == [] and filtered["filtered_by_stance"] == 1


def test_fuse_findings_deduplicates_rule_and_semantic_sources_and_keeps_score_recomputable():
    body = "采购合同\n第一条 验收\n验收标准另行约定。\n第二条 违约\n甲方不承担任何违约责任。"
    quote = "验收标准另行约定。"
    start = body.index(quote)
    anchor = {"start": start, "end": start + len(quote), "text": quote}
    rule = {
        "rule_id": "ACC-01", "category": "acceptance", "title": "验收标准待确定", "party": "party_a",
        "severity": "medium", "source": "本地规则", "trigger": "约定缺少标准",
        "evidence": {"kind": "excerpt", "anchors": [anchor]},
    }
    semantic = {
        "source": "语义审查", "source_id": "sem-acceptance", "category": "acceptance",
        "title": "验收标准含糊", "party": "party_a", "severity": "high",
        "trigger": "以另行约定回避标准", "evidence": {"kind": "excerpt", "anchors": [anchor]},
        "verification": {"status": "pending_review", "note": "等待依据核验。", "citations": []},
    }
    other = semantic | {
        "source_id": "sem-other", "category": "vague", "title": "措辞模糊", "severity": "low",
    }
    risks = fuse_findings("review-1", body, [rule, semantic, other])
    assert len(risks) == 2
    fused = next(risk for risk in risks if risk["category"] == "acceptance")
    assert fused["id"] == fuse_findings("review-1", body, [rule])[0]["id"]
    assert {item["source"] for item in fused["sources"]} == {"本地规则", "语义审查"}
    assert fused["severity"] == "high" and fused["points"] == POINTS["high"]
    fused_sources = {item["source"]: item for item in fused["sources"]}
    assert fused_sources["语义审查"]["verification"]["status"] == "pending_review"
    assert fused_sources["本地规则"]["rule_id"] == "ACC-01"
    # 相同风险标识只计一次，评分可由保留的风险重新汇总。
    assert sum(risk["points"] for risk in risks) == 32 + 6
    assert sum(risk["severity"] == "high" for risk in risks) == 1


def test_verification_rejects_forged_or_tampered_citations_and_accepts_real_source(built_storage):
    from backend.agents.verification import run_verification_stage
    from contract_knowledge.searcher import load_searcher
    from knowledge_support import VERSION

    body = "第一条 付款\n大型企业向中小企业采购，甲方应支付货款。"
    quote = "甲方应支付货款。"
    start = body.index(quote)
    finding = {
        "source": "语义审查", "source_id": "sem-1", "category": "payment",
        "title": "付款期限待确认", "party": "party_b", "severity": "medium",
        "trigger": "未约定付款期限", "evidence": {
            "kind": "excerpt", "anchors": [{"start": start, "end": start + len(quote), "text": quote}],
        },
        "verification": {"status": "pending_review", "note": "等待依据核验。", "citations": []},
    }
    semantic = {"status": "completed", "findings": [finding]}
    searcher = load_searcher(built_storage, VERSION, embedder=HashingEmbedder())
    loader = lambda: searcher
    stop = lambda: None

    # 伪造条目不在本次检索结果中，或用真实条目伪造正文，都会被拒绝并标待复核。
    forged = {
        "status": "completed", "reason": None, "message": "", "version": VERSION, "mode": "hybrid",
        "items": [{"id": "law-forged-999", "title": "伪造", "body": "伪造", "contract_types": ["common"],
                   "source": {"snapshot_sha256": "0" * 64}}],
        "by_finding": {"sem-1": ["law-forged-999"]}, "queries": [], "tool_calls": 1, "audit": [],
    }
    stage = run_verification_stage(
        review_id="r", body=body, contract_type="sale", semantic=semantic, retrieval=forged,
        searcher_loader=loader, stop_check=stop,
    )
    assert stage["status"] == "completed"
    result = stage["results"][0]
    assert result["status"] == "pending_review" and result["citations"] == []
    assert result["rejected_citations"] == 1

    real_item = searcher.search("付款期限", mode="keyword", limit=1, contract_type="sale")[0]
    forged_snapshot = dict(real_item) | {"body": "被篡改的正文。", "source": dict(real_item["source"])}
    tampered = {
        "status": "completed", "reason": None, "message": "", "version": VERSION, "mode": "hybrid",
        "items": [forged_snapshot], "by_finding": {"sem-1": [real_item["id"]]}, "queries": [],
        "tool_calls": 1, "audit": [],
    }
    stage = run_verification_stage(
        review_id="r", body=body, contract_type="sale", semantic=semantic, retrieval=tampered,
        searcher_loader=loader, stop_check=stop,
    )
    assert stage["results"][0]["status"] == "pending_review"
    assert stage["results"][0]["citations"] == []

    valid = {
        "status": "completed", "reason": None, "message": "", "version": VERSION, "mode": "hybrid",
        "items": [real_item], "by_finding": {"sem-1": [real_item["id"]]}, "queries": [],
        "tool_calls": 1, "audit": [],
    }
    stage = run_verification_stage(
        review_id="r", body=body, contract_type="sale", semantic=semantic, retrieval=valid,
        searcher_loader=loader, stop_check=stop,
    )
    result = stage["results"][0]
    assert result["status"] == "verified"
    citation, = result["citations"]
    assert citation["item_id"] == real_item["id"]
    assert citation["quote"] in real_item["body"]
    assert citation["source"]["snapshot_sha256"] == real_item["source"]["snapshot_sha256"]

    empty = valid | {"items": [], "by_finding": {"sem-1": []}}
    stage = run_verification_stage(
        review_id="r", body=body, contract_type="sale", semantic=semantic, retrieval=empty,
        searcher_loader=loader, stop_check=stop,
    )
    assert stage["results"][0]["status"] == "pending_review"
    assert "未检索到" in stage["results"][0]["note"]


def test_semantic_agent_enforces_model_call_cap_and_total_deadline(tmp_path, monkeypatch):
    import asyncio
    from datetime import UTC, datetime

    import httpx

    from backend.agents.limits import AgentLimits
    from backend.agents.semantics import run_semantic_stage
    from backend.cloud import SensitiveValues

    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("DEEPSEEK_PRICING_VERIFIED_AT", datetime.now(UTC).isoformat())
    sensitive = SensitiveValues(empty_categories_verified=True)
    body = "甲方应支付货款。\n乙方应支付货款。\n甲方应支付租金。\n甲方应承担损失。"
    response_content = __import__("json").dumps([{
        "category": "vague", "severity": "low", "party": "both",
        "title": "表述模糊", "trigger": "缺少期限", "quotes": ["甲方应支付货款。"],
    }], ensure_ascii=False)
    calls = []

    async def send(request):
        calls.append(request)
        return httpx.Response(200, json={
            "model": "deepseek-flash",
            "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
            "choices": [{"message": {"content": response_content}, "finish_reason": "stop"}],
        })

    stage = run_semantic_stage(
        review_id="r", body=body, stance="neutral", sensitive=sensitive, storage_root=tmp_path,
        cloud_transport=httpx.MockTransport(send), cloud_timeout=5, stop_check=lambda: None,
        limits=AgentLimits(model_calls=1, tool_calls=2, timeout_seconds=5),
    )
    assert stage["status"] == "completed" and stage["model_calls"] == 1
    assert len(calls) == 1
    assert len(stage["findings"]) == 1

    async def hang(request):
        await asyncio.Future()

    stage = run_semantic_stage(
        review_id="r", body="甲方应支付货款。", stance="neutral", sensitive=sensitive,
        storage_root=tmp_path, cloud_transport=httpx.MockTransport(hang), cloud_timeout=5,
        stop_check=lambda: None,
        limits=AgentLimits(model_calls=1, tool_calls=1, timeout_seconds=0.02),
    )
    assert stage["status"] == "failed" and stage["reason"] == "timeout"
