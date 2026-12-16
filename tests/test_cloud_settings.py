"""云端连接测试接口的安全边界与降级。"""
import asyncio
from datetime import UTC, datetime, timedelta
import json
import sqlite3

import httpx

from test_settings import client_for


def configure_cloud_env(monkeypatch, *, key="sk-test-secret-value", verified_at=None):
    if key is None:
        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    else:
        monkeypatch.setenv("DEEPSEEK_API_KEY", key)
    if verified_at is None:
        monkeypatch.delenv("DEEPSEEK_PRICING_VERIFIED_AT", raising=False)
    else:
        monkeypatch.setenv("DEEPSEEK_PRICING_VERIFIED_AT", verified_at)


def cloud_response():
    return httpx.Response(200, json={
        "model": "deepseek-flash",
        "usage": {"prompt_tokens": 50, "completion_tokens": 12, "total_tokens": 62},
        "choices": [{"message": {"content": "云端返回内容不应出现"}, "finish_reason": "stop"}],
    })


def assert_fixed_cloud_response(response, status):
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"status", "message"}
    assert payload["status"] == status and payload["message"]
    text = response.text.lower()
    for forbidden in ("sk-test-secret-value", "private-", "traceback", "预算", "费用", "budget", "cost"):
        assert forbidden not in text


def test_cloud_connection_disabled_never_sends(tmp_path, monkeypatch):
    configure_cloud_env(monkeypatch, verified_at=datetime.now(UTC).isoformat())

    async def forbidden(request):
        raise AssertionError("云端默认关闭时发出了请求")

    database = tmp_path / "runtime" / "contracts.sqlite3"
    with client_for(database, cloud_transport=httpx.MockTransport(forbidden)) as client:
        response = client.post("/api/cloud/test")
        assert_fixed_cloud_response(response, "disabled")
        assert "未开启" in response.json()["message"]
        assert "未发送" in response.json()["message"]
        assert not (tmp_path / "runtime" / "deepseek-budget.sqlite3").exists()


def test_cloud_connection_without_key_stops_before_transport(tmp_path, monkeypatch):
    configure_cloud_env(monkeypatch, key=None, verified_at=datetime.now(UTC).isoformat())

    async def forbidden(request):
        raise AssertionError("无密钥时发出了请求")

    database = tmp_path / "runtime" / "contracts.sqlite3"
    with client_for(database, cloud_transport=httpx.MockTransport(forbidden)) as client:
        assert client.put("/api/settings", json={"cloud_enhancement_default": True}).status_code == 200
        response = client.post("/api/cloud/test")
        assert_fixed_cloud_response(response, "missing_key")
        assert "DEEPSEEK_API_KEY" in response.json()["message"]
        assert "未发送" in response.json()["message"]
        assert not (tmp_path / "runtime" / "deepseek-budget.sqlite3").exists()


def test_cloud_connection_requires_current_verified_pricing(tmp_path, monkeypatch):
    async def forbidden(request):
        raise AssertionError("计价未核验时发出了请求")

    database = tmp_path / "runtime" / "contracts.sqlite3"
    timestamps = [
        None,
        "",
        "not-a-time",
        (datetime.now(UTC).replace(tzinfo=None)).isoformat(),
        (datetime.now(UTC) - timedelta(hours=25)).isoformat(),
        (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    ]
    with client_for(database, cloud_transport=httpx.MockTransport(forbidden)) as client:
        assert client.put("/api/settings", json={"cloud_enhancement_default": True}).status_code == 200
        for verified_at in timestamps:
            configure_cloud_env(monkeypatch, verified_at=verified_at)
            response = client.post("/api/cloud/test")
            assert_fixed_cloud_response(response, "unknown_pricing")
            assert "计价" in response.json()["message"]
        assert not (tmp_path / "runtime" / "deepseek-budget.sqlite3").exists()


def test_cloud_connection_unsafe_redaction_never_sends(tmp_path, monkeypatch):
    configure_cloud_env(monkeypatch, verified_at=datetime.now(UTC).isoformat())

    async def forbidden(request):
        raise AssertionError("脱敏失败时发出了请求")

    database = tmp_path / "runtime" / "contracts.sqlite3"
    with client_for(database, cloud_transport=httpx.MockTransport(forbidden)) as client:
        assert client.put("/api/settings", json={"cloud_enhancement_default": True}).status_code == 200
        monkeypatch.setattr("backend.cloud.redact", lambda fragments, sensitive: None)
        response = client.post("/api/cloud/test")
        assert_fixed_cloud_response(response, "unsafe_fragments")
        assert not (tmp_path / "runtime" / "deepseek-budget.sqlite3").exists()


def test_cloud_connection_success_sends_only_fixed_redacted_probe_and_hides_output(
    tmp_path, monkeypatch,
):
    configure_cloud_env(monkeypatch, verified_at=datetime.now(UTC).isoformat())
    sent = []

    async def send(request):
        sent.append(request)
        return cloud_response()

    database = tmp_path / "runtime" / "contracts.sqlite3"
    with client_for(database, cloud_transport=httpx.MockTransport(send)) as client:
        assert client.put("/api/settings", json={"cloud_enhancement_default": True}).status_code == 200
        response = client.post("/api/cloud/test")
        assert_fixed_cloud_response(response, "ok")
        assert "云端返回内容不应出现" not in response.text
        assert "deepseek-flash" not in response.text
    [request] = sent
    assert str(request.url) == "https://api.deepseek.com/chat/completions"
    assert request.headers["authorization"] == "Bearer sk-test-secret-value"
    body = json.loads(request.content)
    assert body["model"] == "deepseek-flash"
    assert body["max_tokens"] == 256
    assert body["thinking"] == {"type": "disabled"}
    assert body["stream"] is False
    assert json.loads(body["messages"][1]["content"]) == ["甲方应支付货款。"]
    assert b"sk-test-secret-value" not in request.content
    assert (tmp_path / "runtime" / "deepseek-budget.sqlite3").exists()


def test_cloud_connection_timeout_and_failure_are_sanitized(tmp_path, monkeypatch):
    configure_cloud_env(monkeypatch, verified_at=datetime.now(UTC).isoformat())
    database = tmp_path / "runtime" / "contracts.sqlite3"

    async def hang(request):
        await asyncio.Future()

    with client_for(database, cloud_transport=httpx.MockTransport(hang), cloud_timeout=0.05) as client:
        assert client.put("/api/settings", json={"cloud_enhancement_default": True}).status_code == 200
        response = client.post("/api/cloud/test")
        assert_fixed_cloud_response(response, "timeout")
        assert "超时" in response.json()["message"]

    attempts = []

    async def fail(request):
        attempts.append(request)
        raise httpx.ReadError("sk-test-secret-value private-contract", request=request)

    with client_for(database, cloud_transport=httpx.MockTransport(fail)) as client:
        response = client.post("/api/cloud/test")
        assert_fixed_cloud_response(response, "request_failed")
        assert "失败" in response.json()["message"]
    assert len(attempts) == 1

    async def malformed(request):
        return httpx.Response(200, json={"model": "deepseek-flash"})

    with client_for(database, cloud_transport=httpx.MockTransport(malformed)) as client:
        response = client.post("/api/cloud/test")
        assert_fixed_cloud_response(response, "invalid_response")
        assert "不符合约定" in response.json()["message"]


def test_cloud_connection_budget_exhausted_is_unavailable_without_sending(tmp_path, monkeypatch):
    configure_cloud_env(monkeypatch, verified_at=datetime.now(UTC).isoformat())

    async def forbidden(request):
        raise AssertionError("预算不足时发出了请求")

    runtime = tmp_path / "runtime"
    runtime.mkdir(parents=True)
    with sqlite3.connect(runtime / "deepseek-budget.sqlite3") as db:
        db.execute(
            "CREATE TABLE deepseek_budget (id INTEGER PRIMARY KEY, "
            "cost INTEGER NOT NULL CHECK (cost BETWEEN 0 AND 20000000), "
            "settled INTEGER NOT NULL DEFAULT 0 CHECK (settled IN (0, 1)))"
        )
        db.execute("INSERT INTO deepseek_budget (cost, settled) VALUES (20000000, 1)")
        db.commit()

    database = runtime / "contracts.sqlite3"
    with client_for(database, cloud_transport=httpx.MockTransport(forbidden)) as client:
        assert client.put("/api/settings", json={"cloud_enhancement_default": True}).status_code == 200
        response = client.post("/api/cloud/test")
        assert_fixed_cloud_response(response, "unavailable")
        assert "20000000" not in response.text and "20" not in response.text
        assert "不可用" in response.json()["message"]
