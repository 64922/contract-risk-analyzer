"""合同问答终态原子性、取消超时回退与未预期异常落库测试。"""
from __future__ import annotations

import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from knowledge_support import HashingEmbedder, built_storage  # noqa: F401 供 pytest fixture 使用
from test_contract_qa import (
    app_for, ask, cloud_response, configure_cloud, start_review, wait_review,
)


BODY = (
    "采购合同\n"
    "第一条 金额\n测试采购方合同金额为人民币 128,000 元。\n"
    "第二条 付款\n甲方应于交付验收合格后31日内付款。\n"
    "第三条 违约\n甲方应支付违约金。"
)


def test_terminal_store_updates_are_atomic_and_cancel_preserves_latest_progress(
    tmp_path, built_storage,
):
    from backend.database import connect, migrate
    from backend.qa import QaService
    from backend.qa_store import (
        cancel_message_atomic, checkpoint_message, create_message, finalize_message, read_message,
    )

    db = tmp_path / "store.sqlite3"
    migrate(db)
    engine = connect(db)
    try:
        worker = SimpleNamespace(
            engine=engine, knowledge_root=built_storage,
            knowledge_embedder=HashingEmbedder(), storage_root=tmp_path,
            cloud_timeout=5.0, cloud_transport=None,
        )
        service = QaService(worker)
        review_id = "review-1"
        from sqlalchemy.orm import Session
        from backend.models import Document, Review

        with Session(engine) as session:
            session.add(Document(id="doc-1", filename="合同.txt", original=b"body", body="合同正文", parsed=None))
            session.add(Review(
                id=review_id, document_id="doc-1", contract_type="sale",
                party_a="甲", party_b="乙", stance="neutral",
                created_at="2026-12-16T00:00:00+00:00", cloud_enabled=False,
            ))
            session.commit()
        message = create_message(engine, review_id, "合同金额是多少？", cloud_enabled=True)
        message_id = message["id"]
        citation = {"kind": "contract", "id": "contract-0-4", "start": 0, "end": 4, "text": "采购合同"}
        checkpoint_message(
            engine, review_id, message_id, answer="已生成的", citations=[citation],
            payload_updates={"mode": "cloud", "notice": "", "error": None},
        )

        # 模拟取消等待超时：生成器未在 5 秒内收尾时，按数据库最新进度原子取消。
        from backend.qa import QaJob
        job = QaJob(
            review_id=review_id, message_id=message_id, sequence=1,
            created_at=message["created_at"], question="合同金额是多少？", cloud_enabled=True,
            contract_type="sale", body="合同正文", parsed={},
            sensitive=__import__("backend.cloud", fromlist=["SensitiveValues"]).SensitiveValues(
                empty_categories_verified=True
            ),
        )
        job.finished.wait = lambda timeout=None: False
        service._register(job)
        cancelled = service.cancel_message(review_id, message_id)
        assert cancelled["status"] == "cancelled"
        assert cancelled["answer"] == "已生成的" and cancelled["citations"] == [citation]
        assert "取消" in cancelled["notice"] and cancelled["error"] is None
        assert job.cancel.is_set()

        # 迟到的生成器检查点/完成终态不得覆盖 cancelled，终态保持幂等。
        assert checkpoint_message(
            engine, review_id, message_id, answer="迟到的部分内容",
        )["status"] == "cancelled"
        late = finalize_message(
            engine, review_id, message_id, status="completed",
            answer="迟到的完整回答", citations=[citation],
        )
        assert late["status"] == "cancelled" and late["answer"] == "已生成的"
        again = service.cancel_message(review_id, message_id)
        assert again == read_message(engine, review_id, message_id)
        assert again["status"] == "cancelled" and again["answer"] == "已生成的"

        # completed 与 failed 同样只写一次，取消不会覆盖既有终态。
        for status in ("completed", "failed"):
            row = create_message(engine, review_id, f"问题-{status}", cloud_enabled=False)
            final = finalize_message(
                engine, review_id, row["id"], status=status, answer="终态回答",
                citations=[citation], payload_updates={"error": None if status == "completed" else {"code": "x"}},
            )
            assert final["status"] == status
            assert cancel_message_atomic(engine, review_id, row["id"])["status"] == status
            assert finalize_message(
                engine, review_id, row["id"], status="cancelled", answer="覆盖尝试",
            )["status"] == status
            assert read_message(engine, review_id, row["id"])["answer"] == "终态回答"
    finally:
        engine.dispose()


def test_unexpected_stream_exception_persists_safe_failed_state(
    tmp_path, monkeypatch, built_storage, caplog,
):
    from backend.database import migrate
    import backend.qa as qa_module

    configure_cloud(monkeypatch)

    async def handle(request):
        return cloud_response(json.dumps({"answer": "合同金额见原文。", "evidence": [1]}, ensure_ascii=False))

    def boom(**kwargs):
        raise RuntimeError("private-contract-secret-value")

    monkeypatch.setattr(qa_module, "cloud_success_spec", boom)
    db = tmp_path / "unexpected.sqlite3"
    migrate(db)
    with TestClient(
        app_for(db, built_storage, cloud_transport=__import__("httpx").MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, _ = start_review(client, body=BODY, **{"cloud_enabled": True})
        wait_review(client, review_id)
        events = ask(client, review_id, "合同金额是多少？")
        assert events[-1][1] == "failed", events[-1]
        terminal = events[-1][2]
        assert terminal["status"] == "failed" and terminal["mode"] == "local"
        assert terminal["error"] == {
            "code": "internal_error", "message": "回答生成失败，请稍后重试。", "retryable": True,
        }
        assert "失败" in terminal["notice"] and "本机检索线索" in terminal["notice"]
        assert "private-contract-secret-value" not in json.dumps(events, ensure_ascii=False)
        assert "private-contract-secret-value" not in caplog.text
        history = client.get(f"/api/reviews/{review_id}/qa").json()["messages"]
        assert len(history) == 1 and history[0]["status"] == "failed"
        assert history[0]["error"]["code"] == "internal_error"
        # 失败终态再次取消保持 failed，不被覆盖。
        again = client.put(f"/api/reviews/{review_id}/qa/messages/{terminal['id']}/cancel")
        assert again.status_code == 200 and again.json()["status"] == "failed"
        assert client.get(f"/api/reviews/{review_id}/qa").json()["messages"][0]["answer"] == terminal["answer"]

        # 未预期异常后任务已清理，后续提问仍可正常完成。
        monkeypatch.undo()
        configure_cloud(monkeypatch)
        completed = ask(client, review_id, "合同金额是多少？")[-1][2]
        assert completed["status"] == "completed" and completed["mode"] == "cloud"


def test_cancel_after_completion_keeps_completed_and_partial_answer(
    tmp_path, monkeypatch, built_storage,
):
    from backend.database import migrate

    configure_cloud(monkeypatch)

    async def handle(request):
        return cloud_response(json.dumps({"answer": "合同金额见原文条款。", "evidence": [1]}, ensure_ascii=False))

    db = tmp_path / "completed-cancel.sqlite3"
    migrate(db)
    with TestClient(
        app_for(db, built_storage, cloud_transport=__import__("httpx").MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, _ = start_review(client, body=BODY, **{"cloud_enabled": True})
        wait_review(client, review_id)
        terminal = ask(client, review_id, "合同金额是多少？")[-1][2]
        assert terminal["status"] == "completed" and terminal["answer"] == "合同金额见原文条款。"
        cancelled = client.put(f"/api/reviews/{review_id}/qa/messages/{terminal['id']}/cancel")
        assert cancelled.status_code == 200
        view = cancelled.json()
        assert view["status"] == "completed" and view["answer"] == terminal["answer"]
        saved = client.get(f"/api/reviews/{review_id}/qa").json()["messages"][0]
        assert saved["status"] == "completed" and saved["answer"] == terminal["answer"]
