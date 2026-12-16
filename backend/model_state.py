"""记录当前本机服务进程内已加载的本地模型。"""
from __future__ import annotations

from threading import Lock

TRACKED_MODELS = frozenset({"bilstm-crf", "macbert-softmax", "macbert-crf", "bge"})
_loaded: set[str] = set()
_lock = Lock()


def mark_model_loaded(model_id: str) -> None:
    if model_id in TRACKED_MODELS:
        with _lock:
            _loaded.add(model_id)


def loaded_models() -> frozenset[str]:
    with _lock:
        return frozenset(_loaded)
