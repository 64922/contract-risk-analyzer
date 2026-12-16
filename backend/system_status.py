"""本机运行状态探测：GPU/CUDA、模型文件与加载、磁盘和记录。"""
from __future__ import annotations

from functools import lru_cache
import logging
from pathlib import Path
from shutil import disk_usage

from sqlalchemy import Engine, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.model_state import loaded_models
from backend.models import Review
from contract_nlp.data import sha256
from contract_nlp.inference import read_runtime_lock

logger = logging.getLogger(__name__)
BGE_CACHE_REVISION = "8399f11f8da998fe932df2684586c92024219d05"
BGE_REQUIRED_FILES = ("config.json", "model.safetensors", "tokenizer.json")
ENTITY_MODELS = (
    ("macbert-crf", "MacBERT-CRF", "macbert-crf"),
    ("bilstm-crf", "BiLSTM-CRF", "bilstm-crf"),
    ("macbert", "MacBERT", "macbert-softmax"),
)
LOCK_SOURCE = "本机模型锁定记录与文件摘要"
BGE_SOURCE = "本机 BGE 缓存文件检查（无锁定摘要）"
GPU_SOURCE = "本机 PyTorch CUDA 检测"
STORAGE_SOURCE = "storage 根所在磁盘容量"
RECORDS_SOURCE = "本机 SQLite 审查记录"


@lru_cache(maxsize=256)
def _digest(path: str, size: int, mtime_ns: int) -> str:
    # 以大小和修改时间作缓存键，避免每次状态查询都重算大权重摘要。
    return sha256(Path(path))


def probe_gpu() -> dict:
    base = {
        "status": "unavailable", "device": None, "cuda_version": None,
        "torch_version": None, "memory_total_bytes": None, "reason": None, "source": GPU_SOURCE,
    }
    try:
        import torch
    except Exception as error:
        logger.warning("GPU/CUDA 探测不可用 %s", type(error).__name__)
        return base | {"reason": "当前环境未安装或无法加载 PyTorch，无法检查 GPU/CUDA。"}
    try:
        cuda_version = getattr(getattr(torch, "version", None), "cuda", None)
        if not cuda_version:
            return base | {"reason": "当前 PyTorch 未启用 CUDA 构建，无法使用 GPU。"}
        if not torch.cuda.is_available():
            return base | {"reason": "未检测到可用的 CUDA 设备或驱动。"}
        device = torch.cuda.get_device_name(0)
        properties = torch.cuda.get_device_properties(0)
        memory_total = getattr(properties, "total_memory", None)
        return base | {
            "status": "available",
            "device": str(device),
            "cuda_version": str(cuda_version),
            "torch_version": str(getattr(torch, "__version__", "")),
            "memory_total_bytes": int(memory_total) if isinstance(memory_total, int) and memory_total > 0 else None,
        }
    except Exception as error:
        logger.warning("GPU/CUDA 状态读取失败 %s", type(error).__name__)
        return base | {"reason": "无法读取本机 GPU/CUDA 状态，请检查驱动与运行环境。"}


def _entity_model_status(artifact_root: Path, lock: dict | None, method: str) -> tuple[bool, str | None]:
    if lock is None:
        return False, "本地模型锁定记录缺失或校验失败。"
    try:
        fingerprints = lock["fingerprints"]["entity_models"]
        run = lock["entity_model_runs"][method]
        files = fingerprints[method]
        if not isinstance(files, dict) or not files:
            raise ValueError("empty fingerprints")
        directory = artifact_root / "models" / method / str(run)
        for name, expected in files.items():
            path = directory / name
            if not path.is_file():
                raise FileNotFoundError(name)
            stat = path.stat()
            if _digest(str(path), stat.st_size, stat.st_mtime_ns) != expected:
                raise ValueError("digest mismatch")
        return True, None
    except FileNotFoundError:
        return False, "本地模型文件缺失，请检查模型产物。"
    except (KeyError, TypeError, ValueError):
        return False, "本地模型锁定记录不完整或模型文件与锁定摘要不符。"
    except OSError:
        return False, "无法读取本地模型文件。"


def _bge_status(artifact_root: Path) -> tuple[bool, str | None]:
    directory = artifact_root / "cache" / "bge-small-zh-v1.5" / BGE_CACHE_REVISION
    try:
        available = all(
            (directory / name).is_file() and (directory / name).stat().st_size > 0
            for name in BGE_REQUIRED_FILES
        )
    except OSError:
        return False, "无法读取 BGE 中文向量模型本机缓存。"
    return available, None if available else "未找到完整的 BGE 中文向量模型本机缓存。"


def models_status(artifact_root: Path) -> list[dict]:
    try:
        lock = read_runtime_lock(artifact_root)
    except Exception as error:
        logger.warning("模型锁定记录不可用 %s", type(error).__name__)
        lock = None
    loaded = loaded_models()
    models = []
    for model_id, name, method in ENTITY_MODELS:
        available, reason = _entity_model_status(artifact_root, lock, method)
        models.append({
            "id": model_id, "name": name, "available": available, "loaded": method in loaded,
            "reason": reason, "source": LOCK_SOURCE,
        })
    available, reason = _bge_status(artifact_root)
    models.append({
        "id": "bge", "name": "BGE 中文向量模型", "available": available,
        "loaded": "bge" in loaded, "reason": reason, "source": BGE_SOURCE,
    })
    return models


def storage_status(storage_root: Path) -> dict:
    base = {
        "available": False, "total_bytes": None, "used_bytes": None, "free_bytes": None,
        "reason": None, "source": STORAGE_SOURCE,
    }
    try:
        target = Path(storage_root).resolve()
        while not target.exists() and target != target.parent:
            target = target.parent
        usage = disk_usage(target)
        return base | {
            "available": True, "total_bytes": int(usage.total),
            "used_bytes": int(usage.used), "free_bytes": int(usage.free),
        }
    except OSError as error:
        logger.warning("本机磁盘状态读取失败 %s", type(error).__name__)
        return base | {"reason": "无法读取本机磁盘状态。"}


def records_status(engine: Engine) -> dict:
    base = {
        "available": False, "review_count": None, "pending_count": None,
        "reason": None, "source": RECORDS_SOURCE,
    }
    try:
        with Session(engine) as db:
            total = db.scalar(select(func.count(Review.id))) or 0
            pending = db.scalar(select(func.coalesce(func.sum(Review.pending_count), 0))) or 0
        return base | {
            "available": True, "review_count": int(total), "pending_count": int(pending),
        }
    except (SQLAlchemyError, OSError) as error:
        logger.warning("本机审查记录状态读取失败 %s", type(error).__name__)
        return base | {"reason": "无法读取本机审查记录。"}


def system_status(engine: Engine, *, artifact_root: Path, storage_root: Path) -> dict:
    return {
        "gpu": probe_gpu(),
        "models": models_status(Path(artifact_root)),
        "storage": storage_status(Path(storage_root)),
        "records": records_status(engine),
    }
