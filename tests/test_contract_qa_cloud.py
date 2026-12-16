"""合同问答云端开关、出站脱敏、结构化引用校验与失败降级测试。"""
from __future__ import annotations

import asyncio
import json
import sqlite3

from fastapi.testclient import TestClient
import httpx
import pytest

from knowledge_support import HashingEmbedder, built_storage  # noqa: F401 供 pytest fixture 使用
from test_contract_qa import (
    app_for, ask, cloud_response, configure_cloud, start_review, wait_review,
)


CLOUD_BODY = (
    "采购合同\n"
    "第一条 金额\n测试采购方合同金额为人民币 128,000 元。\n"
    "第二条 付款\n甲方应于交付验收合格后31日内付款。\n"
    "第三条 违约\n甲方应支付违约金。"
)


def is_question_call(request) -> bool:
    payload = json.loads(request.content)
    system = payload["messages"][0]["content"]
    return "问题或问题要点" in system or "evidence" in system


def question_content(request):
    payload = json.loads(request.content)
    return json.loads(payload["messages"][1]["content"]), payload


def test_question_output_validation_rejects_forged_fields_and_drops_bad_indices():
    from backend.agents.validation import InvalidModelOutput, validate_question_output

    for content in (
        "", "不是 JSON", "[]", "{}",
        json.dumps({"answer": "回答"}, ensure_ascii=False),
        json.dumps({"answer": "回答", "evidence": "1"}, ensure_ascii=False),
        json.dumps({"answer": "", "evidence": []}, ensure_ascii=False),
        json.dumps({"answer": "回答", "evidence": [], "citations": [{"item_id": "fake"}]}, ensure_ascii=False),
        json.dumps({"answer": "<script>", "evidence": []}, ensure_ascii=False),
        json.dumps({"answer": "回" * 1201, "evidence": []}, ensure_ascii=False),
    ):
        with pytest.raises(InvalidModelOutput):
            validate_question_output(content, 2)
    parsed = validate_question_output(json.dumps({
        "answer": "根据片段回答。", "evidence": [1, 1, 3, 0, "x", True],
    }, ensure_ascii=False), 2)
    assert parsed["answer"] == "根据片段回答。"
    assert parsed["evidence"] == [1]
    assert parsed["rejected_evidence"]["count"] == 4
    assert parsed["rejected_evidence"]["reasons"] == {"out_of_range": 2, "invalid_index": 2}
    fenced = "```json\n" + json.dumps({"answer": "回答", "evidence": [2]}, ensure_ascii=False) + "\n```"
    assert validate_question_output(fenced, 2)["evidence"] == [2]


def test_cloud_claim_with_valid_citation_still_requires_review(tmp_path, monkeypatch, built_storage):
    from backend.database import migrate

    configure_cloud(monkeypatch)

    async def handle(request):
        return cloud_response(json.dumps({
            "answer": "交付验收合格后7日内付款。", "evidence": [1],
        }, ensure_ascii=False) if is_question_call(request) else "[]")

    db = tmp_path / "cloud-unverified-claim.sqlite3"
    migrate(db)
    with TestClient(
        app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, _ = start_review(client, body=CLOUD_BODY, cloud_enabled=True)
        wait_review(client, review_id)
        terminal = ask(client, review_id, "付款期限是多少？")[-1][2]
        assert terminal["status"] == "completed" and terminal["mode"] == "cloud"
        assert "7日内付款" in terminal["answer"]
        anchor = next(c for c in terminal["citations"] if c["kind"] == "contract")
        assert "31日内付款" in anchor["text"]
        assert terminal["evidence_status"] == "pending_review"
        assert terminal["review_required"] is True and "据引文复核" in terminal["notice"]


def test_cloud_answer_streams_validated_citations_redacts_outbound_and_persists(
    tmp_path, monkeypatch, built_storage, caplog,
):
    from backend.database import migrate

    configure_cloud(monkeypatch)
    sent = []

    async def handle(request):
        if not is_question_call(request):
            return cloud_response("[]")
        sent.append(request)
        return cloud_response(json.dumps({
            "answer": "根据当前合同原文片段，合同金额相关约定见所引条款；请核对原文。",
            "evidence": [1],
        }, ensure_ascii=False))

    db = tmp_path / "cloud-success.sqlite3"
    migrate(db)
    transport = httpx.MockTransport(handle)
    with TestClient(
        app_for(db, built_storage, cloud_transport=transport),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, _ = start_review(client, body=CLOUD_BODY, **{"cloud_enabled": True})
        wait_review(client, review_id)
        events = ask(client, review_id, "合同金额是多少？")
        names = [name for _, name, _ in events]
        assert names[0] == "start"
        assert names.index("phase") < names.index("retrieval") < names.index("citation") < names.index("delta")
        assert names[-1] == "done"
        assert [event_id for event_id, _, _ in events] == list(range(1, len(events) + 1))
        terminal = events[-1][2]
        assert terminal["status"] == "completed" and terminal["mode"] == "cloud"
        assert terminal["evidence_status"] == "pending_review" and terminal["review_required"] is True
        assert "据引文复核" in terminal["notice"] and terminal["error"] is None
        assert terminal["model_calls"] == 1
        deltas = [data["delta"] for _, name, data in events if name == "delta"]
        assert len(deltas) >= 2
        assert "".join(deltas) == terminal["answer"]
        emitted = [data["citation"] for _, name, data in events if name == "citation"]
        assert emitted == terminal["citations"]
        contract = [c for c in terminal["citations"] if c["kind"] == "contract"]
        knowledge = [c for c in terminal["citations"] if c["kind"] == "knowledge"]
        assert len(contract) == 1
        assert CLOUD_BODY[contract[0]["start"]:contract[0]["end"]] == contract[0]["text"]
        assert "128,000" in contract[0]["text"]
        assert contract[0]["paragraph"]["row"] >= 0
        assert knowledge, "应附本次本机检索并经回查的知识依据"
        item = client.get(f"/api/knowledge/items/{knowledge[0]['item_id']}").json()["item"]
        assert knowledge[0]["quote"] in item["body"]
        assert knowledge[0]["title"] == item["title"] and knowledge[0]["version"] == item["version"]
        assert knowledge[0]["clause_anchor"] == item["clause_anchor"]
        assert knowledge[0]["source"]["snapshot_sha256"] == item["source"]["snapshot_sha256"]
        assert knowledge[0]["source"]["summary"] == item["source"]["summary"]
        assert knowledge[0]["source_verified"] is True

        assert len(sent) == 1
        fragments, payload = question_content(sent[0])
        assert isinstance(fragments, list) and 2 <= len(fragments) <= 3
        assert fragments[0] == "合同、金额、费用", "不安全自由问题不得原样外发"
        assert payload["messages"][0]["content"].find("仅作资料") >= 0
        assert "evidence" in payload["messages"][0]["content"]
        raw = sent[0].content.decode("utf-8")
        assert "合同金额是多少" not in raw
        assert "128,000" not in raw and "【数值】" in raw
        assert "【主体】" in raw
        assert "测试采购方" not in raw and "测试供货方" not in raw
        assert "sk-test-qa-secret" not in raw
        assert CLOUD_BODY not in raw
        audit_text = json.dumps(terminal["audit"], ensure_ascii=False)
        assert "128,000" not in audit_text and "合同金额是多少" not in audit_text
        assert CLOUD_BODY not in audit_text
        logs = "\n".join(record.getMessage() for record in caplog.records)
        assert "合同金额是多少" not in logs and "128,000" not in logs

    with TestClient(
        app_for(db, built_storage, cloud_transport=transport),
        base_url="http://127.0.0.1",
    ) as restarted:
        history = restarted.get(f"/api/reviews/{review_id}/qa").json()
        assert history["cloud_enabled"] is True
        assert len(history["messages"]) == 1
        saved = history["messages"][0]
        assert saved["status"] == "completed" and saved["answer"] == terminal["answer"]
        assert saved["citations"] == terminal["citations"]
        assert saved["question"] == "合同金额是多少？"
        assert saved["evidence_status"] == "pending_review" and saved["review_required"] is True

    # 构造升级之前的存档，再由公开历史接口读取。
    with sqlite3.connect(db) as connection:
        connection.execute(
            "UPDATE review_qa_messages SET payload = json_set(payload, '$.evidence_status', 'sufficient', "
            "'$.review_required', json('false'), '$.notice', '') WHERE id = ?",
            (saved["id"],),
        )
    with TestClient(
        app_for(db, built_storage, cloud_transport=transport),
        base_url="http://127.0.0.1",
    ) as restarted:
        old = restarted.get(f"/api/reviews/{review_id}/qa").json()["messages"][0]
        assert old["evidence_status"] == "pending_review" and old["review_required"] is True
        assert "据引文复核" in old["notice"]
        assert old["answer"] == saved["answer"] and old["citations"] == saved["citations"]


def test_model_invalid_or_forged_citations_are_dropped_or_rejected(
    tmp_path, monkeypatch, built_storage,
):
    from backend.database import migrate

    configure_cloud(monkeypatch)
    responses = [
        json.dumps({
            "answer": "模型回答引用了一个有效片段与越界编号。",
            "evidence": [1, 99, 0, "伪造"],
        }, ensure_ascii=False),
        json.dumps({
            "answer": "模型回答伪造了引用依据。",
            "evidence": [1],
            "citations": [{"kind": "knowledge", "item_id": "law-forged"}],
        }, ensure_ascii=False),
        json.dumps({
            "answer": "模型回答只给越界编号。",
            "evidence": [99],
        }, ensure_ascii=False),
    ]
    calls = []

    async def handle(request):
        if not is_question_call(request):
            return cloud_response("[]")
        calls.append(request)
        return cloud_response(responses.pop(0))

    db = tmp_path / "invalid-citations.sqlite3"
    migrate(db)
    with TestClient(
        app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, _ = start_review(client, body=CLOUD_BODY, **{"cloud_enabled": True})
        wait_review(client, review_id)

        first = ask(client, review_id, "合同金额是多少？")[-1][2]
        assert first["status"] == "completed" and first["mode"] == "cloud"
        assert first["evidence_status"] == "pending_review" and first["review_required"] is True
        assert first["rejected_citations"]["count"] == 3
        assert first["rejected_citations"]["reasons"] == {"out_of_range": 2, "invalid_index": 1}
        assert all(c["kind"] != "contract" or CLOUD_BODY[c["start"]:c["end"]] == c["text"]
                   for c in first["citations"])
        contract = [c for c in first["citations"] if c["kind"] == "contract"]
        assert len(contract) == 1 and "128,000" in contract[0]["text"]

        second = ask(client, review_id, "违约条款怎么约定？")[-1][2]
        assert second["status"] == "failed" and second["mode"] == "local"
        assert second["error"]["code"] == "invalid_output"
        assert second["error"]["detail"] == "unexpected_field"
        assert "校验" in second["notice"] and "已丢弃" in second["notice"]
        assert all(c["kind"] != "knowledge" or c["item_id"] != "law-forged"
                   for c in second["citations"])
        assert any(c["kind"] == "contract" for c in second["citations"]), "失败时保留本机可回查线索"
        assert "law-forged" not in json.dumps(second, ensure_ascii=False)

        third = ask(client, review_id, "合同金额是多少？")[-1][2]
        assert third["status"] == "completed" and third["mode"] == "cloud"
        assert third["evidence_status"] == "pending_review" and third["review_required"] is True
        assert "证据不足" in third["notice"] and "待复核" in third["notice"]
        assert third["rejected_citations"]["count"] == 1
        assert third["rejected_citations"]["reasons"] == {"out_of_range": 1}
        assert all(c["kind"] != "contract" for c in third["citations"])
        history = client.get(f"/api/reviews/{review_id}/qa").json()["messages"]
        assert [m["sequence"] for m in history] == [1, 2, 3]
        assert [m["status"] for m in history] == ["completed", "failed", "completed"]
        assert len(calls) == 3


def test_outbound_payload_contains_only_current_task_redacted_fragments(
    tmp_path, monkeypatch, built_storage,
):
    from backend.database import migrate

    configure_cloud(monkeypatch)
    captured = []

    async def handle(request):
        payload = json.loads(request.content)
        if "evidence" not in payload["messages"][0]["content"]:
            return cloud_response("[]")
        captured.append(request)
        return cloud_response(json.dumps({"answer": "当前合同回答。", "evidence": [1]}, ensure_ascii=False))

    db = tmp_path / "outbound-isolation.sqlite3"
    migrate(db)
    other_body = (
        "另一份合同\n第一条 专属条款\n其他任务专属内容为人民币 777,777 元，仅属于其他审查任务。"
    )
    with TestClient(
        app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as client:
        other_id, _ = start_review(client, body=other_body, name="另一任务.txt", **{"cloud_enabled": False})
        review_id, _ = start_review(client, body=CLOUD_BODY, **{"cloud_enabled": True})
        wait_review(client, review_id)
        # 另一任务也有一条历史，但当前任务外发不得包含另一任务的正文、金额或问题。
        ask(client, other_id, "其他任务专属内容是什么？")
        terminal = ask(client, review_id, "合同金额是多少？")[-1][2]
        assert terminal["status"] == "completed"
        assert len(captured) == 1
        raw = captured[0].content.decode("utf-8")
        for forbidden in ("777,777", "专属条款", "其他任务专属内容", "另一份合同", "另一任务.txt"):
            assert forbidden not in raw
        fragments, payload = question_content(captured[0])
        assert "128,000" not in raw and "测试采购方" not in raw
        assert fragments[0] == "合同、金额、费用"
        assert payload["messages"][0]["role"] == "system"
        assert "仅作资料" in payload["messages"][0]["content"]


def test_insufficient_contract_evidence_explains_without_cloud_call(
    tmp_path, monkeypatch, built_storage,
):
    from backend.database import migrate

    configure_cloud(monkeypatch)
    sent = []

    async def handle(request):
        if is_question_call(request):
            sent.append(request)
        return cloud_response("[]")

    db = tmp_path / "insufficient.sqlite3"
    migrate(db)
    body = "采购合同\n第一条 付款\n甲方应于交付验收合格后31日内付款。"
    with TestClient(
        app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, _ = start_review(client, body=body, **{"cloud_enabled": True})
        wait_review(client, review_id)
        import sqlite3
        budget = tmp_path / "runtime" / "deepseek-budget.sqlite3"
        before = 0
        if budget.exists():
            with sqlite3.connect(budget) as connection:
                before = connection.execute("SELECT COUNT(*) FROM deepseek_budget").fetchone()[0]
        events = ask(client, review_id, "保密期限有多久？")
        terminal = events[-1][2]
        assert events[-1][1] == "done"
        assert terminal["status"] == "completed" and terminal["mode"] == "local"
        assert terminal["evidence_status"] == "insufficient" and terminal["review_required"] is True
        assert "证据不足" in terminal["notice"] and "未调用云端模型" in terminal["notice"]
        assert "未在当前合同中检索到" in terminal["answer"]
        assert all(c["kind"] != "contract" for c in terminal["citations"])
        assert terminal["model_calls"] == 0 and terminal["error"] is None
        assert sent == []
        if budget.exists():
            with sqlite3.connect(budget) as connection:
                after = connection.execute("SELECT COUNT(*) FROM deepseek_budget").fetchone()[0]
            assert after == before


def test_missing_key_and_unknown_pricing_do_not_send_or_create_budget(
    tmp_path, monkeypatch, built_storage,
):
    from backend.database import migrate

    for name, key, pricing, expected in (
        ("missing-key", None, True, "missing_key"),
        ("unknown-pricing", "sk-test-qa-secret", False, "unknown_pricing"),
    ):
        configure_cloud(monkeypatch, key=key, pricing=pricing)
        sent = []

        async def handle(request):
            if is_question_call(request):
                sent.append(request)
            return cloud_response("[]")

        db = tmp_path / f"{name}.sqlite3"
        migrate(db)
        with TestClient(
            app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
            base_url="http://127.0.0.1",
        ) as client:
            review_id, _ = start_review(client, body=CLOUD_BODY, **{"cloud_enabled": True})
            wait_review(client, review_id)
            terminal = ask(client, review_id, "合同金额是多少？")[-1][2]
            assert terminal["status"] == "failed" and terminal["mode"] == "local"
            assert terminal["error"]["code"] == expected and terminal["error"]["retryable"] is True
            assert "未发送任何内容" in terminal["notice"]
            assert "已保留本机检索线索" in terminal["notice"]
            if expected == "missing_key":
                assert "DEEPSEEK_API_KEY" in terminal["notice"]
            else:
                assert "计价" in terminal["notice"]
            assert terminal["citations"] and any(c["kind"] == "contract" for c in terminal["citations"])
            assert "128,000" in terminal["answer"]
            assert sent == []
            assert not (db.parent / "runtime" / "deepseek-budget.sqlite3").exists()


def test_unsafe_fragments_stops_outbound_and_keeps_local_clues(
    tmp_path, monkeypatch, built_storage,
):
    from backend.database import migrate

    configure_cloud(monkeypatch)
    sent = []

    async def handle(request):
        if is_question_call(request):
            sent.append(request)
        return cloud_response("[]")

    db = tmp_path / "unsafe.sqlite3"
    migrate(db)
    body = "采购合同\n第一条 合同价款\n合同总金额为人民币 ABC 元。\n第二条 付款\n甲方应付款。"
    with TestClient(
        app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, _ = start_review(client, body=body, **{"cloud_enabled": True})
        wait_review(client, review_id)
        import sqlite3
        budget = db.parent / "runtime" / "deepseek-budget.sqlite3"
        before = 0
        if budget.exists():
            with sqlite3.connect(budget) as connection:
                before = connection.execute("SELECT COUNT(*) FROM deepseek_budget").fetchone()[0]
        terminal = ask(client, review_id, "合同金额是多少？")[-1][2]
        assert terminal["status"] == "failed" and terminal["mode"] == "local"
        assert terminal["error"]["code"] == "unsafe_fragments"
        assert terminal["error"]["retryable"] is False
        assert "脱敏" in terminal["notice"] and "未发送任何内容" in terminal["notice"]
        assert any(c["kind"] == "contract" and "ABC" in c["text"] for c in terminal["citations"])
        assert sent == []
        assert terminal["model_calls"] == 0
        if budget.exists():
            with sqlite3.connect(budget) as connection:
                after = connection.execute("SELECT COUNT(*) FROM deepseek_budget").fetchone()[0]
            assert after == before


def test_cloud_timeout_request_failure_invalid_response_and_output_degrade(
    tmp_path, monkeypatch, built_storage,
):
    from backend.database import migrate

    configure_cloud(monkeypatch)

    async def timeout_handle(request):
        if not is_question_call(request):
            return cloud_response("[]")
        await asyncio.Future()

    def failure_handle(response):
        async def handle(request):
            if not is_question_call(request):
                return cloud_response("[]")
            return response
        return handle

    scenarios = (
        ("timeout", timeout_handle, "timeout", "超时"),
        ("request-failed", failure_handle(httpx.Response(500, text="err")), "request_failed", "调用失败"),
        ("invalid-response", failure_handle(httpx.Response(200, json={"model": "deepseek-flash"})),
         "invalid_response", "格式不符合约定"),
        ("invalid-output", failure_handle(cloud_response("不是 JSON")), "invalid_output", "校验"),
    )
    for name, handler, expected, keyword in scenarios:
        db = tmp_path / f"{name}.sqlite3"
        migrate(db)
        with TestClient(
            app_for(
                db, built_storage, cloud_transport=httpx.MockTransport(handler),
                cloud_timeout=0.2,
            ),
            base_url="http://127.0.0.1",
        ) as client:
            review_id, _ = start_review(client, body=CLOUD_BODY, **{"cloud_enabled": True})
            wait_review(client, review_id)
            events = ask(client, review_id, "合同金额是多少？")
            assert events[-1][1] == "failed", (name, events[-1])
            terminal = events[-1][2]
            assert terminal["status"] == "failed" and terminal["mode"] == "local"
            assert terminal["error"]["code"] == expected, (name, terminal["error"])
            assert terminal["error"]["retryable"] is True
            assert keyword in terminal["notice"]
            assert "已保留本机检索线索" in terminal["notice"]
            assert terminal["citations"] and any(c["kind"] == "contract" for c in terminal["citations"])
            assert "128,000" in terminal["answer"]
            assert terminal["model_calls"] == 1
            model_entries = [entry for entry in terminal["audit"] if entry.get("kind") == "model"]
            assert len(model_entries) == 1 and model_entries[0]["operation"] == "question"
            if expected == "invalid_output":
                assert model_entries[0]["status"] == "ok"
                assert terminal["error"]["detail"] == "bad_json"
                assert "已丢弃" in terminal["notice"]
            else:
                assert model_entries[0]["status"] != "ok"
