"""固定 MacBERT 编码器的条款向量、七个轻量二分类头与开发特征缓存。"""

from hashlib import sha256 as hash_bytes
import json
from math import isfinite
from pathlib import Path
import tempfile
from string import hexdigits

import numpy as np
import torch
from transformers import BertModel, BertTokenizerFast

from contract_corpus.annotation import CLAUSE_LABELS

from .data import sha256

KIND = "macbert-linear"
MODEL_VERSION = 1
POOLING = "mean-l2"
MAX_LENGTH = 512
DEFAULT_C = 3.0
DEFAULT_POS_WEIGHT = 6.0
DEFAULT_MAX_ITER = 3000


def _text_digest(text):
    return hash_bytes(text.encode("utf-8")).hexdigest()


def encoder_file_hashes(encoder_dir):
    encoder_dir = Path(encoder_dir)
    hashes = {path.name: sha256(path) for path in sorted(encoder_dir.iterdir()) if path.is_file()}
    if not hashes:
        raise ValueError(f"编码器目录为空：{encoder_dir}")
    return hashes


PREPROCESSING_TAG = f"{POOLING}-max{MAX_LENGTH}"


def feature_cache_directory(storage, encoder_revision):
    return Path(storage) / "cache" / "clause-features" / encoder_revision / PREPROCESSING_TAG


def feature_cache_path(storage, encoder_revision, text):
    return feature_cache_directory(storage, encoder_revision) / f"{_text_digest(text)}.npy"


def _cache_file(cache_dir, text):
    return Path(cache_dir) / f"{_text_digest(text)}.npy"


def load_encoder(encoder_dir, device="cpu"):
    encoder_dir = Path(encoder_dir)
    tokenizer = BertTokenizerFast.from_pretrained(encoder_dir, local_files_only=True)
    model = BertModel.from_pretrained(encoder_dir, local_files_only=True, add_pooling_layer=False)
    return tokenizer, model.to(torch.device(device)).eval()


@torch.inference_mode()
def _encode_batch(texts, tokenizer, model, device, max_length=MAX_LENGTH):
    encoded = tokenizer(
        texts, padding=True, truncation=True, max_length=max_length, return_tensors="pt",
    )
    encoded = {name: value.to(device) for name, value in encoded.items()}
    hidden = model(**encoded).last_hidden_state.to(torch.float32)
    mask = encoded["attention_mask"].unsqueeze(-1).to(torch.float32)
    pooled = (hidden * mask).sum(dim=1) / mask.sum(dim=1)
    pooled = torch.nn.functional.normalize(pooled, p=2, dim=1)
    return pooled.cpu().numpy().astype(np.float32)


def extract_clause_features(texts, encoder_dir, encoder_revision, device="cpu", batch_size=32,
                            cache_dir=None, encoder=None):
    """提取均值池化并 L2 归一化的条款向量；开发缓存按编码器版本和文本摘要区分。"""
    texts = list(texts)
    unique = list(dict.fromkeys(texts))
    cache_dir = Path(cache_dir) if cache_dir is not None else None
    vectors = {}
    missing = []
    if cache_dir is not None:
        for text in unique:
            path = _cache_file(cache_dir, text)
            if path.exists():
                values = np.load(path)
                if values.ndim != 1 or not np.isfinite(values).all():
                    raise ValueError(f"开发特征缓存无效：{path}")
                vectors[text] = values.astype(np.float32)
            else:
                missing.append(text)
    else:
        missing = unique
    if missing:
        loaded_inside = encoder is None
        if loaded_inside:
            tokenizer, model = load_encoder(encoder_dir, device)
        else:
            tokenizer, model = encoder
        if cache_dir is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)
        for start in range(0, len(missing), batch_size):
            batch = missing[start:start + batch_size]
            encoded = _encode_batch(batch, tokenizer, model, device)
            for text, vector in zip(batch, encoded, strict=True):
                vectors[text] = vector
                if cache_dir is not None:
                    target = _cache_file(cache_dir, text)
                    with tempfile.NamedTemporaryFile(dir=cache_dir, suffix=".tmp", delete=False) as handle:
                        temporary = Path(handle.name)
                        np.save(handle, vector)
                    try:
                        temporary.replace(target)
                    except OSError:
                        temporary.unlink(missing_ok=True)
                        raise
        if loaded_inside:
            del model
    if not vectors:
        return np.zeros((0, 0), dtype=np.float32)
    dimension = len(next(iter(vectors.values())))
    if any(len(vector) != dimension for vector in vectors.values()):
        raise ValueError("条款特征维度不一致")
    return np.stack([vectors[text] for text in texts])


def validate_clause_model_state(state):
    if not isinstance(state, dict) or state.get("kind") != KIND or state.get("version") != MODEL_VERSION:
        raise ValueError("条款模型类型或版本不匹配")
    if state.get("labels") != list(CLAUSE_LABELS):
        raise ValueError("条款模型标签顺序不匹配")
    revision = state.get("encoder_revision")
    checksums = state.get("encoder_sha256")
    if (not isinstance(revision, str) or not revision.strip() or not isinstance(checksums, dict)
            or not checksums or any(not isinstance(digest, str) or len(digest) != 64
                                    or set(digest) - set(hexdigits) for digest in checksums.values())):
        raise ValueError("条款模型缺少编码器版本或文件校验值")
    preprocessing = state.get("preprocessing")
    if (not isinstance(preprocessing, dict) or preprocessing.get("pooling") != POOLING
            or preprocessing.get("max_length") != MAX_LENGTH
            or preprocessing.get("truncation") is not True):
        raise ValueError("条款模型预处理参数不匹配")
    threshold = state.get("threshold")
    if type(threshold) not in (int, float) or not isfinite(threshold) or not 0 < threshold < 1:
        raise ValueError("条款模型阈值无效")
    mean = np.asarray(state.get("scaler_mean"), dtype=float)
    scale = np.asarray(state.get("scaler_scale"), dtype=float)
    coefficients = np.asarray(state.get("coefficients"), dtype=float)
    intercepts = np.asarray(state.get("intercepts"), dtype=float)
    dimension = coefficients.shape[1] if coefficients.ndim == 2 else -1
    if (mean.shape != (dimension,) or scale.shape != (dimension,)
            or coefficients.shape != (len(CLAUSE_LABELS), dimension)
            or intercepts.shape != (len(CLAUSE_LABELS),)
            or not all(np.isfinite(values).all() for values in (mean, scale, coefficients, intercepts))
            or not (scale > 0).all()):
        raise ValueError("条款模型线性头参数不匹配")


def linear_probabilities(state, features):
    validate_clause_model_state(state)
    features = np.asarray(features, dtype=float)
    if features.ndim != 2 or features.shape[1] != len(state["scaler_mean"]):
        raise ValueError("条款特征维度与模型不符")
    mean = np.asarray(state["scaler_mean"], dtype=float)
    scale = np.asarray(state["scaler_scale"], dtype=float)
    coefficients = np.asarray(state["coefficients"], dtype=float)
    intercepts = np.asarray(state["intercepts"], dtype=float)
    normalized = (features - mean) / scale
    logits = normalized @ coefficients.T + intercepts
    return 1.0 / (1.0 + np.exp(-logits))


class MacBertClauseClassifier:
    """用固定编码器特征和七个独立逻辑回归头预测七类条款概率。"""

    def __init__(self, state, encoder_dir, device="cpu", cache_dir=None):
        validate_clause_model_state(state)
        self.state = state
        self.encoder_revision = state["encoder_revision"]
        self.encoder_dir = Path(encoder_dir)
        if encoder_file_hashes(self.encoder_dir) != state["encoder_sha256"]:
            raise ValueError("条款模型编码器文件与锁定摘要不符")
        self.device = str(device)
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.tokenizer, self.model = load_encoder(self.encoder_dir, self.device)
        self.threshold = float(state["threshold"])

    def predict_proba(self, rows):
        rows = list(rows)
        if not rows:
            return np.zeros((0, len(CLAUSE_LABELS)), dtype=float)
        features = extract_clause_features(
            rows, self.encoder_dir, self.encoder_revision, device=self.device,
            cache_dir=self.cache_dir, encoder=(self.tokenizer, self.model),
        )
        return linear_probabilities(self.state, features)


def train_macbert_clause_model(documents, encoder_dir, encoder_revision, seed, device="cpu",
                               batch_size=32, threshold=0.5, cache_dir=None, encoder_sha256=None):
    """仅用给定开发划分的标准条款拟合标准化和七个独立二分类头。"""
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    clauses = [clause for document in documents for clause in document["clauses"]]
    if not clauses:
        raise ValueError("缺少训练条款")
    texts = [clause["text"] for clause in clauses]
    targets = np.asarray([
        [int(label in clause["labels"]) for label in CLAUSE_LABELS] for clause in clauses
    ], dtype=int)
    features = extract_clause_features(
        texts, encoder_dir, encoder_revision, device=device, batch_size=batch_size,
        cache_dir=cache_dir,
    ).astype(float)
    scaler = StandardScaler().fit(features)
    scale = np.where(scaler.scale_ == 0, 1.0, scaler.scale_)
    normalized = (features - scaler.mean_) / scale
    coefficients, intercepts = [], []
    for index in range(len(CLAUSE_LABELS)):
        target = targets[:, index]
        if target.min() == target.max():
            raise ValueError(f"训练划分缺少类别正负样本：{CLAUSE_LABELS[index]}")
        model = LogisticRegression(
            C=DEFAULT_C, random_state=seed, max_iter=DEFAULT_MAX_ITER,
            class_weight={0: 1.0, 1: DEFAULT_POS_WEIGHT},
        )
        model.fit(normalized, target)
        coefficients.append(model.coef_[0].tolist())
        intercepts.append(float(model.intercept_[0]))
    state = {
        "kind": KIND, "version": MODEL_VERSION, "labels": list(CLAUSE_LABELS),
        "encoder_revision": encoder_revision,
        "encoder_sha256": encoder_sha256 if encoder_sha256 is not None else encoder_file_hashes(encoder_dir),
        "preprocessing": {
            "pooling": POOLING, "max_length": MAX_LENGTH, "truncation": True,
        },
        "threshold": threshold,
        "scaler_mean": scaler.mean_.tolist(), "scaler_scale": scale.tolist(),
        "coefficients": coefficients, "intercepts": intercepts,
        "head": {
            "type": "logistic", "C": DEFAULT_C, "pos_weight": DEFAULT_POS_WEIGHT,
            "max_iter": DEFAULT_MAX_ITER, "seed": seed,
        },
        "training": {
            "documents": len(documents), "clauses": len(clauses),
            "categories": {label: int(targets[:, index].sum()) for index, label in enumerate(CLAUSE_LABELS)},
        },
    }
    validate_clause_model_state(state)
    return state


def save_clause_model(path, state):
    path = Path(path)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_clause_model(path):
    state = json.loads(Path(path).read_bytes())
    validate_clause_model_state(state)
    return state
