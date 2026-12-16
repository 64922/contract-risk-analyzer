"""合同问答取消、断连、并发、相似合同隔离、重启恢复与删除级联测试。"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx

from knowledge_support import HashingEmbedder, built_storage  # noqa: F401 供 pytest fixture 使用
from test_contract_qa import (
    BODY, app_for, ask, cloud_response, configure_cloud, parse_sse, start_review, wait_review,
)


SAFE_BODY = (
    "采购合同\n"
    "第一条 金额\n合同金额为人民币 128,000 元。\n"
    "第二条 付款\n甲方应于交付验收合格后31日内付款。"
)
LONG_ANSWER = "根据当前合同原文片段，合同金额条款已列明相关约定，请结合原文核对具体范围与适用条件。" * 4


def question_handle(content: str):
    async def handle(request):
        payload = json.loads(request.content)
        system = payload["messages"][0]["content"]
        if "evidence" not in system:
            return cloud_response("[]")
        return cloud_response(content)
    return handle


def test_question_validation_and_empty_history_errors(tmp_path, built_storage):
    from backend.database import migrate

    db = tmp_path / "validation.sqlite3"
    migrate(db)
    missing = str(uuid4())
    with TestClient(app_for(db, built_storage), base_url="http://127.0.0.1") as client:
        not_found = client.get(f"/api/reviews/{missing}/qa")
        assert not_found.status_code == 404 and not_found.json()["detail"]["message"]
        assert client.post(f"/api/reviews/{missing}/qa/questions", json={"question": "合同金额？"}).status_code == 404
        review_id, _ = start_review(client)
        wait_review(client, review_id)
        history = client.get(f"/api/reviews/{review_id}/qa").json()
        assert history == {
            "status": "available", "review_id": review_id, "cloud_enabled": False, "messages": [],
        }
        for payload in (
            {"question": "  "}, {"question": "问" * 301}, {"question": 123},
            {"question": "合同金额？", "extra": 1}, {}, {"question": "合同\x00金额？"},
        ):
            response = client.post(f"/api/reviews/{review_id}/qa/questions", json=payload)
            assert response.status_code == 422 and response.json()["detail"]["code"] == "invalid_question"
        bad_json = client.post(
            f"/api/reviews/{review_id}/qa/questions", content=b"not-json",
            headers={"Content-Type": "application/json"},
        )
        assert bad_json.status_code == 422
        assert client.put(f"/api/reviews/{review_id}/qa/messages/{uuid4()}/cancel").status_code == 404
        assert client.get(f"/api/reviews/{review_id}/qa").json()["messages"] == []


def test_cancel_during_cloud_wait_stops_call_and_persists_cancelled(
    tmp_path, monkeypatch, built_storage,
):
    from threading import Event

    from backend.database import migrate

    configure_cloud(monkeypatch)
    entered = Event()

    async def handle(request):
        payload = json.loads(request.content)
        if "evidence" not in payload["messages"][0]["content"]:
            return cloud_response("[]")
        entered.set()
        await asyncio.Future()

    db = tmp_path / "cancel-wait.sqlite3"
    migrate(db)
    with TestClient(
        app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle), cloud_timeout=10),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, _ = start_review(client, body=SAFE_BODY, **{"cloud_enabled": True})
        wait_review(client, review_id)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                client.post, f"/api/reviews/{review_id}/qa/questions", json={"question": "合同金额是多少？"},
            )
            assert entered.wait(10)
            deadline = time.monotonic() + 5
            messages = []
            while time.monotonic() < deadline:
                messages = client.get(f"/api/reviews/{review_id}/qa").json()["messages"]
                if messages:
                    break
                time.sleep(0.05)
            assert len(messages) == 1 and messages[0]["status"] == "running"
            message_id = messages[0]["id"]
            started = time.monotonic()
            cancelled = client.put(f"/api/reviews/{review_id}/qa/messages/{message_id}/cancel")
            elapsed = time.monotonic() - started
            assert cancelled.status_code == 200
            assert elapsed < 3, "取消接口不应等待完整云端超时"
            assert cancelled.json()["status"] == "cancelled"
            response = future.result(timeout=10)
        assert response.status_code == 200
        events = parse_sse(response.text)
        assert events[-1][1] == "cancelled"
        terminal = events[-1][2]
        assert terminal["status"] == "cancelled" and terminal["mode"] == "local"
        assert "取消" in terminal["notice"] and terminal["error"] is None
        assert any(c["kind"] == "contract" and "128,000" in c["text"] for c in terminal["citations"])
        assert not any(name == "delta" for _, name, _ in events)
        assert client.put(f"/api/reviews/{review_id}/qa/messages/{message_id}/cancel").json()["status"] == "cancelled"

    with TestClient(
        app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as restarted:
        saved = restarted.get(f"/api/reviews/{review_id}/qa").json()["messages"][0]
        assert saved["status"] == "cancelled" and "取消" in saved["notice"]


def test_cancel_during_delta_stream_keeps_partial_answer_and_restart_reads(
    tmp_path, monkeypatch, built_storage,
):
    from backend.database import migrate

    configure_cloud(monkeypatch)
    content = json.dumps({"answer": LONG_ANSWER, "evidence": [1]}, ensure_ascii=False)
    db = tmp_path / "cancel-delta.sqlite3"
    migrate(db)
    transport = httpx.MockTransport(question_handle(content))
    with TestClient(
        app_for(
            db, built_storage, cloud_transport=transport,
            qa_chunk_delay=0.05, qa_chunk_size=4,
        ),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, _ = start_review(client, body=SAFE_BODY, **{"cloud_enabled": True})
        wait_review(client, review_id)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                client.post, f"/api/reviews/{review_id}/qa/questions", json={"question": "合同金额是多少？"},
            )
            deadline = time.monotonic() + 5
            message_id = None
            while time.monotonic() < deadline:
                messages = client.get(f"/api/reviews/{review_id}/qa").json()["messages"]
                if messages:
                    message_id = messages[0]["id"]
                    break
                time.sleep(0.02)
            assert message_id
            time.sleep(0.25)
            cancelled = client.put(f"/api/reviews/{review_id}/qa/messages/{message_id}/cancel")
            assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
            response = future.result(timeout=10)
        events = parse_sse(response.text)
        deltas = [data["delta"] for _, name, data in events if name == "delta"]
        assert deltas, "取消前应已产生部分增量"
        terminal = events[-1][2]
        assert events[-1][1] == "cancelled" and terminal["status"] == "cancelled"
        assert terminal["mode"] == "cloud"
        assert terminal["answer"] == "".join(deltas)
        assert 0 < len(terminal["answer"]) < len(LONG_ANSWER)
        assert "部分内容" in terminal["notice"]
        assert terminal["citations"] == cancelled.json()["citations"]
        assert terminal["error"] is None
        history = client.get(f"/api/reviews/{review_id}/qa").json()["messages"]
        assert history[0]["answer"] == terminal["answer"] and history[0]["status"] == "cancelled"

    with TestClient(
        app_for(db, built_storage, cloud_transport=transport),
        base_url="http://127.0.0.1",
    ) as restarted:
        saved = restarted.get(f"/api/reviews/{review_id}/qa").json()["messages"][0]
        assert saved["status"] == "cancelled" and saved["answer"] == terminal["answer"]
        assert saved["citations"] == terminal["citations"]


def test_client_disconnect_persists_cancelled_without_dangling_job(
    tmp_path, monkeypatch, built_storage,
):
    from backend.database import migrate

    configure_cloud(monkeypatch)
    content = json.dumps({"answer": LONG_ANSWER, "evidence": [1]}, ensure_ascii=False)
    db = tmp_path / "disconnect.sqlite3"
    migrate(db)
    transport = httpx.MockTransport(question_handle(content))
    with TestClient(
        app_for(
            db, built_storage, cloud_transport=transport,
            qa_chunk_delay=0.05, qa_chunk_size=4,
        ),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, _ = start_review(client, body=SAFE_BODY, **{"cloud_enabled": True})
        wait_review(client, review_id)
        with client.stream(
            "POST", f"/api/reviews/{review_id}/qa/questions", json={"question": "合同金额是多少？"},
        ) as response:
            buffer = ""
            for line in response.iter_lines():
                buffer += line + "\n"
                if "event: delta" in buffer:
                    break
        deadline = time.monotonic() + 5
        saved = None
        while time.monotonic() < deadline:
            messages = client.get(f"/api/reviews/{review_id}/qa").json()["messages"]
            if messages and messages[0]["status"] != "running":
                saved = messages[0]
                break
            time.sleep(0.05)
        assert saved is not None, "断连后应落库取消终态"
        assert saved["status"] in {"cancelled", "failed"}
        if saved["status"] == "cancelled":
            assert "取消" in saved["notice"]
        assert saved["answer"] != LONG_ANSWER
        # 取消接口仍可幂等读取终态，不会悬挂等待。
        started = time.monotonic()
        view = client.put(f"/api/reviews/{review_id}/qa/messages/{saved['id']}/cancel")
        assert view.status_code == 200 and time.monotonic() - started < 2
        assert view.json()["status"] == saved["status"]


def test_similar_contracts_are_isolated_concurrent_questions_ordered_and_delete_cascades(
    tmp_path, built_storage,
):
    from backend.database import migrate

    db = tmp_path / "isolation.sqlite3"
    migrate(db)
    body_a = (
        "采购合同\n第一条 金额\n合同金额为人民币 128,000 元。\n"
        "第二条 保密\n双方应对商业秘密保密，期限为合同终止后2年。"
    )
    body_b = (
        "采购合同\n第一条 金额\n合同金额为人民币 999,999 元。\n"
        "第二条 保密\n双方应对商业秘密保密，期限为合同终止后5年。"
    )
    with TestClient(app_for(db, built_storage), base_url="http://127.0.0.1") as client:
        review_a, _ = start_review(client, body=body_a, name="合同A.txt")
        review_b, _ = start_review(client, body=body_b, name="合同B.txt")
        wait_review(client, review_a)
        wait_review(client, review_b)
        rerun_id = str(uuid4())
        settings = {
            "contract_type": "sale", "parties": ["测试采购方", "测试供货方"],
            "party_roles": ["买方", "卖方"], "stance": "neutral", "cloud_enabled": False,
        }
        rerun = client.put(f"/api/reviews/{review_a}/reruns/{rerun_id}", json=settings)
        assert rerun.status_code == 200
        review_c = rerun.json()["id"]
        wait_review(client, review_c)

        a_terminal = ask(client, review_a, "合同金额是多少？")[-1][2]
        b_terminal = ask(client, review_b, "保密期限有多久？")[-1][2]
        c_terminal = ask(client, review_c, "合同金额是多少？")[-1][2]
        assert "128,000" in a_terminal["answer"] and "999,999" not in a_terminal["answer"]
        assert "5年" in b_terminal["answer"] and "2年" not in b_terminal["answer"]
        assert "128,000" in c_terminal["answer"] and "999,999" not in c_terminal["answer"]
        a_id = client.get(f"/api/reviews/{review_a}/qa").json()["messages"][0]["id"]
        assert client.put(f"/api/reviews/{review_b}/qa/messages/{a_id}/cancel").status_code == 404
        assert client.get(f"/api/reviews/{review_a}/qa").json()["messages"][0]["id"] == a_id

        with ThreadPoolExecutor(max_workers=2) as pool:
            amount_future = pool.submit(ask, client, review_b, "合同金额是多少？")
            secret_future = pool.submit(ask, client, review_b, "保密期限有多久？")
            amount = amount_future.result(timeout=20)[-1][2]
            secret = secret_future.result(timeout=20)[-1][2]
        assert "999,999" in amount["answer"] and "5年" not in amount["answer"]
        assert "5年" in secret["answer"] and "999,999" not in secret["answer"]
        history_b = client.get(f"/api/reviews/{review_b}/qa").json()["messages"]
        assert [m["sequence"] for m in history_b] == [1, 2, 3]
        assert sorted(m["question"] for m in history_b[1:]) == ["保密期限有多久？", "合同金额是多少？"]
        by_question = {m["question"]: m for m in history_b[1:]}
        assert "999,999" in by_question["合同金额是多少？"]["answer"]
        assert "5年" in by_question["保密期限有多久？"]["answer"]
        assert len(client.get(f"/api/reviews/{review_c}/qa").json()["messages"]) == 1

        assert client.delete(f"/api/reviews/{review_a}").status_code == 200
        with sqlite3.connect(db) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM review_qa_messages WHERE review_id = ?", (review_a,),
            ).fetchone()[0] == 0
            assert connection.execute(
                "SELECT COUNT(*) FROM review_qa_messages WHERE review_id = ?", (review_b,),
            ).fetchone()[0] == 3
            assert connection.execute(
                "SELECT COUNT(*) FROM review_qa_messages WHERE review_id = ?", (review_c,),
            ).fetchone()[0] == 1
            assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert client.get(f"/api/reviews/{review_a}/qa").status_code == 404
        assert len(client.get(f"/api/reviews/{review_b}/qa").json()["messages"]) == 3
        assert len(client.get(f"/api/reviews/{review_c}/qa").json()["messages"]) == 1
        assert client.delete(f"/api/reviews/{review_b}").status_code == 200
        with sqlite3.connect(db) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM review_qa_messages WHERE review_id = ?", (review_b,),
            ).fetchone()[0] == 0
            assert connection.execute(
                "SELECT COUNT(*) FROM review_qa_messages WHERE review_id = ?", (review_c,),
            ).fetchone()[0] == 1
        assert client.get(f"/api/reviews/{review_c}/qa").json()["messages"][0]["question"] == "合同金额是多少？"


def test_restart_marks_running_answer_interrupted_and_keeps_partial(tmp_path, built_storage):
    from backend.database import migrate

    db = tmp_path / "interrupted.sqlite3"
    migrate(db)
    with TestClient(app_for(db, built_storage), base_url="http://127.0.0.1") as client:
        review_id, _ = start_review(client)
        wait_review(client, review_id)
    message_id = str(uuid4())
    partial = "已生成的部分回答"
    citation = {
        "kind": "contract", "id": "contract-0-4", "start": 0, "end": 4, "text": BODY[:4],
        "paragraph": {
            "row": 0, "label": "第1段", "chapter": None, "kind": "paragraph",
            "page": None, "paragraph": 1, "start": 0, "end": len(BODY.split("\n")[0]),
        },
    }
    with sqlite3.connect(db) as connection:
        connection.execute(
            "INSERT INTO review_qa_messages (id, review_id, sequence, question, answer, status, "
            "citations, payload, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                message_id, review_id, 1, "合同金额是多少？", partial, "running",
                json.dumps([citation], ensure_ascii=False),
                json.dumps({
                    "mode": "cloud", "cloud_enabled": True, "evidence_status": "sufficient",
                    "review_required": False, "notice": "", "error": None, "retrieval": None,
                    "rejected_citations": {"count": 0, "reasons": {}}, "audit": [],
                    "model_calls": 1, "completed_at": None,
                }, ensure_ascii=False),
                "2026-12-16T00:00:00+00:00", "2026-12-16T00:00:00+00:00",
            ),
        )
    with TestClient(app_for(db, built_storage), base_url="http://127.0.0.1") as restarted:
        history = restarted.get(f"/api/reviews/{review_id}/qa").json()["messages"]
        assert len(history) == 1
        saved = history[0]
        assert saved["status"] == "failed" and saved["mode"] == "local"
        assert saved["error"]["code"] == "interrupted" and saved["error"]["retryable"] is True
        assert "重启" in saved["notice"] and saved["answer"] == partial
        assert saved["citations"] == [citation]
        assert saved["completed_at"]
        assert restarted.get(f"/api/reviews/{review_id}/qa").json()["messages"][0]["status"] == "failed"
