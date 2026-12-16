"""知识库测试共用的小型构建夹具与确定性向量。"""
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
VERSION = "zh-contract-knowledge-v1"


class HashingEmbedder:
    """测试用确定性词面哈希向量，输出已做 L2 归一化。"""

    def __init__(self, dimension=64):
        self.dimension = dimension

    def encode(self, texts):
        import hashlib
        import numpy as np
        from contract_knowledge.text import tokenize

        vectors = np.zeros((len(texts), self.dimension), dtype="float32")
        for row, text in enumerate(texts):
            for token in tokenize(text):
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                index = int.from_bytes(digest[:2], "big") % self.dimension
                vectors[row, index] += 1.0
            norm = float(np.linalg.norm(vectors[row]))
            if norm == 0:
                vectors[row, 0] = 1.0
            else:
                vectors[row] /= norm
        return vectors


def fake_model_info():
    return {
        "name": "test-hashing-embedder", "revision": "test-1",
        "relative_dir": "cache/test-hash", "files": {"weights.bin": "0" * 64},
        "pooling": "hash_l2", "max_length": 512, "preprocessing": "token hash + L2",
        "batch_size": 8, "device": "cpu",
    }


@pytest.fixture(scope="module")
def built_storage(tmp_path_factory):
    from contract_knowledge.builder import build_version

    storage = tmp_path_factory.mktemp("knowledge-storage")
    build_version(
        storage, VERSION, sources_dir=REPO / "knowledge_sources", repo_root=REPO,
        embedder=HashingEmbedder(), model_info=fake_model_info(),
        created_at="2026-12-16T00:00:00+00:00",
    )
    return storage


def make_tiny_bert(storage):
    """构造可离线保存与重载的极小 BERT 模型，用于真实 Transformers/FAISS 路径测试。"""
    import torch
    from transformers import BertConfig, BertModel, BertTokenizerFast

    from contract_knowledge.model import BertClsEmbedder

    texts = []
    for path in sorted((REPO / "knowledge_sources").rglob("*")):
        if path.is_file() and path.suffix in {".json", ".html"}:
            texts.append(path.read_text("utf-8", errors="ignore"))
    for path in (REPO / "docs/risk-rules.md", REPO / "backend/rule_catalog.py", REPO / "backend/rule_checks.py"):
        texts.append(path.read_text("utf-8"))
    texts.append("违约金 押金 付款期限 租赁 验收 解除 保密 争议解决 测试查询")
    chars = sorted({ch for ch in "".join(texts) if ch.isprintable() and not ch.isspace()})
    vocab = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", *chars]
    vocab_path = storage / "vocab.txt"
    vocab_path.write_text("\n".join(vocab) + "\n", encoding="utf-8")
    model_dir = storage / "cache" / "test-bert-tiny"
    model_dir.mkdir(parents=True, exist_ok=True)
    tokenizer = BertTokenizerFast(vocab_file=str(vocab_path), do_lower_case=True)
    tokenizer.save_pretrained(model_dir)
    torch.manual_seed(20261214)
    config = BertConfig(
        vocab_size=len(vocab), hidden_size=16, num_hidden_layers=1, num_attention_heads=2,
        intermediate_size=32, max_position_embeddings=512, type_vocab_size=2,
    )
    model = BertModel(config)
    model.eval()
    model.save_pretrained(model_dir, safe_serialization=True)
    from hashlib import sha256
    files = {name: sha256((model_dir / name).read_bytes()).hexdigest()
             for name in ("config.json", "model.safetensors", "tokenizer.json")}
    info = {
        "name": "test-tiny-bert", "revision": "tiny-1", "relative_dir": "cache/test-bert-tiny",
        "files": files, "pooling": "cls_l2", "max_length": 512,
        "preprocessing": "CLS + L2", "batch_size": 8, "device": "cpu",
    }
    embedder = BertClsEmbedder(model_dir, files, max_length=512, batch_size=8, device="cpu")
    return embedder, info
