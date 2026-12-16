"""知识库 HTTP 边界、CLI 评测复现与真实 BGE/FAISS 小批量测试。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from knowledge_support import HashingEmbedder, REPO, VERSION, built_storage, make_tiny_bert


def test_cli_verify_and_evaluate_are_reproducible_and_never_overwrite(tmp_path):
    from contract_knowledge.builder import build_version

    upload_embedder, model_info = make_tiny_bert(tmp_path)
    queries = tmp_path / "queries.json"
    queries.write_text(json.dumps({
        "schema": 1, "version": "test-eval-v1", "frozen_at": "2026-12-16",
        "queries": [
            {"id": "q1", "query": "违约金", "category": None, "contract_type": None,
             "relevant": ["law-civil-code-585"]},
            {"id": "q2", "query": "押金", "category": None, "contract_type": None,
             "relevant": ["model-lease-deposit", "rule-lse-02"]},
        ],
    }, ensure_ascii=False), "utf-8")
    summary = build_version(
        tmp_path, "test-knowledge-v1", sources_dir=REPO / "knowledge_sources", repo_root=REPO,
        embedder=upload_embedder, model_info=model_info, created_at="2026-12-16T00:00:00+00:00",
    )
    env = os.environ | {
        "PYTHONUTF8": "1", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
        "CUDA_VISIBLE_DEVICES": "-1",
    }

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "contract_knowledge", *args],
            cwd=REPO, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
        )

    verified = run("verify", "--version", "test-knowledge-v1", "--storage", str(tmp_path))
    assert verified.returncode == 0, verified.stderr
    payload = json.loads(verified.stdout)
    assert payload["ok"] is True and payload["items"] == 111
    assert payload["files"]["vectors.faiss"] == summary["files"]["vectors.faiss"]

    first = run("evaluate", "--version", "test-knowledge-v1", "--storage", str(tmp_path),
                "--queries", str(queries))
    assert first.returncode == 0, first.stderr
    report_path = tmp_path / "knowledge" / "test-knowledge-v1" / "evaluation.json"
    report = json.loads(report_path.read_text("utf-8"))
    assert set(report["results"]) == {"keyword", "vector", "hybrid"}
    for method in report["results"].values():
        assert 0.0 <= method["recall_at_5"] <= 1.0
        assert 0.0 <= method["mrr"] <= 1.0
        assert method["queries"] == 2
    assert report["results"]["keyword"]["recall_at_5"] == 1.0
    assert report["results"]["keyword"]["mrr"] == 1.0
    assert report["queries_file_sha256"] and report["knowledge_manifest_sha256"]
    before = report_path.read_bytes()
    second = run("evaluate", "--version", "test-knowledge-v1", "--storage", str(tmp_path),
                 "--queries", str(queries))
    assert second.returncode != 0 and "拒绝覆盖" in second.stderr
    assert report_path.read_bytes() == before

    # 同一来源与同一模型再次构建，评测指标与逐查询排序可复现
    build_version(
        tmp_path, "test-knowledge-v2", sources_dir=REPO / "knowledge_sources", repo_root=REPO,
        embedder=upload_embedder, model_info=model_info, created_at="2026-12-16T00:00:00+00:00",
    )
    replay = run("evaluate", "--version", "test-knowledge-v2", "--storage", str(tmp_path),
                 "--queries", str(queries))
    assert replay.returncode == 0, replay.stderr
    replay_report = json.loads((tmp_path / "knowledge" / "test-knowledge-v2" / "evaluation.json").read_text("utf-8"))
    assert replay_report["results"] == report["results"]
    assert replay_report["per_query"] == report["per_query"]

    # 复制损坏来源快照后 CLI 失败并给出可操作错误
    broken = tmp_path / "broken"
    shutil.copytree(tmp_path / "knowledge", broken / "knowledge")
    shutil.copytree(tmp_path / "indexes", broken / "indexes")
    source = broken / "knowledge" / "test-knowledge-v1" / "sources" / "rules" / "risk-rules.md"
    source.write_text(source.read_text("utf-8") + "篡改", "utf-8")
    failed = run("verify", "--version", "test-knowledge-v1", "--storage", str(broken))
    assert failed.returncode != 0 and "knowledge_source_invalid" in failed.stderr


def test_knowledge_api_search_list_detail_filters_and_validation(built_storage, tmp_path):
    from fastapi.testclient import TestClient
    from backend.app import create_app

    client = TestClient(
        create_app(tmp_path / "knowledge.sqlite3", artifact_root=built_storage,
                   knowledge_embedder=HashingEmbedder()),
        base_url="http://localhost",
    )
    listed = client.get("/api/knowledge/items", params={"category": "model_clause", "contract_type": "sale"})
    assert listed.status_code == 200
    payload = listed.json()
    assert payload["version"] == VERSION and payload["category"] == "model_clause"
    assert payload["contract_type"] == "sale" and payload["total"] == len(payload["items"]) > 0
    assert all(item["category"] == "model_clause" for item in payload["items"])
    assert all("sale" in item["contract_types"] for item in payload["items"])
    assert all(item["body"] and item["source"]["snapshot_sha256"] for item in payload["items"])

    searched = client.get("/api/knowledge/search", params={"query": "违约金", "mode": "keyword"})
    assert searched.status_code == 200
    result = searched.json()
    assert result["query"] == "违约金" and result["mode"] == "keyword"
    assert result["category"] is None and result["contract_type"] is None
    assert 0 < result["total"] == len(result["items"]) <= 10
    assert [item["rank"] for item in result["items"]] == list(range(1, len(result["items"]) + 1))
    assert all(item["matched_by"] == ["keyword"] for item in result["items"])
    assert all(item["source"]["publisher"] and item["body"] for item in result["items"])

    hybrid = client.get("/api/knowledge/search", params={
        "query": "押金", "mode": "hybrid", "contract_type": "lease", "limit": 5})
    assert hybrid.status_code == 200
    hybrid_items = hybrid.json()["items"]
    assert hybrid_items and all("lease" in item["contract_types"] or "common" in item["contract_types"]
                                for item in hybrid_items)
    assert any("vector" in item["matched_by"] for item in hybrid_items)

    vector = client.get("/api/knowledge/search", params={"query": "押金", "mode": "vector", "limit": 3})
    assert vector.status_code == 200 and vector.json()["total"] == 3
    assert all(item["matched_by"] == ["vector"] for item in vector.json()["items"])

    empty = client.get("/api/knowledge/search", params={"query": "qqqq wwww", "mode": "keyword"})
    assert empty.status_code == 200
    assert empty.json()["items"] == [] and empty.json()["total"] == 0
    assert "未找到" in empty.json()["message"] and "不虚构" in empty.json()["message"]
    filtered_empty = client.get("/api/knowledge/search", params={
        "query": "违约金", "mode": "hybrid", "category": "model_clause", "contract_type": "common"})
    assert filtered_empty.status_code == 200 and filtered_empty.json()["items"] == []

    detail = client.get("/api/knowledge/items/model-lease-deposit")
    assert detail.status_code == 200
    item = detail.json()["item"]
    assert detail.json()["version"] == VERSION and item["source_verified"] is True
    assert item["clause_anchor"] == "第六条 押金（一）"
    assert "押金" in item["body"] and item["applicable_conditions"]
    assert item["source"]["publisher"] == "国家市场监督管理总局"
    assert item["source"]["url"].startswith("https://htsfwb.samr.gov.cn/View?id=")
    assert item["source"]["snapshot"].endswith("lease.html")

    missing = client.get("/api/knowledge/items/law-missing-999")
    assert missing.status_code == 404
    problem = missing.json()["detail"]
    assert problem["code"] == "knowledge_item_missing" and problem["retryable"] is False
    assert problem["message"] and problem["trace_id"]

    for params in (
        {"query": "  "}, {"query": "x" * 201}, {"query": "违约金", "mode": "bm25"},
        {"query": "违约金", "category": "other"}, {"query": "违约金", "contract_type": "other"},
        {"query": "违约金", "limit": 0}, {"query": "违约金", "limit": 21},
    ):
        assert client.get("/api/knowledge/search", params=params).status_code == 422, params
    assert client.get("/api/knowledge/items", params={"category": "other"}).status_code == 422


def test_knowledge_api_reports_missing_corrupt_source_and_recovers_on_restart(built_storage, tmp_path):
    from fastapi.testclient import TestClient
    from backend.app import create_app

    empty_root = tmp_path / "empty"
    empty_root.mkdir()
    client = TestClient(
        create_app(tmp_path / "missing.sqlite3", artifact_root=empty_root,
                   knowledge_embedder=HashingEmbedder()),
        base_url="http://localhost",
    )
    for path in ("/api/knowledge/items", "/api/knowledge/search?query=违约金", "/api/knowledge/items/law-civil-code-577"):
        response = client.get(path)
        assert response.status_code == 503
        detail = response.json()["detail"]
        assert detail["code"] == "knowledge_index_missing" and detail["retryable"] is True
        assert "知识库" in detail["message"] and detail["trace_id"]

    copy = tmp_path / "copy"
    shutil.copytree(built_storage, copy)
    live = TestClient(
        create_app(tmp_path / "live.sqlite3", artifact_root=copy, knowledge_embedder=HashingEmbedder()),
        base_url="http://localhost",
    )
    assert live.get("/api/knowledge/search?query=违约金").status_code == 200
    # 已缓存检索器后篡改来源快照，下一次请求仍须校验摘要并拒绝虚构依据
    snapshot = copy / "knowledge" / VERSION / "sources" / "rules" / "risk-rules.md"
    original = snapshot.read_bytes()
    snapshot.write_bytes(original + "篡改".encode())
    broken = live.get("/api/knowledge/items/rule-pay-02")
    assert broken.status_code == 503
    assert broken.json()["detail"]["code"] == "knowledge_source_invalid"
    snapshot.write_bytes(original)
    assert live.get("/api/knowledge/items/rule-pay-02").status_code == 200

    bm25 = copy / "indexes" / VERSION / "bm25.json"
    bm25.write_bytes(bm25.read_bytes() + b" ")
    corrupt = live.get("/api/knowledge/search", params={"query": "违约金"})
    assert corrupt.status_code == 503
    assert corrupt.json()["detail"]["code"] == "knowledge_index_corrupt"
    shutil.rmtree(copy / "indexes" / VERSION)
    missing_index = live.get("/api/knowledge/search", params={"query": "违约金"})
    assert missing_index.status_code == 503
    assert missing_index.json()["detail"]["code"] == "knowledge_index_missing"

    # 重新启动应用后从磁盘重载同一有效版本
    restarted = TestClient(
        create_app(tmp_path / "restart.sqlite3", artifact_root=built_storage, knowledge_embedder=HashingEmbedder()),
        base_url="http://localhost",
    )
    assert restarted.get("/api/knowledge/items/law-civil-code-577").json()["item"]["id"] == "law-civil-code-577"
    assert restarted.get("/api/knowledge/search", params={"query": "违约金", "mode": "keyword"}).status_code == 200


def test_base_app_starts_knowledge_endpoints_without_optional_retrieval_dependencies(tmp_path):
    script = """
from importlib.abc import MetaPathFinder
from pathlib import Path
import sys

class NoRetrievalDependencies(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in {
            "safetensors", "torch", "transformers", "tokenizers", "numpy", "scipy",
            "faiss", "rank_bm25", "jieba",
        }:
            raise ModuleNotFoundError(fullname)

sys.meta_path.insert(0, NoRetrievalDependencies())
from fastapi.testclient import TestClient
from backend.app import create_app

storage = Path(sys.argv[1])
with TestClient(create_app(storage / "base.sqlite", migrate_schema=True, artifact_root=storage), base_url="http://localhost") as client:
    response = client.get("/api/knowledge/search", params={"query": "违约金", "mode": "keyword"})
    assert response.status_code == 503, response.text
    assert response.json()["detail"]["code"] == "knowledge_index_missing"
    assert client.get("/api/knowledge/items").status_code == 503
"""
    process = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert process.returncode == 0, process.stderr


@pytest.mark.skipif(not os.environ.get("CONTRACT_RISK_TEST_ARTIFACTS"),
                    reason="设置 CONTRACT_RISK_TEST_ARTIFACTS 后使用固定 BGE 模型实测")
def test_real_bge_and_faiss_cpu_small_batch():
    from contract_knowledge.model import BGE_CACHE_RELATIVE, BertClsEmbedder, BGE_FILE_SHA256, verify_model_files
    import numpy as np
    import faiss

    artifact_root = Path(os.environ["CONTRACT_RISK_TEST_ARTIFACTS"])
    model_dir = artifact_root / BGE_CACHE_RELATIVE
    verify_model_files(model_dir, BGE_FILE_SHA256)
    embedder = BertClsEmbedder(model_dir, BGE_FILE_SHA256, max_length=512, batch_size=2, device="cpu")
    texts = [
        "当事人一方不履行合同义务或者履行合同义务不符合约定的，应当承担违约责任。",
        "承租人应当按照约定的期限支付租金，逾期支付租金出租人可以解除合同。",
        "厨房用具清单与保洁安排。",
    ]
    vectors = embedder.encode(texts)
    assert vectors.shape == (3, 512) and vectors.dtype == np.float32
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-4)
    index = faiss.IndexFlatIP(512)
    index.add(np.ascontiguousarray(vectors))
    query = embedder.encode(["逾期不履行合同应承担什么责任？"])
    assert np.allclose(np.linalg.norm(query, axis=1), 1.0, atol=1e-4)
    scores, indices = index.search(np.ascontiguousarray(query), 3)
    assert scores.shape == (1, 3) and -1.0001 <= float(scores[0][0]) <= 1.0001
    assert int(indices[0][0]) == 0
