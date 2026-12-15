"""从验收锁记录加载本地推理产物。运行时无需语料集或 Hugging Face 网络。"""
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Callable

from .data import sha256


RUN_ID = "batch03-recovery-01"
LOCK_SHA256 = "508b4a54f834900772ab43b43d91bff045a1d31d3815867453b2f8d383c86ce6"
UNAVAILABLE_MESSAGE = "本地模型不可用，请检查已验收的模型文件后重新审查。"


class ModelUnavailable(RuntimeError):
    pass


def runtime_lock_path(storage: Path) -> Path:
    return storage / "experiments" / RUN_ID / "lock.json"


def read_runtime_lock(storage: Path) -> dict:
    from hashlib import sha256 as digest

    try:
        contents = runtime_lock_path(storage).read_bytes()
        if digest(contents).hexdigest() != LOCK_SHA256:
            raise ValueError("模型锁定记录与验收摘要不符")
        return json.loads(contents)
    except (OSError, ValueError) as error:
        raise ModelUnavailable(UNAVAILABLE_MESSAGE) from error


def _load_entity(storage, lock, method):
    provenance = {"run_id": RUN_ID, "lock_sha256": LOCK_SHA256, "entity_model": method, "entity_run": None}
    if method == "rules":
        from .rules import predict

        return predict, provenance

    import torch

    torch.set_num_threads(2)
    run = lock["entity_model_runs"][method]
    directory = storage / "models" / method / run
    files = lock["fingerprints"]["entity_models"][method]
    if any(sha256(directory / name) != expected for name, expected in files.items()):
        raise ValueError("实体模型文件与锁定摘要不符")
    if method == "bilstm-crf":
        from .bilstm import load_predictor
    else:
        from .macbert import load_predictor
    predictor = load_predictor(directory, device="cpu")
    return predictor.predict, provenance | {"entity_run": run}


def load_locked_entity(storage: Path, method: str | None = None):
    """返回指定的已验收推理方法、可调用预测器所对应的溯源信息。"""
    lock = read_runtime_lock(storage)
    try:
        return _load_entity(storage, lock, method or lock["selected_entity_model"])
    except (ImportError, OSError, ValueError, KeyError, RuntimeError) as error:
        raise ModelUnavailable(UNAVAILABLE_MESSAGE) from error


@dataclass(frozen=True)
class LockedModels:
    predict: Callable
    classify: Callable
    provenance: dict


def load_locked_models(storage: Path) -> LockedModels:
    lock = read_runtime_lock(storage)
    try:
        from .clause_semantic import MacBertClauseClassifier, load_clause_model
        from .clauses import clause_labeler

        predict, provenance = _load_entity(storage, lock, lock["selected_entity_model"])
        path = storage / "experiments" / RUN_ID / "clause-model.json"
        if sha256(path) != lock["clause_model_sha256"]:
            raise ValueError("条款模型文件与锁定摘要不符")
        state = load_clause_model(path)
        encoder = storage / "cache" / "macbert" / state["encoder_revision"]
        model = MacBertClauseClassifier(state, encoder, device="cpu")
        config = lock["selected_clause"]
        classify = clause_labeler(config["mode"], model, config["threshold"])
        return LockedModels(predict, classify, provenance | {
            "clause_model": lock["clause_model"]["kind"],
            "clause_model_sha256": lock["clause_model_sha256"],
            "clause_threshold": config["threshold"],
        })
    except (ImportError, OSError, ValueError, KeyError, RuntimeError) as error:
        raise ModelUnavailable(UNAVAILABLE_MESSAGE) from error
