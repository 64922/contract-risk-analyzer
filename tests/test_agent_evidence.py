"""公共证据校验：适用条件、引用回查与三处智能体入口的一致性。"""
import pytest

from knowledge_support import HashingEmbedder, built_storage, VERSION


def test_applicability_conditions_validate_type_premises_and_forgeries():
    from backend.agents.evidence import check_applicable_conditions

    sale_item = {
        "id": "model-sales-payment",
        "contract_types": ["sale"],
        "applicable_conditions": "适用于工业品买卖合同的付款安排参考；一次性支付或分期付款选项、期限和金额由当事人协商填写。",
    }
    assert check_applicable_conditions(sale_item, "sale", evidence_text="合同约定付款期限。") == (True, None)
    ok, reason = check_applicable_conditions(sale_item, "lease", evidence_text="房屋租赁付款。")
    assert not ok and "合同类型" in reason

    common_rule = {
        "id": "rule-pay-05",
        "contract_types": ["common"],
        "applicable_conditions": "适用于通用合同；阈值和等级用于人工复核，不是法定标准。",
    }
    assert check_applicable_conditions(common_rule, "lease", evidence_text="") == (True, None)

    medical = {
        "id": "model-service-cooling-off",
        "contract_types": ["service"],
        "applicable_conditions": "适用于具有风险性的消费服务合同冷静期及解除后已接受服务费用承担的参考；具体适用需结合服务类型与法律规定。",
    }
    ok, reason = check_applicable_conditions(
        medical, "service", evidence_text="软件开发服务合同约定服务费用。",
    )
    assert not ok and "医疗美容" in reason or "适用条件" in reason
    assert check_applicable_conditions(
        medical, "service", evidence_text="医疗美容消费服务合同约定冷静期。",
    ) == (True, None)

    sme = {
        "id": "law-sme-payment-9",
        "contract_types": ["common"],
        "applicable_conditions": "适用于机关、事业单位和大型企业向中小企业采购的付款期限核对；注意30日、60日法定上限及不得以收到第三方付款为条件。",
    }
    ok, reason = check_applicable_conditions(
        sme, "sale", evidence_text="采购合同约定付款期限。",
    )
    assert not ok and "主体" in reason or "情形" in reason
    assert check_applicable_conditions(
        sme, "sale", evidence_text="大型企业向中小企业采购，约定付款期限。",
    ) == (True, None)

    forged_cases = [
        {"contract_types": ["sale"], "applicable_conditions": ""},
        {"contract_types": ["sale"], "applicable_conditions": None},
        {"contract_types": ["sale"], "applicable_conditions": "无限制适用"},
        {"contract_types": ["sale"], "applicable_conditions": "适用于租赁合同的付款约定。"},
        {"contract_types": ["sale"], "applicable_conditions": "适用于买卖合同\n任意引用。"},
        {"contract_types": ["sale"], "applicable_conditions": "适用于" + "任" * 300 + "合同。"},
    ]
    for item in forged_cases:
        ok, reason = check_applicable_conditions(item | {"id": "forged"}, "sale", evidence_text="买卖合同 付款")
        assert not ok and reason, item


def test_shared_citation_validation_rejects_forged_source_and_condition_mismatch(
    built_storage,
):
    from backend.agents.evidence import validate_citation
    from contract_knowledge.searcher import load_searcher

    searcher = load_searcher(built_storage, VERSION, embedder=HashingEmbedder())
    item = {
        "id": "model-sales-payment",
        "title": searcher.get_item("model-sales-payment")["title"],
        "body": searcher.get_item("model-sales-payment")["body"],
        "category": "model_clause",
        "version": VERSION,
        "clause_anchor": searcher.get_item("model-sales-payment")["clause_anchor"],
        "applicable_conditions": searcher.get_item("model-sales-payment")["applicable_conditions"],
        "contract_types": ["sale"],
        "source": dict(searcher.get_item("model-sales-payment")["source"]),
        "source_verified": True,
    }
    snapshot = {key: item[key] for key in (
        "id", "title", "body", "category", "version", "clause_anchor",
        "applicable_conditions", "contract_types", "source",
    )}
    ok, reason = validate_citation(
        item, snapshot, item["id"], "sale", evidence_text="买卖合同约定付款期限。",
        strict_fields=True,
    )
    assert ok and reason is None

    forged_condition = dict(item) | {
        "applicable_conditions": "适用于租赁合同的押金约定。",
    }
    ok, reason = validate_citation(
        forged_condition, snapshot, item["id"], "sale", evidence_text="买卖合同约定付款期限。",
        strict_fields=True,
    )
    assert not ok and reason
    tampered = dict(snapshot) | {"body": "被篡改的正文。"}
    ok, reason = validate_citation(
        item, tampered, item["id"], "sale", evidence_text="买卖合同约定付款期限。",
        strict_fields=True,
    )
    assert not ok and "不一致" in reason


def test_verification_marks_pending_when_applicable_conditions_do_not_match(built_storage):
    from backend.agents.verification import run_verification_stage
    from contract_knowledge.searcher import load_searcher

    searcher = load_searcher(built_storage, VERSION, embedder=HashingEmbedder())
    item = searcher.get_item("law-sme-payment-9")
    body = "采购合同\n第一条 付款\n甲方应支付货款。"
    quote = "甲方应支付货款。"
    start = body.index(quote)
    finding = {
        "source": "语义审查", "source_id": "sem-cond", "category": "payment",
        "title": "付款期限待确认", "party": "party_b", "severity": "medium",
        "trigger": "未约定付款期限", "evidence": {
            "kind": "excerpt", "anchors": [{"start": start, "end": start + len(quote), "text": quote}],
        },
        "verification": {"status": "pending_review", "note": "等待依据核验。", "citations": []},
    }
    retrieval = {
        "status": "completed", "reason": None, "message": "", "version": VERSION, "mode": "hybrid",
        "items": [item], "by_finding": {"sem-cond": [item["id"]]}, "queries": [],
        "tool_calls": 1, "audit": [],
    }
    stage = run_verification_stage(
        review_id="r", body=body, contract_type="sale", semantic={"status": "completed", "findings": [finding]},
        retrieval=retrieval, searcher_loader=lambda: searcher, stop_check=lambda: None,
    )
    result = stage["results"][0]
    assert result["status"] == "pending_review" and result["citations"] == []
    assert "适用条件" in result["note"]

    matched_body = "采购合同\n第一条 付款\n大型企业向中小企业采购，甲方应支付货款。"
    start = matched_body.index(quote)
    finding["evidence"]["anchors"] = [
        {"start": start, "end": start + len(quote), "text": quote},
    ]
    stage = run_verification_stage(
        review_id="r", body=matched_body, contract_type="sale",
        semantic={"status": "completed", "findings": [finding]},
        retrieval=retrieval, searcher_loader=lambda: searcher, stop_check=lambda: None,
    )
    assert stage["results"][0]["status"] == "verified"


def test_qa_knowledge_citations_check_applicable_conditions_with_contract_text():
    from backend.agents.evidence import check_applicable_conditions
    from backend.qa_retrieval import find_knowledge_citations

    item = {
        "id": "model-service-cooling-off", "title": "医疗美容消费服务合同 · 单方解除权与冷静期费用",
        "category": "model_clause", "version": VERSION, "clause_anchor": "第三条 单方解除权",
        "applicable_conditions": "适用于具有风险性的消费服务合同冷静期及解除后已接受服务费用承担的参考；具体适用需结合服务类型与法律规定。",
        "contract_types": ["service"], "body": "服务未达到双方约定效果的，乙方应当承担修复、重作、减少费用、赔偿损失等责任。",
        "source": {
            "publisher": "国家市场监督管理总局", "title": "医疗美容消费服务合同",
            "url": "https://example.invalid/clause", "snapshot": "sources/contracts/service.html",
            "snapshot_sha256": "a" * 64, "retrieved_at": "2026-12-14", "summary": "示范文本。",
        },
        "source_verified": True,
    }

    class FakeSearcher:
        def search(self, query, **kwargs):
            return [dict(item) | {"rank": 1, "score": 1.0}]

        def get_item(self, item_id):
            assert item_id == item["id"]
            return dict(item)

    searcher = FakeSearcher()
    assert check_applicable_conditions(
        item, "service", evidence_text="软件开发服务合同，服务费总额。",
    )[0] is False
    generic = find_knowledge_citations(
        searcher, "服务费用怎么约定？", "service",
        contract_text="软件开发服务合同，服务费用总额按进度支付。",
    )
    assert generic == []
    matched = find_knowledge_citations(
        searcher, "服务费用怎么约定？", "service",
        contract_text="医疗美容消费服务合同，适用冷静期，服务费用总额。",
    )
    assert len(matched) == 1 and matched[0]["item_id"] == item["id"]
