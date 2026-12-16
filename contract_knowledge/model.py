"""本地 BGE 中文向量模型加载、摘要校验与归一化编码。"""
from hashlib import sha256
import os
from pathlib import Path

from .errors import ModelInvalidError

BGE_MODEL_NAME = "BAAI/bge-small-zh-v1.5"
BGE_REVISION = "8399f11f8da998fe932df2684586c92024219d05"
BGE_CACHE_RELATIVE = f"cache/bge-small-zh-v1.5/{BGE_REVISION}"
BGE_FILE_SHA256 = {
    "config.json": "3853a7979202c348751b753e36f579c41d8da7d36af617d3d907e1fc9b441f2a",
    "model.safetensors": "354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026",
    "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
}
BGE_POOLING = "cls_l2"
BGE_MAX_LENGTH = 512
BGE_PREPROCESSING = "CLS token (last_hidden_state[:,0]) + L2 normalization; no query instruction"


def file_sha256(path: Path) -> str:
    return sha256(Path(path).read_bytes()).hexdigest()


def verify_model_files(model_dir: Path, files: dict[str, str]) -> None:
    model_dir = Path(model_dir)
    if not model_dir.is_dir():
        raise ModelInvalidError("知识库向量模型目录不存在，请检查本机模型缓存后重试。")
    for name, expected in files.items():
        path = model_dir / name
        try:
            actual = file_sha256(path)
        except OSError:
            raise ModelInvalidError(f"知识库向量模型缺少文件 {name}，请检查本机模型缓存后重试。") from None
        if actual != expected:
            raise ModelInvalidError(f"知识库向量模型文件 {name} 摘要不匹配，请核对固定版本模型文件。")


def pinned_bge_info(model_dir: Path, storage_root: Path) -> dict:
    model_dir = Path(model_dir).resolve()
    storage_root = Path(storage_root).resolve()
    verify_model_files(model_dir, BGE_FILE_SHA256)
    try:
        relative = model_dir.relative_to(storage_root).as_posix()
    except ValueError:
        relative = str(model_dir)
    return {
        "name": BGE_MODEL_NAME,
        "revision": BGE_REVISION,
        "relative_dir": relative,
        "files": dict(BGE_FILE_SHA256),
        "pooling": BGE_POOLING,
        "max_length": BGE_MAX_LENGTH,
        "preprocessing": BGE_PREPROCESSING,
    }


def model_dir_from_info(storage_root: Path, model_info: dict) -> Path:
    relative = Path(model_info["relative_dir"])
    return relative if relative.is_absolute() else Path(storage_root) / relative


class BertClsEmbedder:
    """离线 Transformers BERT 编码器；CLS 池化并做 L2 归一化。"""

    def __init__(self, model_dir: Path, files: dict[str, str], *, max_length: int = 512,
                 batch_size: int = 16, device: str = "cpu"):
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        verify_model_files(model_dir, files)
        import torch
        from transformers import AutoModel, AutoTokenizer

        self.torch = torch
        self.device = device
        self.max_length = int(max_length)
        self.batch_size = int(batch_size)
        self.tokenizer = AutoTokenizer.from_pretrained(str(model_dir), local_files_only=True)
        self.model = AutoModel.from_pretrained(str(model_dir), local_files_only=True)
        self.model.to(device)
        self.model.eval()

    def encode(self, texts: list[str]):
        import numpy as np

        outputs = []
        with self.torch.inference_mode():
            for start in range(0, len(texts), self.batch_size):
                batch = texts[start:start + self.batch_size]
                encoded = self.tokenizer(
                    batch, padding=True, truncation=True, max_length=self.max_length,
                    return_tensors="pt",
                )
                encoded = {key: value.to(self.device) for key, value in encoded.items()}
                hidden = self.model(**encoded).last_hidden_state[:, 0]
                vectors = self.torch.nn.functional.normalize(hidden.float(), p=2, dim=1)
                outputs.append(vectors.cpu().numpy().astype("float32"))
        if not outputs:
            return np.zeros((0, 0), dtype="float32")
        return np.concatenate(outputs, axis=0)


def load_embedder(storage_root: Path, model_info: dict):
    model_dir = model_dir_from_info(storage_root, model_info)
    return BertClsEmbedder(
        model_dir, model_info["files"],
        max_length=model_info.get("max_length", BGE_MAX_LENGTH),
        batch_size=int(model_info.get("batch_size", 16)),
        device=model_info.get("device", "cpu"),
    )


def bge_manifest_info(storage_root: Path, model_dir: Path, *, batch_size: int = 16, device: str = "cpu") -> dict:
    info = pinned_bge_info(model_dir, storage_root)
    info["batch_size"] = int(batch_size)
    info["device"] = device
    return info
