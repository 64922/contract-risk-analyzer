from urllib.parse import quote
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.database import migrate


SETTINGS = {"contract_type": "sale", "parties": ["甲公司", "乙公司"], "stance": "party_a"}
BODY = "设备合同\n甲方：甲公司\n乙方：乙公司\n交付设备。"


def save(client, filename="设备合同.txt", settings=SETTINGS):
    upload = client.post(
        "/api/documents", content=BODY.encode(),
        headers={"X-Contract-Filename": quote(filename), "Content-Type": "application/octet-stream"},
    )
    assert upload.status_code == 201
    response = client.put(f"/api/documents/{upload.json()['id']}/confirmation", json=settings)
    assert response.status_code == 200
    return response.json()


def test_rerun_keeps_independent_settings_after_restart(tmp_path):
    database = tmp_path / "archive.sqlite3"
    migrate(database)
    output_id = str(uuid4())
    with TestClient(create_app(database), base_url="http://127.0.0.1") as client:
        previous = save(client)
        rerun = f"/api/reviews/{previous['id']}/reruns/{output_id}"
        updated = {"contract_type": "lease", "parties": ["甲分公司", "乙分公司"],
                   "stance": "party_b", "cloud_enabled": True}
        response = client.put(rerun, json=updated)
        assert response.status_code == 200
        next_review = response.json()
        assert next_review["id"] == output_id
        assert client.put(rerun, json=SETTINGS).json() == next_review
        other = save(client)
        assert client.put(f"/api/reviews/{other['id']}/reruns/{output_id}", json=updated).status_code == 409

    with TestClient(create_app(database), base_url="http://127.0.0.1") as restarted:
        assert restarted.get(f"/api/reviews/{previous['id']}").json() == previous
        restored = restarted.get(f"/api/reviews/{output_id}").json()
        assert restored == next_review
        assert restored["body"] == BODY
        assert all(restored[key] == value for key, value in updated.items())
        assert restarted.get("/api/reviews").json()["total"] == 3

def test_delete_leaves_other_reviews_and_shared_original_available(tmp_path):
    database = tmp_path / "archive.sqlite3"
    migrate(database)
    with TestClient(create_app(database), base_url="http://127.0.0.1") as client:
        previous = save(client)
        next_key = str(uuid4())
        client.put(f"/api/reviews/{previous['id']}/reruns/{next_key}", json=SETTINGS).raise_for_status()
        unrelated = save(client, "其他合同.txt")

        original = f"/api/documents/{previous['document_id']}/original"
        assert client.get(original).content == BODY.encode()

        deleted = client.delete(f"/api/reviews/{previous['id']}")
        assert deleted.status_code == 200
        assert deleted.json() == {"id": previous["id"]}
        assert client.get(f"/api/reviews/{previous['id']}").status_code == 404
        assert client.get(f"/api/reviews/{next_key}").json()["body"] == BODY
        assert client.put(f"/api/documents/{previous['id']}/confirmation", json=SETTINGS).status_code == 404
        assert client.put(f"/api/reviews/{next_key}/reruns/{previous['id']}", json=SETTINGS).status_code == 409
        assert client.get(original).content == BODY.encode()
        assert client.get(f"/api/reviews/{unrelated['id']}").json() == unrelated
        assert client.get("/api/reviews").json()["total"] == 2

        assert client.delete(f"/api/reviews/{next_key}").status_code == 200
        assert client.delete(f"/api/reviews/{next_key}").status_code == 200
        assert client.get(original).status_code == 404
        assert client.get("/api/reviews").json()["total"] == 1

def test_archive_filters_name_type_and_unavailable_risk_and_matches_home(tmp_path):
    database = tmp_path / "archive.sqlite3"
    migrate(database)
    with TestClient(create_app(database), base_url="http://127.0.0.1") as client:
        device = save(client, "设备_合同.txt")
        service = save(client, "维保合同.txt", SETTINGS | {"contract_type": "service"})
        save(client, "设备优惠合同.txt")

        archive = client.get("/api/archive")
        assert archive.status_code == 200
        home = client.get("/api/reviews").json()
        assert len(archive.json()) == home["total"]
        assert archive.json() == home["recent"]
        assert all(row["risk_level"] is None and row["score"] is None and row["pending_count"] is None
                   for row in archive.json())

        def find(**params):
            response = client.get("/api/archive", params=params)
            assert response.status_code == 200
            return [row["id"] for row in response.json()]

        assert find(name=" _ ") == [device["id"]]
        assert find(name="合同", contract_type="service") == [service["id"]]
        assert find(risk="high") == []
        assert find(risk="unavailable", sort="score") == find()
        assert find(sort="pending") == find()


def test_home_counts_all_reviews_with_persisted_metrics(tmp_path):
    from sqlalchemy import text

    from backend.database import connect

    database = tmp_path / "archive.sqlite3"
    migrate(database)
    with TestClient(create_app(database), base_url="http://127.0.0.1") as client:
        older = save(client)
        middle = save(client)
        for _ in range(3):
            save(client)

        # 批次二只读审查指标，以既有记录模拟后续批次产生的持久化结果。
        engine = connect(database)
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE reviews SET risk_level = :level, pending_count = :pending WHERE id = :key"),
                [{"level": "high", "pending": 4, "key": older["id"]},
                 {"level": "medium", "pending": 2, "key": middle["id"]}],
            )
        engine.dispose()
        home = client.get("/api/reviews").json()
        assert home["total"] == 5
        assert home["pending_count"] == 6 and home["high_count"] == 1
        assert all(record["id"] not in {older["id"], middle["id"]} for record in home["recent"])


def test_caller_cannot_reserve_an_uploaded_draft_as_rerun(tmp_path):
    database = tmp_path / "archive.sqlite3"
    migrate(database)
    with TestClient(create_app(database), base_url="http://127.0.0.1") as client:
        source = save(client)
        replacement = "乙方交付办公场所。"
        draft = client.post(
            "/api/documents", content=replacement.encode(),
            headers={"X-Contract-Filename": "draft.txt", "Content-Type": "application/octet-stream"},
        ).json()
        key = draft["id"]
        assert client.put(f"/api/reviews/{source['id']}/reruns/{key}", json=SETTINGS).status_code == 409
        confirmed = client.put(f"/api/documents/{key}/confirmation", json=SETTINGS).json()
        assert confirmed["document_id"] == key
        assert confirmed["body"] == replacement
        assert client.get(f"/api/reviews/{key}").json() == confirmed
