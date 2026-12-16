"""统一知识检索器：BGE 加载标记、每请求复核与失败清缓存。"""
import shutil

import pytest

from knowledge_support import HashingEmbedder, VERSION, built_storage  # noqa: F401 供 pytest fixture 使用


def test_knowledge_repository_marks_bge_verifies_each_request_and_clears_cache(
    tmp_path, monkeypatch, built_storage,
):
    from backend import model_state
    from backend.knowledge_runtime import KnowledgeRepository
    from contract_knowledge.errors import SourceInvalidError

    monkeypatch.setattr(model_state, "_loaded", set())
    storage = tmp_path / "storage"
    shutil.copytree(built_storage, storage)
    repository = KnowledgeRepository(storage, embedder=HashingEmbedder())
    assert model_state.loaded_models() == frozenset()
    first = repository.get()
    assert model_state.loaded_models() == frozenset({"bge"})
    assert repository.get() is first

    source = storage / "knowledge" / VERSION / "sources" / "sources.json"
    original = source.read_bytes()
    source.write_bytes(original + b"\n")
    with pytest.raises(SourceInvalidError):
        repository.get()
    # 失败清空缓存，恢复文件后可重新加载；不会因失败误标加载状态。
    monkeypatch.setattr(model_state, "_loaded", set())
    with pytest.raises(SourceInvalidError):
        repository.get()
    assert model_state.loaded_models() == frozenset()
    source.write_bytes(original)
    reloaded = repository.get()
    assert reloaded is not first and model_state.loaded_models() == frozenset({"bge"})


def test_workflow_agent_runner_uses_shared_repository_and_marks_bge(tmp_path, monkeypatch, built_storage):
    from types import SimpleNamespace

    from backend import model_state
    from backend.agents.graph import WorkflowAgentRunner
    from backend.database import connect, migrate

    db = tmp_path / "graph.sqlite3"
    migrate(db)
    engine = connect(db)
    try:
        worker = SimpleNamespace(
            engine=engine, storage_root=tmp_path, knowledge_root=built_storage,
            knowledge_embedder=HashingEmbedder(), cloud_transport=None, cloud_timeout=5.0,
        )
        runner = WorkflowAgentRunner(worker, "review-1")
        monkeypatch.setattr(model_state, "_loaded", set())
        assert model_state.loaded_models() == frozenset()
        searcher = runner.get_searcher()
        assert searcher is runner.get_searcher()
        assert model_state.loaded_models() == frozenset({"bge"})
    finally:
        engine.dispose()


def test_status_marks_bge_loaded_after_knowledge_qa_and_revision_retrieval(
    tmp_path, monkeypatch, built_storage,
):
    from fastapi.testclient import TestClient
    from backend import model_state
    from backend.database import migrate
    from test_contract_qa import app_for as qa_app, ask
    from test_documents import upload
    from test_review_agents import configure_cloud, cloud_response, wait_review

    def status_bge(client):
        models = client.get("/api/system/status").json()["models"]
        return next(item for item in models if item["id"] == "bge")["loaded"]

    # 1) 知识库检索加载
    monkeypatch.setattr(model_state, "_loaded", set())
    knowledge_db = tmp_path / "knowledge.sqlite3"
    migrate(knowledge_db)
    with TestClient(
        qa_app(knowledge_db, built_storage), base_url="http://127.0.0.1",
    ) as client:
        assert status_bge(client) is False
        assert client.get("/api/knowledge/search", params={"query": "付款", "mode": "keyword"}).status_code == 200
        assert status_bge(client) is True

    # 2) 问答本机检索加载
    monkeypatch.setattr(model_state, "_loaded", set())
    qa_db = tmp_path / "qa.sqlite3"
    migrate(qa_db)
    with TestClient(qa_app(qa_db, built_storage), base_url="http://127.0.0.1") as client:
        body = "采购合同\n第一条 付款\n甲方应于验收合格后31日内付款。"
        document = upload(client, "问答合同.txt", body.encode()).json()
        review = client.put(
            f'/api/documents/{document["id"]}/confirmation',
            json={
                "contract_type": "sale", "parties": ["测试采购方", "测试供货方"],
                "party_roles": ["买方", "卖方"], "stance": "neutral", "cloud_enabled": False,
            },
        )
        review_id = review.json()["id"]
        wait_review(client, review_id)
        assert status_bge(client) is False
        terminal = ask(client, review_id, "付款期限是多久？")[-1][2]
        assert terminal["status"] == "completed"
        assert status_bge(client) is True

    # 3) 修订按需检索加载
    monkeypatch.setattr(model_state, "_loaded", set())
    configure_cloud(monkeypatch)
    revision_db = tmp_path / "revision.sqlite3"
    migrate(revision_db)

    async def handle(request):
        import json

        payload = json.loads(request.content)
        if "replacement" in payload["messages"][0]["content"]:
            return cloud_response(json.dumps({
                "replacement": "甲方应于验收合格后十个工作日内付款。",
                "reason": "明确付款期限。", "impact": "需按约定期限付款。",
            }, ensure_ascii=False))
        return cloud_response("[]")

    import httpx

    with TestClient(
        qa_app(revision_db, built_storage, cloud_transport=httpx.MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as client:
        document = upload(
            client, "修订合同.txt", "采购合同\n第一条 付款\n甲方应于交付验收合格后31日内付款。".encode(),
        ).json()
        review = client.put(
            f'/api/documents/{document["id"]}/confirmation',
            json={
                "contract_type": "sale", "parties": ["测试采购方", "测试供货方"],
                "party_roles": ["买方", "卖方"], "stance": "neutral", "cloud_enabled": True,
            },
        )
        review_id = review.json()["id"]
        wait_review(client, review_id)
        monkeypatch.setattr(model_state, "_loaded", set())
        risks = client.get(f"/api/reviews/{review_id}/risks").json()["risks"]
        payment = next(risk for risk in risks if risk["category"] == "payment")
        assert status_bge(client) is False
        generated = client.post(f'/api/reviews/{review_id}/risks/{payment["id"]}/revision')
        assert generated.status_code == 200, generated.text
        assert status_bge(client) is True
