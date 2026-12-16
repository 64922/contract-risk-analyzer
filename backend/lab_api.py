"""以锁定产物为来源提供 NLP 实验中心数据。"""

from functools import lru_cache
from hashlib import sha256
import json
import logging
from math import prod
from pathlib import Path
from threading import Lock
from time import perf_counter

from fastapi import APIRouter
from pydantic import BaseModel, Field, field_validator

from backend.api_errors import failure
from backend.model_state import mark_model_loaded
from contract_corpus.annotation import SPLITS
from contract_nlp.data import load_splits, sha256 as file_sha256
from contract_nlp.inference import LOCK_SHA256, RUN_ID, ModelUnavailable, load_locked_entity, read_runtime_lock

METHODS = ("rules", "bilstm-crf", "macbert-softmax", "macbert-crf")
DATASET_VERSION = "zh-contracts-v2"
TEST_REPORT_SHA256 = "f75bf362f9c53d8807fa44aaacf98a8c421953e5fd83224691a72e748140843b"
ARTIFACT_ERRORS = (OSError, ValueError, KeyError, TypeError, ModelUnavailable)


def _read_json(path, expected=None):
    payload = path.read_bytes()
    if expected is not None and sha256(payload).hexdigest() != expected:
        raise ValueError("实验产物摘要不匹配")
    return json.loads(payload)


def _dataset(storage, lock):
    hashes = lock["fingerprints"]["corpus"]
    # 第三批验收使用恢复目录。若已将同一冻结版本归档，也可从标准目录读取。
    candidates = (storage / "datasets", storage / "tests" / "03" / "recovered")
    for parent in candidates:
        dataset = parent / DATASET_VERSION
        try:
            if file_sha256(dataset / "manifest.json") == hashes["manifest.json"]:
                break
        except OSError:
            continue
    else:
        raise ValueError("未找到与评估锁匹配的冻结语料")

    manifest, splits = load_splits(dataset, SPLITS)
    quality = _read_json(dataset / "quality.json", hashes["quality.json"])
    sources = _read_json(dataset / "splits.json", hashes["splits.json"])
    samples = []
    seen = set()
    origins = {method: 0 for method in ("official", "synthetic", "augmented")}
    for documents in splits.values():
        for doc in documents:
            origins[doc["method"]] = origins.get(doc["method"], 0) + 1
            if doc["source"] in seen:
                continue
            # 避免在样本选择器重复展示同一模板的仿真变体。
            clause = max(doc["clauses"], key=lambda row: len(row["entities"]))
            samples.append({
                "id": clause["id"], "split": doc["split"], "source": doc["source"],
                "text": clause["text"], "bio": clause["bio"],
            })
            seen.add(doc["source"])

    return {
        "version": manifest["dataset_version"], "manifest_sha256": hashes["manifest.json"],
        "seed": manifest["seed"], "entity_labels": manifest["entity_labels"],
        "splits": quality["splits"], "review": quality["review"], "origins": origins,
        "sources": sources, "samples": samples,
    }


def _parameters(storage, method, run, digest):
    filename = "weights.safetensors" if method == "bilstm-crf" else "model.safetensors"
    weights = storage / "models" / method / run / filename
    if file_sha256(weights) != digest:
        raise ValueError("权重摘要不匹配")
    from safetensors import SafetensorError, safe_open

    try:
        with safe_open(weights, framework="numpy") as stored:
            # 当前模型的持久张量均为参数，CRF 限制掩码未写入权重。
            return sum(prod(stored.get_slice(key).get_shape()) for key in stored.keys())
    except SafetensorError as error:
        raise ValueError("无法读取模型权重张量") from error


def _training(storage, method, run, lock):
    fingerprints = lock["fingerprints"]
    report = _read_json(storage / "experiments" / run / "metrics.json",
                        fingerprints["entity_training_reports"][method])
    epochs = report["epochs"]
    try:
        parameters = _parameters(storage, method, run, report["weights_sha256"])
    except (ImportError, *ARTIFACT_ERRORS) as error:
        logging.getLogger(__name__).warning("实验模型参数量不可用 %s %s", method, type(error).__name__)
        parameters = None
    return {
        "run_id": run, "code_commit": report["code_commit"], "seed": report["seed"],
        "device": report["device"], "hardware": report["hardware"],
        "weights_sha256": report["weights_sha256"], "best_epoch": report["best_epoch"],
        "config": report["config"], "parameters": parameters,
        "peak_vram_bytes": max((row["peak_vram_bytes"] for row in epochs if
                                row.get("peak_vram_bytes") is not None), default=None),
        "epochs": [{key: row[key] for key in ("epoch", "train_loss", "entity_f1")} for row in epochs],
    }


def _experiment(storage, lock):
    report = _read_json(storage / "experiments" / RUN_ID / "test.json", TEST_REPORT_SHA256)
    training = {}
    for method, run in lock["entity_model_runs"].items():
        try:
            training[method] = _training(storage, method, run, lock)
        except ARTIFACT_ERRORS as error:
            logging.getLogger(__name__).warning("实验训练记录不可用 %s %s", method, type(error).__name__)
    return {
        "run_id": RUN_ID, "code_commit": lock["code_commit"],
        "dataset_version": report["data"]["version"], "split": report["data"]["split"],
        "dataset_sha256": lock["fingerprints"]["corpus"]["manifest.json"],
        "lock_sha256": LOCK_SHA256, "report_sha256": TEST_REPORT_SHA256, "environment": report["environment"],
        "selected_model": report["selected_entity_model"], "clause_recall": report["clauses"]["overall"]["recall"],
        "entity_methods": report["entity_methods"], "training": training,
    }


class ArenaInput(BaseModel):
    text: str = Field(min_length=1, max_length=512)

    @field_validator("text")
    @classmethod
    def visible_text(cls, text):
        if not text.strip() or any(0xD800 <= ord(char) <= 0xDFFF for char in text):
            raise ValueError("请输入可比较的原文")
        return text


def lab_router(storage: Path) -> APIRouter:
    router = APIRouter(prefix="/api/lab")
    arena_slot = Lock()

    @lru_cache(maxsize=1)
    def experiment():
        return _experiment(storage, read_runtime_lock(storage))

    @lru_cache(maxsize=1)
    def dataset():
        return _dataset(storage, read_runtime_lock(storage))

    @lru_cache(maxsize=len(METHODS))
    def predictor(method):
        loaded = load_locked_entity(storage, method)
        if method != "rules":
            mark_model_loaded(method)
        return loaded

    @router.get("/experiment")
    def get_experiment():
        try:
            return experiment()
        except ARTIFACT_ERRORS as error:
            logging.getLogger(__name__).warning("锁定实验不可用 %s", type(error).__name__)
            raise failure(503, "锁定实验产物缺失或校验失败。请检查本机实验归档后重试。") from None

    @router.get("/dataset")
    def get_dataset():
        try:
            return dataset()
        except ARTIFACT_ERRORS as error:
            logging.getLogger(__name__).warning("冻结语料不可用 %s", type(error).__name__)
            raise failure(503, "冻结语料缺失或校验失败。请检查本机数据集后重试。") from None

    @router.post("/arena")
    def compare(request: ArenaInput):
        if not arena_slot.acquire(blocking=False):
            raise failure(409, "正在对比另一段原文，请稍后重试。")
        try:
            methods = {}
            for method in METHODS:
                try:
                    predict, provenance = predictor(method)
                    start = perf_counter()
                    entities = predict(request.text)
                    methods[method] = {
                        "entities": entities, "ms": (perf_counter() - start) * 1000, "provenance": provenance,
                    }
                except (RuntimeError, *ARTIFACT_ERRORS) as error:
                    logging.getLogger(__name__).warning("竞技场推理不可用 %s %s", method, type(error).__name__)
                    methods[method] = {"error": "本机模型不可用，请检查锁定权重后重试。"}
            return {"text": request.text, "methods": methods}
        finally:
            arena_slot.release()

    return router
