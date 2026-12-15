"""实验中心通过应用的 HTTP 边界读取锁定产物。"""

from fastapi.testclient import TestClient

from backend.app import create_app


def test_lab_reports_missing_artifacts_without_sample_metrics(tmp_path):
    client = TestClient(create_app(tmp_path / "test.sqlite3", artifact_root=tmp_path), headers={"host": "localhost"})
    for tab in ("experiment", "dataset"):
        response = client.get(f"/api/lab/{tab}")
        assert response.status_code == 503
        assert response.json()["detail"]["retryable"] is True


def test_arena_preserves_custom_input_and_identifies_unavailable_methods(tmp_path):
    client = TestClient(create_app(tmp_path / "test.sqlite3", artifact_root=tmp_path), headers={"host": "localhost"})
    text = " 买方应于五日内支付800元。 "
    response = client.post("/api/lab/arena", json={"text": text})
    assert response.status_code == 200
    result = response.json()
    assert result["text"] == text
    assert set(result["methods"]) == {"rules", "bilstm-crf", "macbert-softmax", "macbert-crf"}
    for method in result["methods"].values():
        assert method == {"error": "本机模型不可用，请检查锁定权重后重试。"}


def test_arena_rejects_blank_or_oversized_input(tmp_path):
    client = TestClient(create_app(tmp_path / "test.sqlite3", artifact_root=tmp_path), headers={"host": "localhost"})
    for text in ("  ", "文" * 513):
        assert client.post("/api/lab/arena", json={"text": text}).status_code == 422

def test_base_app_starts_without_optional_training_dependencies(tmp_path):
    from subprocess import run
    from sys import executable

    script = """
from importlib.abc import MetaPathFinder
from pathlib import Path
import sys

class NoTrainingDependencies(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in {"safetensors", "torch", "transformers", "tokenizers", "numpy", "scipy"}:
            raise ModuleNotFoundError(fullname)

sys.meta_path.insert(0, NoTrainingDependencies())
from fastapi.testclient import TestClient
from backend.app import create_app

storage = Path(sys.argv[1])
with TestClient(create_app(storage / "base.sqlite", migrate_schema=True), base_url="http://localhost") as client:
    assert client.get("/api/reviews").json()["total"] == 0
    assert client.get("/api/lab/experiment").status_code == 503
    assert client.post("/api/lab/arena", json={"text": "采购合同"}).status_code == 200
"""
    process = run([executable, "-c", script, str(tmp_path)], capture_output=True, text=True, timeout=20)
    assert process.returncode == 0, process.stderr
