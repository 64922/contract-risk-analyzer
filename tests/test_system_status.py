"""运行状态 API：GPU/CUDA、本地模型、磁盘与记录。"""
from hashlib import sha256
import json
import sys
from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.database import migrate
from test_settings import client_for


def fake_torch(*, available=True, cuda_version="12.8", device="NVIDIA GeForce RTX 4060 Laptop GPU",
               total_memory=8 * 1024**3, failure=None):
    def is_available():
        if failure is not None:
            raise failure
        return available

    return SimpleNamespace(
        __version__="2.11.0+cu128",
        version=SimpleNamespace(cuda=cuda_version),
        cuda=SimpleNamespace(
            is_available=is_available,
            get_device_name=lambda index: device,
            get_device_properties=lambda index: SimpleNamespace(total_memory=total_memory),
        ),
    )


def test_status_reports_real_gpu_models_storage_and_records(tmp_path, monkeypatch):
    from backend import model_state

    monkeypatch.setattr(model_state, "_loaded", set())
    monkeypatch.setitem(sys.modules, "torch", fake_torch())
    database = tmp_path / "runtime" / "contracts.sqlite3"
    with client_for(database) as client:
        response = client.get("/api/system/status")
        assert response.status_code == 200
        status = response.json()
        assert set(status) == {"gpu", "models", "storage", "records"}
        assert status["gpu"] == {
            "status": "available",
            "device": "NVIDIA GeForce RTX 4060 Laptop GPU",
            "cuda_version": "12.8",
            "torch_version": "2.11.0+cu128",
            "memory_total_bytes": 8 * 1024**3,
            "reason": None,
            "source": "本机 PyTorch CUDA 检测",
        }
        assert [row["name"] for row in status["models"]] == [
            "MacBERT-CRF", "BiLSTM-CRF", "MacBERT", "BGE 中文向量模型",
        ]
        assert all(row["available"] is False and row["loaded"] is False for row in status["models"])
        assert all(row["reason"] and row["source"] for row in status["models"])
        storage = status["storage"]
        assert storage["available"] is True and storage["reason"] is None
        assert storage["total_bytes"] > 0 and storage["free_bytes"] >= 0
        assert storage["used_bytes"] >= 0 and storage["source"]
        assert status["records"] == {
            "available": True,
            "review_count": 0,
            "pending_count": 0,
            "reason": None,
            "source": "本机 SQLite 审查记录",
        }


def test_status_reports_unavailable_cuda_build_and_never_claims_gpu(tmp_path, monkeypatch):
    database = tmp_path / "status.sqlite3"
    cases = [
        (None, "PyTorch"),
        (fake_torch(available=False, cuda_version=None), "CUDA 构建"),
        (fake_torch(available=False), "CUDA 设备"),
        (fake_torch(failure=RuntimeError("private-driver-error")), "GPU/CUDA"),
    ]
    for module, expected in cases:
        monkeypatch.setitem(sys.modules, "torch", module)
        with client_for(database) as client:
            response = client.get("/api/system/status")
            assert response.status_code == 200
            gpu = response.json()["gpu"]
            assert gpu["status"] == "unavailable"
            assert gpu["device"] is None and gpu["cuda_version"] is None
            assert expected in gpu["reason"]
            assert gpu["source"] == "本机 PyTorch CUDA 检测"
            assert "private-driver-error" not in response.text


def _write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


def synthetic_lock(storage):
    files = {
        "macbert-crf": ("macbert-crf", "run-crf", "config.json"),
        "bilstm-crf": ("bilstm-crf", "run-bilstm", "weights.safetensors"),
        "macbert-softmax": ("macbert-softmax", "run-softmax", "model.safetensors"),
    }
    runs = {}
    fingerprints = {}
    for method, (model, run, filename) in files.items():
        path = storage / "models" / model / run / filename
        _write(path, f"{method}-weights")
        runs[method] = run
        fingerprints[method] = {filename: sha256(path.read_bytes()).hexdigest()}
    return {
        "entity_model_runs": runs,
        "fingerprints": {"entity_models": fingerprints},
    }


def _bge_cache(storage):
    directory = storage / "cache" / "bge-small-zh-v1.5" / "8399f11f8da998fe932df2684586c92024219d05"
    for name in ("config.json", "model.safetensors", "tokenizer.json"):
        _write(directory / name, name)
    return directory


def test_status_verifies_model_lock_files_and_loaded_state(tmp_path, monkeypatch):
    database = tmp_path / "status.sqlite3"
    lock = synthetic_lock(tmp_path)
    _bge_cache(tmp_path)
    monkeypatch.setattr("backend.system_status.read_runtime_lock", lambda storage: lock)
    monkeypatch.setattr("backend.system_status.loaded_models", lambda: frozenset())
    with client_for(database, artifact_root=tmp_path) as client:
        status = client.get("/api/system/status").json()
        models = {row["id"]: row for row in status["models"]}
        assert set(models) == {"macbert-crf", "bilstm-crf", "macbert", "bge"}
        assert all(row["available"] is True and row["loaded"] is False for row in models.values())
        assert all(row["reason"] is None for row in models.values())
        assert models["macbert"]["source"] == "本机模型锁定记录与文件摘要"
        assert "无锁定摘要" in models["bge"]["source"]

        monkeypatch.setattr(
            "backend.system_status.loaded_models", lambda: frozenset({"macbert-softmax", "bilstm-crf"}),
        )
        models = {row["id"]: row for row in client.get("/api/system/status").json()["models"]}
        assert models["macbert"]["loaded"] is True and models["bilstm-crf"]["loaded"] is True
        assert models["macbert-crf"]["loaded"] is False and models["bge"]["loaded"] is False
        assert all(row["available"] is True for row in models.values())

        (tmp_path / "models" / "bilstm-crf" / "run-bilstm" / "weights.safetensors").unlink()
        models = {row["id"]: row for row in client.get("/api/system/status").json()["models"]}
        assert models["bilstm-crf"]["available"] is False
        assert "缺失" in models["bilstm-crf"]["reason"]
        assert models["bilstm-crf"]["loaded"] is True

        _write(tmp_path / "models" / "macbert-crf" / "run-crf" / "config.json", "tampered")
        models = {row["id"]: row for row in client.get("/api/system/status").json()["models"]}
        assert models["macbert-crf"]["available"] is False
        assert "不符" in models["macbert-crf"]["reason"]

        _write(tmp_path / "cache" / "bge-small-zh-v1.5" / "8399f11f8da998fe932df2684586c92024219d05" / "model.safetensors", "")
        models = {row["id"]: row for row in client.get("/api/system/status").json()["models"]}
        assert models["bge"]["available"] is False and models["bge"]["reason"]


def test_status_marks_lock_digest_failure_as_unavailable(tmp_path, monkeypatch):
    database = tmp_path / "status.sqlite3"
    lock_path = tmp_path / "experiments" / "batch03-recovery-01" / "lock.json"
    _write(lock_path, '{"tampered": true}')
    _bge_cache(tmp_path)
    monkeypatch.setitem(sys.modules, "torch", fake_torch())
    with client_for(database, artifact_root=tmp_path) as client:
        models = {row["id"]: row for row in client.get("/api/system/status").json()["models"]}
        for key in ("macbert-crf", "bilstm-crf", "macbert"):
            assert models[key]["available"] is False and models[key]["loaded"] is False
            assert "锁定记录" in models[key]["reason"]
        assert models["bge"]["available"] is True


def test_status_reads_disk_and_records_and_degrades_on_failures(tmp_path, monkeypatch):
    from backend.models import Document, Review
    from backend.database import connect
    from sqlalchemy.orm import Session

    database = tmp_path / "runtime" / "contracts.sqlite3"
    migrate(database)
    engine = connect(database)
    try:
        with Session(engine) as db:
            for index, pending in enumerate((3, None)):
                key = f"00000000-0000-4000-8000-00000000000{index + 1}"
                db.add(Document(
                    id=key, filename=f"记录{index}.txt", original=b"body", body="合同正文", parsed=None,
                ))
                db.add(Review(
                    id=key, document_id=key, contract_type="sale", party_a="甲方", party_b="乙方",
                    stance="neutral", created_at="2026-12-15T08:00:00.000+00:00",
                    cloud_enabled=False, pending_count=pending,
                ))
            db.commit()
    finally:
        engine.dispose()

    with client_for(database) as client:
        records = client.get("/api/system/status").json()["records"]
        assert records == {
            "available": True,
            "review_count": 2,
            "pending_count": 3,
            "reason": None,
            "source": "本机 SQLite 审查记录",
        }

        import backend.system_status as status_module

        def failing_disk(path):
            raise OSError("private-disk-error")

        monkeypatch.setattr(status_module, "disk_usage", failing_disk)
        gpu = client.get("/api/system/status").json()
        assert gpu["storage"]["available"] is False
        assert gpu["storage"]["total_bytes"] is None and gpu["storage"]["free_bytes"] is None
        assert gpu["storage"]["reason"] == "无法读取本机磁盘状态。"
        assert "private-disk-error" not in json.dumps(gpu, ensure_ascii=False)
        assert gpu["records"]["available"] is True

    blank_database = tmp_path / "blank" / "contracts.sqlite3"
    client = TestClient(create_app(blank_database), base_url="http://127.0.0.1")
    try:
        response = client.get("/api/system/status")
        assert response.status_code == 200
        assert response.json()["records"] == {
            "available": False,
            "review_count": None,
            "pending_count": None,
            "reason": "无法读取本机审查记录。",
            "source": "本机 SQLite 审查记录",
        }
    finally:
        client.close()


def test_status_never_exposes_credentials_budget_or_cost(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-status-secret-value")
    monkeypatch.setitem(sys.modules, "torch", fake_torch())
    database = tmp_path / "status.sqlite3"
    with client_for(database) as client:
        response = client.get("/api/system/status")
    text = response.text
    assert "sk-status-secret-value" not in text
    for forbidden in ("budget", "cost", "费用", "预算", "token"):
        assert forbidden not in text.lower()


def test_arena_records_loaded_models_for_status_without_faking_files(tmp_path, monkeypatch):
    from backend import model_state

    monkeypatch.setattr(model_state, "_loaded", set())
    monkeypatch.setattr(
        "backend.lab_api.load_locked_entity",
        lambda storage, method: (lambda text: [], {"run_id": "test", "entity_run": None}),
    )
    database = tmp_path / "status.sqlite3"
    with client_for(database, artifact_root=tmp_path) as client:
        response = client.post("/api/lab/arena", json={"text": "买方应支付800元。"})
        assert response.status_code == 200
        models = {row["id"]: row for row in client.get("/api/system/status").json()["models"]}
        for key in ("macbert-crf", "bilstm-crf", "macbert"):
            assert models[key]["available"] is False
            assert models[key]["loaded"] is True
        assert models["bge"]["loaded"] is False
        assert model_state.loaded_models() == frozenset({
            "bilstm-crf", "macbert-softmax", "macbert-crf",
        })
