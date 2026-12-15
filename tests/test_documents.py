from urllib.parse import quote

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.database import migrate


BODY = "设备买卖合同\r\n甲方：测试采购方\r\n乙方：测试供货方\r\n第一条 设备交付后十日内验收。"


def upload(client, name, data):
    return client.post(
        "/api/documents",
        headers={"X-Contract-Filename": quote(name), "Content-Type": "application/octet-stream"},
        content=data,
    )


def test_upload_rejects_overload_before_receiving_body(tmp_path):
    import asyncio

    import httpx

    database = tmp_path / "uploads.sqlite3"
    migrate(database)
    app = create_app(database)

    async def exercise():
        headers = {"X-Contract-Filename": "contract.txt", "Content-Type": "application/octet-stream"}
        buffering = [asyncio.Event(), asyncio.Event()]
        release = asyncio.Event()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            async def held_body(entered):
                entered.set()
                await release.wait()
                yield BODY.encode()

            rejected_body_read = False

            async def rejected_body():
                nonlocal rejected_body_read
                rejected_body_read = True
                yield BODY.encode()

            active = [asyncio.create_task(client.post("/api/documents", headers=headers, content=held_body(entered)))
                      for entered in buffering]
            try:
                await asyncio.gather(*(asyncio.wait_for(entered.wait(), 5) for entered in buffering))
                rejected = await client.post("/api/documents", headers=headers, content=rejected_body())
                assert rejected.status_code == 503
                assert rejected.json()["detail"]["retryable"]
                assert not rejected_body_read
            finally:
                release.set()
                accepted = await asyncio.gather(*active)
            assert [response.status_code for response in accepted] == [201, 201]

    asyncio.run(exercise())


def test_txt_is_previewed_confirmed_and_read_after_restart(tmp_path):
    db = tmp_path / "contract.sqlite3"
    migrate(db)
    with TestClient(create_app(db), base_url="http://127.0.0.1") as client:
        response = upload(client, "测试合同.TXT", BODY.encode("utf-8-sig"))
        assert response.status_code == 201
        document = response.json()
        assert document["body"] == BODY
        assert document["filename"] == "测试合同.TXT"
        assert document["suggested_parties"] == ["测试采购方", "测试供货方"]
        assert client.get("/api/reviews").json() == {"total": 0, "recent": [], "pending_count": None, "high_count": None}
        settings = {"contract_type": "service", "parties": ["测试委托方", "测试服务方"], "stance": "party_a"}
        url = f'/api/documents/{document["id"]}/confirmation'
        response = client.put(url, json=settings)
        assert response.status_code == 200
        confirmation = response.json()
        assert client.put(url, json=settings).json() == confirmation

    migrate(db)
    with TestClient(create_app(db), base_url="http://127.0.0.1") as restarted:
        payload = restarted.get("/api/reviews").json()
        assert payload["total"] == 1
        summary = payload["recent"]
        assert [row["id"] for row in summary] == [confirmation["id"]]
        assert "body" not in summary[0]
        restored = restarted.get(f'/api/reviews/{confirmation["id"]}').json()
        assert restored["body"] == BODY
        assert all(restored[key] == value for key, value in settings.items())


def test_invalid_uploads_never_create_reviews(tmp_path):
    db = tmp_path / "contract.sqlite3"
    migrate(db)
    with TestClient(create_app(db), base_url="http://127.0.0.1") as client:
        for name, body, status in (
            (".txt", BODY.encode(), 415),
            ("../不安全.txt", BODY.encode(), 415),
            ("测试合同.pdf", BODY.encode(), 415),
            ("测试合同.txt", b"", 422),
            ("测试合同.txt", "%PDF-1.7 伪装正文".encode(), 422),
            ("测试合同.txt", "合同\x01正文".encode(), 422),
            ("测试合同.txt", b" " * (1024 * 1024 + 1), 413),
        ):
            response = upload(client, name, body)
            assert response.status_code == status
            details = response.json()["detail"]
            assert details["message"] and details["retryable"] and details["trace_id"]
        assert client.get("/api/reviews").json() == {"total": 0, "recent": [], "pending_count": None, "high_count": None}
        response = upload(client, "测试合同.txt", BODY.encode("gb18030"))
        assert response.status_code == 201
        assert response.json()["body"] == BODY


def test_unconfirmed_upload_is_discarded_at_restart(tmp_path):
    db = tmp_path / "contract.sqlite3"
    migrate(db)
    with TestClient(create_app(db), base_url="http://127.0.0.1") as client:
        document_id = upload(client, "草稿.txt", BODY.encode()).json()["id"]
    with TestClient(create_app(db), base_url="http://127.0.0.1") as restarted:
        response = restarted.put(f"/api/documents/{document_id}/confirmation", json={
            "contract_type": "sale", "parties": ["测试采购方", "测试供货方"], "stance": "neutral",
        })
        assert response.status_code == 404
        assert "重新上传" in response.json()["detail"]["message"]


def test_review_total_is_independent_of_recent_limit(tmp_path):
    db = tmp_path / "contract.sqlite3"
    migrate(db)
    with TestClient(create_app(db), base_url="http://127.0.0.1") as client:
        for index in range(5):
            document_id = upload(client, f"测试合同{index}.txt", BODY.encode()).json()["id"]
            response = client.put(f"/api/documents/{document_id}/confirmation", json={
                "contract_type": "sale", "parties": ["测试采购方", "测试供货方"], "stance": "neutral",
            })
            assert response.status_code == 200
        summary = client.get("/api/reviews").json()
        assert summary["total"] == 5
        assert len(summary["recent"]) == 3
