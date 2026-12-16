"""系统设置持久化、校验与历史记录隔离。"""
import json

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.database import migrate


def client_for(database, **options):
    migrate(database)
    return TestClient(create_app(database, **options), base_url="http://127.0.0.1")


def settings_file(database):
    return database.parent / "settings.json"


def test_settings_default_to_cloud_disabled_without_creating_file(tmp_path):
    database = tmp_path / "runtime" / "contracts.sqlite3"
    with client_for(database) as client:
        response = client.get("/api/settings")
        assert response.status_code == 200
        assert response.json() == {
            "cloud_enhancement_default": False,
            "source": "default",
            "warning": None,
        }
    assert not settings_file(database).exists()


def test_cloud_default_setting_is_saved_and_restored_after_restart(tmp_path):
    database = tmp_path / "runtime" / "contracts.sqlite3"
    with client_for(database) as client:
        saved = client.put("/api/settings", json={"cloud_enhancement_default": True})
        assert saved.status_code == 200
        assert saved.json() == {
            "cloud_enhancement_default": True,
            "source": "stored",
            "warning": None,
        }
    path = settings_file(database)
    assert path == tmp_path / "runtime" / "settings.json"
    assert json.loads(path.read_text("utf-8")) == {"cloud_enhancement_default": True}
    assert list(path.parent.glob(".settings-*.tmp")) == []

    with client_for(database) as restarted:
        assert restarted.get("/api/settings").json() == {
            "cloud_enhancement_default": True,
            "source": "stored",
            "warning": None,
        }
        assert restarted.put(
            "/api/settings", json={"cloud_enhancement_default": False}
        ).json()["cloud_enhancement_default"] is False
    assert json.loads(path.read_text("utf-8")) == {"cloud_enhancement_default": False}


def test_invalid_settings_are_rejected_without_changing_saved_file(tmp_path):
    database = tmp_path / "settings.sqlite3"
    with client_for(database) as client:
        assert client.put(
            "/api/settings", json={"cloud_enhancement_default": True}
        ).status_code == 200
        before = settings_file(database).read_bytes()
        for payload in (
            {},
            {"cloud_enhancement_default": "true"},
            {"cloud_enhancement_default": 1},
            {"cloud_enhancement_default": None},
            {"cloud_enhancement_default": True, "extra": True},
            {"cloud_enabled": True},
            [],
        ):
            response = client.put("/api/settings", json=payload)
            assert response.status_code == 422, payload
            detail = response.json()["detail"]
            assert detail["message"] and detail["retryable"] is False and detail["trace_id"]
        for body in (b"", b"{", b"null", b'{"cloud_enhancement_default": true,}'):
            response = client.put(
                "/api/settings", content=body, headers={"Content-Type": "application/json"}
            )
            assert response.status_code == 422, body
        oversized = client.put(
            "/api/settings",
            content=b'{"cloud_enhancement_default": true}' + b" " * 2048,
            headers={"Content-Type": "application/json"},
        )
        assert oversized.status_code == 413
        assert settings_file(database).read_bytes() == before


def test_corrupted_settings_fall_back_safely_and_can_be_repaired(tmp_path):
    database = tmp_path / "settings.sqlite3"
    path = settings_file(database)
    for corrupted in (
        b"{broken",
        b'{"cloud_enhancement_default": "yes"}',
        b'{"cloud_enhancement_default": true, "other": 1}',
    ):
        path.write_bytes(corrupted)
        with client_for(database) as client:
            response = client.get("/api/settings")
            assert response.status_code == 200
            payload = response.json()
            assert payload["cloud_enhancement_default"] is False
            assert payload["source"] == "safe_default"
            assert payload["warning"]
            repaired = client.put("/api/settings", json={"cloud_enhancement_default": True})
            assert repaired.status_code == 200
            assert repaired.json() == {
                "cloud_enhancement_default": True,
                "source": "stored",
                "warning": None,
            }
        assert json.loads(path.read_text("utf-8")) == {"cloud_enhancement_default": True}


def test_failed_atomic_replace_preserves_previous_settings_and_cleans_temp_file(
    tmp_path, monkeypatch
):
    import backend.settings as settings_module

    database = tmp_path / "settings.sqlite3"
    with client_for(database) as client:
        assert client.put(
            "/api/settings", json={"cloud_enhancement_default": False}
        ).status_code == 200
        original = settings_file(database).read_bytes()

        def fail_replace(source, target):
            raise OSError("磁盘写入失败")

        monkeypatch.setattr(settings_module.os, "replace", fail_replace)
        response = client.put("/api/settings", json={"cloud_enhancement_default": True})
        assert response.status_code == 503
        detail = response.json()["detail"]
        assert detail["retryable"] is True and detail["message"] and detail["trace_id"]
        assert settings_file(database).read_bytes() == original
        assert list(database.parent.glob(".settings-*.tmp")) == []


def test_switching_cloud_default_does_not_rewrite_history_or_workflow_snapshots(tmp_path):
    from backend.models import Document, Review, Workflow
    from sqlalchemy.orm import Session

    database = tmp_path / "runtime" / "contracts.sqlite3"
    snapshot = {
        "sequence": 2,
        "attempt": 1,
        "result_available": True,
        "status": "completed",
        "completed": 8,
        "nodes": {"document": {"status": "completed", "summary": "已校验", "elapsed_ms": 12}},
    }
    from backend.database import connect

    migrate(database)
    engine = connect(database)
    try:
        with Session(engine) as db:
            db.add(Document(
                id="00000000-0000-4000-8000-000000000001",
                filename="历史合同.txt",
                original="历史合同正文".encode(),
                body="历史合同正文",
                parsed=None,
            ))
            db.add(Review(
                id="00000000-0000-4000-8000-000000000001",
                document_id="00000000-0000-4000-8000-000000000001",
                contract_type="sale",
                party_a="采购方",
                party_b="供货方",
                stance="neutral",
                created_at="2026-12-15T08:00:00.000+00:00",
                cloud_enabled=True,
                risk_level="medium",
                risk_count=3,
                risk_coverage="full",
                score=28,
                pending_count=2,
            ))
            db.add(Workflow(
                review_id="00000000-0000-4000-8000-000000000001",
                status="completed",
                queued_at="2026-12-15T08:00:00.000+00:00",
                snapshot=snapshot,
            ))
            db.commit()
    finally:
        engine.dispose()

    with client_for(database, migrate_schema=True) as client:
        for value in (True, False, True):
            assert client.put(
                "/api/settings", json={"cloud_enhancement_default": value}
            ).status_code == 200
            archive = client.get("/api/archive").json()
            assert [row["cloud_enabled"] for row in archive] == [True]
            assert client.get(
                "/api/reviews/00000000-0000-4000-8000-000000000001/workflow"
            ).json() == snapshot
            assert client.get("/api/reviews").json()["total"] == 1
