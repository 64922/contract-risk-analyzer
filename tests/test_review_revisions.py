"""条款修订按需 API 生命周期、失败降级、重试、并发与持久化测试。"""
import json
import sqlite3
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest

from backend.cloud import SensitiveValues
from knowledge_support import HashingEmbedder, built_storage  # noqa: F401 供 pytest fixture 使用
from revision_support import (
    ANCHOR, ANCHOR_START, ANCHOR_TEXT, API_SETTINGS, BODY, VALID_REVISION, app_for,
    cloud_response, configure_cloud, sample_risk, start_review, wait_review,
)


def test_on_demand_revision_persists_adopts_restores_and_stays_review_scoped(
    tmp_path, monkeypatch, built_storage, caplog,
):
    import sqlite3
    from uuid import uuid4

    from backend.database import migrate

    configure_cloud(monkeypatch)
    sent = []
    db = tmp_path / "revisions.sqlite3"
    migrate(db)
    work_sent = []

    async def handle(request):
        body = json.loads(request.content)
        if "replacement" in body["messages"][0]["content"]:
            sent.append(request)
            return cloud_response(VALID_REVISION)
        work_sent.append(request)
        return cloud_response("[]")

    with TestClient(
        app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, document_id = start_review(client)
        final = wait_review(client, review_id)
        assert final["status"] == "partial"
        assert final["nodes"]["semantics"]["status"] == "completed"
        assert final["nodes"]["verification"]["status"] == "completed"
        assert len(work_sent) == 1 and sent == []
        url = f"/api/reviews/{review_id}"
        risks = client.get(url + "/risks").json()
        revision_view = client.get(url + "/revisions").json()
        agents = client.get(url + "/agents").json()
        assert len(sent) == 0, "读取风险、智能体与修订视图不得触发条款修订调用"
        assert revision_view["status"] == "available" and revision_view["revisions"]
        assert all(item["draft"] is None and item["error"] is None
                   and item["status"] == "none" for item in revision_view["revisions"])
        payment = next(risk for risk in risks["risks"] if risk["category"] == "payment")
        assert payment["sources"][0]["verification"]["status"] == "verified"
        assert agents["status"] == "available"

        generated = client.post(f'{url}/risks/{payment["id"]}/revision')
        assert generated.status_code == 200, generated.text
        entry = generated.json()
        assert entry["status"] == "completed"
        draft = entry["draft"]
        assert draft["source"] == "条款修订智能体"
        assert draft["suggestion"]["text"] == ANCHOR_TEXT
        assert BODY[draft["suggestion"]["start"]:draft["suggestion"]["end"]] == ANCHOR_TEXT
        assert draft["suggestion"]["replacement"] == json.loads(VALID_REVISION)["replacement"]
        assert draft["basis"]["status"] == "sufficient"
        assert draft["basis"]["citations"]
        assert draft["basis"]["contract_evidence"][0]["text"] == ANCHOR_TEXT
        assert "测试采购方" not in sent[0].content.decode("utf-8")
        assert "sk-test-revision-secret" not in sent[0].content.decode("utf-8")
        assert ANCHOR_TEXT not in caplog.text and "测试采购方" not in caplog.text
        assert "sk-test-revision-secret" not in caplog.text
        assert len(sent) == 1

        # 重复请求幂等：返回同一草案且不重复发起云调用或新增记录。
        repeated = client.post(f'{url}/risks/{payment["id"]}/revision')
        assert repeated.status_code == 200 and repeated.json() == entry
        assert len(sent) == 1

        path = f'{url}/risks/{payment["id"]}/state'
        adopted = client.put(path, json={"state": "adopted", "expected_revision": 0})
        assert adopted.status_code == 200, adopted.text
        risks_after = adopted.json()
        adopted_risk = next(risk for risk in risks_after["risks"] if risk["id"] == payment["id"])
        adoption = adopted_risk["adoption"]
        assert adoption["suggestion"] == draft["suggestion"]
        assert adoption["diff"] == {
            "original": ANCHOR_TEXT, "replacement": draft["suggestion"]["replacement"],
        }
        assert adoption["source"] == "条款修订智能体"
        assert adoption["reason"] == draft["reason"] and adoption["impact"] == draft["impact"]
        assert adoption["basis"] == draft["basis"]
        assert adoption["adopted_at"]
        # 重复采纳幂等，返回相同记录，不新增修订记录。
        again = client.put(path, json={"state": "adopted", "expected_revision": 0})
        assert again.status_code == 200 and again.json() == risks_after
        view = client.get(url + "/revisions").json()
        payment_entry = next(item for item in view["revisions"] if item["risk_id"] == payment["id"])
        assert payment_entry["state"] == "adopted"
        assert payment_entry["adoption"] == adoption
        assert payment_entry["draft"] == draft
        assert client.get(f'/api/documents/{document_id}/original').content == BODY.encode()
        assert client.get(url).json()["body"] == BODY

        # 恢复待处理仅影响当前任务，且保留最近采纳快照供报告读取。
        restored = client.put(path, json={"state": "pending", "expected_revision": 1})
        assert restored.status_code == 200
        restored_risk = next(risk for risk in restored.json()["risks"] if risk["id"] == payment["id"])
        assert restored_risk["state"] == "pending"
        assert restored_risk["adoption"] == adoption
        assert client.put(path, json={"state": "adopted", "expected_revision": 0}).status_code == 409
        ignored = client.put(path, json={"state": "ignored", "expected_revision": 2})
        assert ignored.status_code == 200
        ignored_risk = next(risk for risk in ignored.json()["risks"] if risk["id"] == payment["id"])
        assert ignored_risk["state"] == "ignored" and ignored_risk["adoption"] == adoption
        back = client.put(path, json={"state": "pending", "expected_revision": 3})
        assert back.status_code == 200 and back.json()["pending_count"] == risks["pending_count"]

        # 重审创建独立任务，不继承旧任务草案与处置记录，也无法直接采纳无建议风险。
        rerun = client.put(f"{url}/reruns/{uuid4()}", json=API_SETTINGS | {"stance": "party_b"})
        assert rerun.status_code == 200, rerun.text
        second_id = rerun.json()["id"]
        second_url = f"/api/reviews/{second_id}"
        wait_review(client, second_id)
        second_risks = client.get(second_url + "/risks").json()
        second_view = client.get(second_url + "/revisions").json()
        assert all(item["draft"] is None and item["state"] == "pending"
                   for item in second_view["revisions"])
        second_payment = next(risk for risk in second_risks["risks"] if risk["category"] == "payment")
        assert client.put(f'{second_url}/risks/{second_payment["id"]}/state',
                          json={"state": "adopted", "expected_revision": 0}).status_code == 409
        assert client.get(url + "/risks").json()["risks"] == back.json()["risks"]
        assert len(sent) == 1, "重审工作流与查看均不得调用条款修订"
        expected_view = client.get(url + "/revisions").json()
    with TestClient(
        app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as restarted:
        assert restarted.get(url + "/revisions").json() == expected_view
        persisted = restarted.get(url + "/risks").json()
        persisted_risk = next(risk for risk in persisted["risks"] if risk["id"] == payment["id"])
        assert persisted_risk["state"] == "pending" and persisted_risk["adoption"] == adoption
        with sqlite3.connect(db) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM review_revisions WHERE review_id = ?", (review_id,),
            ).fetchone()[0] == 1
            assert connection.execute(
                "SELECT COUNT(*) FROM review_revisions WHERE review_id = ?", (second_id,),
            ).fetchone()[0] == 0
        assert restarted.delete(url).status_code == 200
        with sqlite3.connect(db) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM review_revisions WHERE review_id = ?", (review_id,),
            ).fetchone()[0] == 0
            assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("scenario,expected_status,expected_code,expected_text", [
    ("cloud_disabled", 409, "disabled", "未开启云端增强"),
    ("missing_key", 503, "missing_key", "DEEPSEEK_API_KEY"),
    ("unknown_pricing", 503, "unknown_pricing", "计价"),
    ("unsafe_fragments", 422, "unsafe_fragments", "脱敏"),
    ("timeout", 504, "timeout", "超时"),
    ("request_failed", 502, "request_failed", "调用失败"),
    ("invalid_response", 502, "invalid_response", "格式"),
    ("invalid_output", 502, "invalid_output", "校验"),
    ("forged_basis", 502, "invalid_output", "校验"),
    ("budget_exhausted", 503, "unavailable", "不可用"),
])
def test_revision_generation_failures_degrade_without_fabricating_suggestions(
    tmp_path, monkeypatch, built_storage, scenario, expected_status, expected_code, expected_text,
):
    import asyncio
    import sqlite3

    from backend.database import migrate

    db = tmp_path / f"{scenario}.sqlite3"
    migrate(db)
    state = {"review": [], "revision": []}
    unsafe_anchor = "甲方不承担任何违约责任。"

    async def handle(request):
        body = json.loads(request.content)
        system = body["messages"][0]["content"]
        if "replacement" in system:
            state["revision"].append(request)
            if scenario == "timeout":
                await asyncio.Future()
            if scenario == "request_failed":
                raise httpx.ReadError("模拟修订调用失败", request=request)
            if scenario == "invalid_response":
                return httpx.Response(200, json={"model": "deepseek-flash"})
            if scenario == "invalid_output":
                return cloud_response("不是 JSON")
            if scenario == "forged_basis":
                return cloud_response(json.dumps({
                    "replacement": "新表述", "reason": "原因", "impact": "影响",
                    "citations": [{"item_id": "fake", "title": "伪造依据"}],
                }, ensure_ascii=False))
            raise AssertionError("该场景不应外发修订请求")
        state["review"].append(request)
        if scenario in {"cloud_disabled", "missing_key", "unknown_pricing", "budget_exhausted"}:
            raise AssertionError("该场景工作流也不应外发请求")
        return cloud_response("[]")

    if scenario == "missing_key":
        configure_cloud(monkeypatch, key=None)
    elif scenario == "unknown_pricing":
        configure_cloud(monkeypatch, pricing=False)
    else:
        configure_cloud(monkeypatch)
    if scenario == "budget_exhausted":
        runtime = tmp_path / "runtime"
        runtime.mkdir(parents=True)
        with sqlite3.connect(runtime / "deepseek-budget.sqlite3") as connection:
            connection.execute(
                "CREATE TABLE deepseek_budget (id INTEGER PRIMARY KEY, cost INTEGER NOT NULL "
                "CHECK (cost BETWEEN 0 AND 20000000), settled INTEGER NOT NULL DEFAULT 0 "
                "CHECK (settled IN (0, 1)))"
            )
            connection.execute("INSERT INTO deepseek_budget (cost, settled) VALUES (20000000, 1)")

    with TestClient(
        app_for(
            db, built_storage, cloud_transport=httpx.MockTransport(handle),
            cloud_timeout=0.05 if scenario == "timeout" else 10.0,
        ),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, document_id = start_review(
            client, cloud_enabled=(scenario != "cloud_disabled"),
        )
        final = wait_review(client, review_id)
        assert final["status"] == "partial"
        url = f"/api/reviews/{review_id}"
        risks = client.get(url + "/risks").json()
        if scenario == "unsafe_fragments":
            risk = next(
                risk for risk in risks["risks"]
                if any(
                    anchor["text"] == unsafe_anchor
                    for source in risk["sources"]
                    for anchor in source["evidence"].get("anchors", [])
                )
            )
        else:
            risk = next(risk for risk in risks["risks"] if risk["category"] == "payment")

        failed = client.post(f'{url}/risks/{risk["id"]}/revision')
        assert failed.status_code == expected_status, failed.text
        detail = failed.json()["detail"]
        assert detail["code"] == expected_code
        assert expected_text in detail["message"]
        assert ANCHOR_TEXT not in failed.text and "sk-test-revision-secret" not in failed.text
        assert detail["retryable"] == (scenario not in {
            "cloud_disabled", "unsafe_fragments",
        })

        view = client.get(url + "/revisions").json()
        entry = next(item for item in view["revisions"] if item["risk_id"] == risk["id"])
        assert entry["status"] == "failed" and entry["draft"] is None
        assert entry["error"]["code"] == expected_code
        assert entry["local_suggestion"] is None

        if scenario in {"cloud_disabled", "missing_key", "unknown_pricing"}:
            assert state["review"] == [] and state["revision"] == []
            assert not (tmp_path / "runtime" / "deepseek-budget.sqlite3").exists()
        elif scenario in {"unsafe_fragments", "budget_exhausted"}:
            assert state["revision"] == []
        else:
            assert len(state["revision"]) == 1
        assert client.get(f'/api/documents/{document_id}/original').content == BODY.encode()
        assert client.get(url).json()["body"] == BODY

    if scenario in {"missing_key", "invalid_output", "forged_basis"}:
        with TestClient(
            app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
            base_url="http://127.0.0.1",
        ) as restarted:
            restored = restarted.get(f"/api/reviews/{review_id}/revisions").json()
            restored_entry = next(item for item in restored["revisions"] if item["risk_id"] == risk["id"])
            assert restored_entry["status"] == "failed" and restored_entry["draft"] is None
            assert restored_entry["error"]["code"] == expected_code
            assert restarted.get(f"/api/reviews/{review_id}/risks").json()["risks"] == risks["risks"]


def test_failed_revision_can_retry_and_rule_suggestion_remains_adoptable(
    tmp_path, monkeypatch, built_storage,
):
    import sqlite3

    from backend.database import migrate

    configure_cloud(monkeypatch)
    db = tmp_path / "retry-revision.sqlite3"
    migrate(db)
    revision_responses = ["不是 JSON", VALID_REVISION]

    async def handle(request):
        body = json.loads(request.content)
        if "replacement" in body["messages"][0]["content"]:
            content = revision_responses.pop(0)
            return cloud_response(content)
        return cloud_response("[]")

    with TestClient(
        app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, document_id = start_review(client)
        wait_review(client, review_id)
        url = f"/api/reviews/{review_id}"
        risks = client.get(url + "/risks").json()
        payment = next(risk for risk in risks["risks"] if risk["category"] == "payment")

    # 为旧风险快照补入本地规则建议，验证草案失败时不伪造建议，且规则建议仍可处理。
    seeded = {"start": ANCHOR_START, "end": ANCHOR["end"], "text": ANCHOR_TEXT,
              "replacement": "甲方应于验收合格后十日内付款。"}
    with sqlite3.connect(db) as connection:
        payload, decisions = connection.execute(
            "SELECT payload, decisions FROM review_risk_snapshots WHERE review_id = ?", (review_id,),
        ).fetchone()
        snapshot_payload = json.loads(payload)
        for risk in snapshot_payload["risks"]:
            if risk["id"] == payment["id"]:
                risk["suggestion"] = seeded
        connection.execute(
            "UPDATE review_risk_snapshots SET payload = ? WHERE review_id = ?",
            (json.dumps(snapshot_payload, ensure_ascii=False), review_id),
        )

    with TestClient(
        app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as client:
        failed = client.post(f'{url}/risks/{payment["id"]}/revision')
        assert failed.status_code == 502
        view = client.get(url + "/revisions").json()
        entry = next(item for item in view["revisions"] if item["risk_id"] == payment["id"])
        assert entry["status"] == "failed" and entry["draft"] is None and entry["attempts"] == 1
        assert entry["local_suggestion"] == seeded
        still = client.get(url + "/risks").json()
        still_risk = next(risk for risk in still["risks"] if risk["id"] == payment["id"])
        assert still_risk["suggestion"] == seeded
        assert still_risk["state"] == "pending"

        path = f'{url}/risks/{payment["id"]}/state'
        adopted = client.put(path, json={"state": "adopted", "expected_revision": 0})
        assert adopted.status_code == 200, adopted.text
        record = next(risk for risk in adopted.json()["risks"] if risk["id"] == payment["id"])["adoption"]
        assert record["source"] == "本地规则" and record["suggestion"] == seeded
        restored = client.put(path, json={"state": "pending", "expected_revision": 1})
        assert restored.status_code == 200

        retried = client.post(f'{url}/risks/{payment["id"]}/revision')
        assert retried.status_code == 200, retried.text
        retried_entry = retried.json()
        assert retried_entry["status"] == "completed" and retried_entry["error"] is None
        assert retried_entry["attempts"] == 2
        assert retried_entry["state"] == "pending" and retried_entry["revision"] == 2
        adopted_agent = client.put(path, json={"state": "adopted", "expected_revision": 2})
        assert adopted_agent.status_code == 200
        agent_record = next(
            risk for risk in adopted_agent.json()["risks"] if risk["id"] == payment["id"]
        )["adoption"]
        assert agent_record["source"] == "条款修订智能体"
        assert agent_record["reason"] == json.loads(VALID_REVISION)["reason"]
        assert agent_record["impact"] == json.loads(VALID_REVISION)["impact"]
        assert agent_record["basis"]["status"] == "sufficient"
        assert client.get(f'/api/documents/{document_id}/original').content == BODY.encode()
        with sqlite3.connect(db) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM review_revisions WHERE review_id = ?", (review_id,),
            ).fetchone()[0] == 1


def test_concurrent_revision_requests_and_duplicate_adoption_are_idempotent(
    tmp_path, monkeypatch, built_storage,
):
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    import sqlite3
    from threading import Barrier

    from backend.database import migrate

    configure_cloud(monkeypatch)
    db = tmp_path / "concurrent.sqlite3"
    migrate(db)
    revision_calls = []

    async def handle(request):
        body = json.loads(request.content)
        if "replacement" in body["messages"][0]["content"]:
            revision_calls.append(request)
            await asyncio.sleep(0.2)
            return cloud_response(VALID_REVISION)
        return cloud_response("[]")

    with TestClient(
        app_for(db, built_storage, cloud_transport=httpx.MockTransport(handle)),
        base_url="http://127.0.0.1",
    ) as client:
        review_id, _ = start_review(client)
        wait_review(client, review_id)
        url = f"/api/reviews/{review_id}"
        payment = next(
            risk for risk in client.get(url + "/risks").json()["risks"]
            if risk["category"] == "payment"
        )
        barrier = Barrier(2)

        def click():
            barrier.wait(timeout=5)
            return client.post(f'{url}/risks/{payment["id"]}/revision')

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: click(), range(2)))
        assert [result.status_code for result in results] == [200, 200]
        assert results[0].json() == results[1].json()
        assert len(revision_calls) == 1
        entry = results[0].json()
        assert entry["attempts"] == 1
        assert entry["draft"]["suggestion"]["replacement"] == json.loads(VALID_REVISION)["replacement"]
        with sqlite3.connect(db) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM review_revisions WHERE review_id = ?", (review_id,),
            ).fetchone()[0] == 1

        path = f'{url}/risks/{payment["id"]}/state'

        def adopt():
            return client.put(path, json={"state": "adopted", "expected_revision": 0})

        with ThreadPoolExecutor(max_workers=2) as pool:
            adoptions = list(pool.map(lambda _: adopt(), range(2)))
        assert [response.status_code for response in adoptions] == [200, 200]
        first = next(
            risk for risk in adoptions[0].json()["risks"] if risk["id"] == payment["id"]
        )
        assert first["state"] == "adopted" and first["revision"] == 1
        assert adoptions[0].json() == adoptions[1].json()
        assert client.put(path, json={"state": "ignored", "expected_revision": 0}).status_code == 409
