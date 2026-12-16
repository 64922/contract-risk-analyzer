"""法律知识库构建、检索排序、过滤与产物校验的公共行为测试。"""
from math import isclose
import shutil

import pytest

from knowledge_support import HashingEmbedder, REPO, VERSION, built_storage, fake_model_info


def test_chinese_tokenizer_normalizes_and_drops_punctuation():
    from contract_knowledge.text import tokenize

    text = "甲方应于30日内支付违约金（逾期按 LPR 计算）。"
    tokens = tokenize(text)
    assert "甲方" in tokens
    assert "30" in tokens
    assert "lpr" in tokens
    assert "违约金" in tokens
    assert all(token and token == token.lower() for token in tokens)
    assert "（" not in tokens and "。" not in tokens
    # 相同输入稳定且区分中英文大小写规范化
    assert tokenize(text) == tokens
    assert tokenize("LPR") == ["lpr"]


def test_rrf_fuse_combines_ranks_with_known_scores_and_deterministic_ties():
    from contract_knowledge.ranking import rrf_fuse

    fused = rrf_fuse([["a", "b", "c"], ["b", "a"]], k=60)
    scores = {row[0]: row[1] for row in fused}
    assert isclose(scores["a"], 1 / 61 + 1 / 62)
    assert isclose(scores["b"], 1 / 62 + 1 / 61)
    assert isclose(scores["c"], 1 / 63)
    # a 与 b 同分时按标识字典序稳定排序
    assert [row[0] for row in fused] == ["a", "b", "c"]
    assert [row[2] for row in fused if row[0] == "a"] == [(1, 2)]
    assert [row[2] for row in fused if row[0] == "c"] == [(3, None)]


def test_recall_at_5_and_mrr_metrics_use_worked_examples():
    from contract_knowledge.ranking import retrieval_metrics

    first = retrieval_metrics(["x", "a", "y", "b", "c", "d"], ["a", "b", "z"])
    assert isclose(first["recall_at_5"], 2 / 3)
    assert isclose(first["mrr"], 1 / 2)
    second = retrieval_metrics(["a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k"], ["k"])
    assert second["recall_at_5"] == 0
    assert second["mrr"] == 0  # MRR 截断到前 10 位
    third = retrieval_metrics(["x", "y", "a"], ["a"])
    assert third == {"recall_at_5": 1.0, "mrr": 1 / 3}


def test_build_collects_verifiable_law_model_clause_and_rule_items(built_storage):
    from contract_knowledge.store import verify_version

    verified = verify_version(built_storage, VERSION)
    items = {item["id"]: item for item in verified.items}
    counts = {category: sum(1 for item in items.values() if item["category"] == category)
              for category in ("law", "model_clause", "rule")}
    assert counts == {"law": 70, "model_clause": 16, "rule": 25}
    assert verified.knowledge_manifest["counts"] == counts | {"total": 111}

    law = items["law-civil-code-577"]
    assert law["category"] == "law"
    assert "第五百七十七条" in law["clause_anchor"]
    assert "违约责任" in law["title"] and "违约责任" in law["body"]
    assert law["contract_types"] == ["common"]
    assert "2021年1月1日" in law["version"]
    assert law["applicable_conditions"].strip()
    assert law["source"]["publisher"] == "全国人民代表大会"
    assert law["source"]["title"] == "中华人民共和国民法典"
    assert law["source"]["url"].startswith("https://flk.npc.gov.cn/detail?id=")
    assert law["source"]["retrieved_at"] == "2026-12-16"
    assert law["source"]["summary"].strip()
    assert law["source"]["snapshot"] == "sources/law/civil-code-2020.json"
    assert (verified.knowledge_dir / law["source"]["snapshot"]).is_file()

    clause = items["model-sales-breach"]
    assert clause["category"] == "model_clause"
    assert clause["contract_types"] == ["sale"]
    assert clause["clause_anchor"] == "十六、违约责任"
    assert "逾期交货" in clause["body"]
    assert clause["version"] == "BTHF-2023-0102"
    assert clause["source"]["publisher"].startswith("北京市市场监督管理局")
    assert clause["source"]["url"].startswith("https://htsfwb.samr.gov.cn/View?id=")
    assert clause["source"]["snapshot"].endswith("sales.html")
    assert clause["source"]["retrieved_at"] == "2026-12-14"
    lease = items["model-lease-dispute"]
    assert lease["source"]["publisher"] == "国家市场监督管理总局"
    assert lease["contract_types"] == ["lease"]
    assert lease["version"] == "市场监管总局2025版"

    rule = items["rule-pay-02"]
    assert rule["category"] == "rule"
    assert rule["version"] == "local-rules-1"
    assert rule["contract_types"] == ["sale", "service", "lease"]
    assert "30" in rule["body"] and "回款" in rule["body"]
    assert rule["source"]["url"] is None
    assert rule["source"]["snapshot"] == "sources/rules/risk-rules.md"
    assert "rule-pay-03" in items and "50%" in items["rule-pay-03"]["body"]
    assert "rule-lse-02" in items and "押金" in items["rule-lse-02"]["title"]
    assert len([key for key in items if key.startswith("rule-")]) == 25

    from hashlib import sha256
    for item in items.values():
        for field in ("publisher", "title", "snapshot", "snapshot_sha256", "retrieved_at", "summary"):
            assert isinstance(item["source"][field], str) and item["source"][field].strip()
        snapshot_path = verified.knowledge_dir / item["source"]["snapshot"]
        assert snapshot_path.is_file()
        assert sha256(snapshot_path.read_bytes()).hexdigest() == item["source"]["snapshot_sha256"]


def test_search_filters_common_items_and_contract_types(built_storage):
    from contract_knowledge.searcher import load_searcher

    searcher = load_searcher(built_storage, VERSION, embedder=HashingEmbedder())
    rules = searcher.list_items(category="rule")
    assert len(rules) == 25 and all(item["category"] == "rule" for item in rules)
    lease_ids = {item["id"] for item in searcher.list_items(contract_type="lease")}
    assert {"law-civil-code-712", "model-lease-rent", "rule-lse-01"} <= lease_ids
    assert "model-sales-breach" not in lease_ids
    common_ids = {item["id"] for item in searcher.list_items(contract_type="common")}
    assert "law-civil-code-577" in common_ids
    assert "model-lease-rent" not in common_ids
    assert "rule-pay-01" not in common_ids
    sale_law = {item["id"] for item in searcher.list_items(category="law", contract_type="sale")}
    assert {"law-civil-code-595", "law-civil-code-577"} <= sale_law
    assert "law-civil-code-703" not in sale_law
    assert searcher.list_items(category="model_clause", contract_type="common") == []


def test_search_modes_return_ranked_hits_markers_and_rrf_scores(built_storage):
    from contract_knowledge.searcher import load_searcher

    searcher = load_searcher(built_storage, VERSION, embedder=HashingEmbedder())
    keyword = searcher.search("违约金", mode="keyword", limit=5)
    assert keyword and len(keyword) <= 5
    assert all(row["matched_by"] == ["keyword"] and row["vector_rank"] is None for row in keyword)
    assert [row["rank"] for row in keyword] == list(range(1, len(keyword) + 1))
    assert any(row["id"] in {"law-civil-code-585", "rule-bre-02"} for row in keyword)
    assert all(keyword[i]["score"] >= keyword[i + 1]["score"] for i in range(len(keyword) - 1))

    vector = searcher.search("违约金", mode="vector", limit=5)
    assert len(vector) == 5
    assert all(row["matched_by"] == ["vector"] and row["keyword_rank"] is None for row in vector)
    assert all(-1.0001 <= row["score"] <= 1.0001 for row in vector)

    hybrid = searcher.search("违约金", mode="hybrid", limit=5)
    assert hybrid
    for row in hybrid:
        expected = 0.0
        if row["keyword_rank"] is not None:
            expected += 1 / (60 + row["keyword_rank"])
        if row["vector_rank"] is not None:
            expected += 1 / (60 + row["vector_rank"])
        assert isclose(row["score"], expected, abs_tol=1e-7)
        assert set(row["matched_by"]) == {name for name, rank in (
            ("keyword", row["keyword_rank"]), ("vector", row["vector_rank"])) if rank is not None}
        assert row["source"]["publisher"] and row["body"].strip()
    assert any(set(row["matched_by"]) == {"keyword", "vector"} for row in hybrid)
    assert len(searcher.search("违约金", mode="hybrid", limit=1)) == 1
    assert searcher.search("qqqq wwww", mode="keyword") == []
    assert searcher.search("违约金", mode="hybrid", category="model_clause", contract_type="common") == []
    detail = searcher.get_item("law-civil-code-577")
    assert detail["source_verified"] is True and "违约责任" in detail["body"]
    from contract_knowledge.errors import ItemNotFoundError
    with pytest.raises(ItemNotFoundError):
        searcher.get_item("law-does-not-exist")


def test_missing_corrupt_and_invalid_source_fail_with_clear_codes(built_storage, tmp_path):
    from contract_knowledge.errors import IndexCorruptError, IndexMissingError, SourceInvalidError
    from contract_knowledge.store import verify_version

    missing = tmp_path / "missing"
    shutil.copytree(built_storage, missing)
    shutil.rmtree(missing / "indexes" / VERSION)
    with pytest.raises(IndexMissingError) as error:
        verify_version(missing, VERSION)
    assert error.value.code == "knowledge_index_missing"
    assert "索引" in error.value.message

    corrupt = tmp_path / "corrupt"
    shutil.copytree(built_storage, corrupt)
    bm25 = corrupt / "indexes" / VERSION / "bm25.json"
    bm25.write_bytes(bm25.read_bytes() + b" ")
    with pytest.raises(IndexCorruptError) as error:
        verify_version(corrupt, VERSION)
    assert error.value.code == "knowledge_index_corrupt"
    assert "摘要" in error.value.message

    invalid = tmp_path / "invalid-source"
    shutil.copytree(built_storage, invalid)
    snapshot = invalid / "knowledge" / VERSION / "sources" / "law" / "civil-code-2020.json"
    snapshot.write_bytes(snapshot.read_bytes().replace("依法成立的合同".encode(), "被篡改的合同".encode(), 1))
    with pytest.raises(SourceInvalidError) as error:
        verify_version(invalid, VERSION)
    assert error.value.code == "knowledge_source_invalid"
    assert "来源" in error.value.message

    item_corrupt = tmp_path / "item-corrupt"
    shutil.copytree(built_storage, item_corrupt)
    items = item_corrupt / "knowledge" / VERSION / "items.json"
    items.write_bytes(items.read_bytes().replace('"law-civil-code-465"'.encode(), '"law-civil-code-999"'.encode(), 1))
    with pytest.raises(IndexCorruptError) as error:
        verify_version(item_corrupt, VERSION)
    assert error.value.code == "knowledge_index_corrupt"


def test_build_refuses_to_overwrite_and_restart_reloads_same_version(built_storage):
    from contract_knowledge.builder import build_version
    from contract_knowledge.searcher import load_searcher

    with pytest.raises(FileExistsError):
        build_version(
            built_storage, VERSION, sources_dir=REPO / "knowledge_sources", repo_root=REPO,
            embedder=HashingEmbedder(), model_info=fake_model_info(),
        )
    first = load_searcher(built_storage, VERSION, embedder=HashingEmbedder())
    second = load_searcher(built_storage, VERSION, embedder=HashingEmbedder())
    assert [row["id"] for row in first.search("付款期限", mode="hybrid")] == [
        row["id"] for row in second.search("付款期限", mode="hybrid")]
    assert first.verified.knowledge_manifest_sha256 == second.verified.knowledge_manifest_sha256
