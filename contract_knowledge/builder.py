"""构建版本化知识库、BM25 参数、FAISS 向量索引与清单。"""
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
from time import perf_counter
from uuid import uuid4

from .corpus import CATEGORIES, collect_items, document_text, source_records
from .store import (
    INDEX_SCHEMA, KNOWLEDGE_SCHEMA, canonical_json_bytes, check_version_name, sha256_bytes,
)
from .text import tokenize

BM25_PARAMS = {"k1": 1.5, "b": 0.75}
RRF_K = 60


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def build_version(
    storage_root: Path,
    version: str,
    *,
    sources_dir: Path,
    repo_root: Path,
    embedder,
    model_info: dict,
    device: str = "cpu",
    batch_size: int = 16,
    created_at: str | None = None,
) -> dict:
    """构建新版本知识库与索引；目标目录已存在时拒绝覆盖。"""
    check_version_name(version)
    storage_root = Path(storage_root).resolve()
    knowledge_target = storage_root / "knowledge" / version
    index_target = storage_root / "indexes" / version
    if knowledge_target.exists() or index_target.exists():
        raise FileExistsError(f"版本目录已存在，拒绝覆盖：{version}")

    items, files = collect_items(Path(sources_dir), Path(repo_root))
    records = source_records(Path(sources_dir), files)
    search_texts = [document_text(item) for item in items]
    tokens = [tokenize(text) for text in search_texts]
    if any(not row for row in tokens):
        raise ValueError("存在无法分词的检索文本，请检查知识条目内容")
    created_at = created_at or _utc_now()
    started = perf_counter()
    token = uuid4().hex
    knowledge_tmp = storage_root / "knowledge" / f".tmp-{version}-{token}"
    index_tmp = storage_root / "indexes" / f".tmp-{version}-{token}"
    moved_knowledge = False
    try:
        items_payload = canonical_json_bytes({"schema": KNOWLEDGE_SCHEMA, "version": version, "items": items})
        files = dict(files)
        files["items.json"] = items_payload
        file_hashes = {}
        for relative, data in sorted(files.items()):
            _write_bytes(knowledge_tmp / relative, data)
            file_hashes[relative] = sha256_bytes(data)
        counts = {category: 0 for category in CATEGORIES}
        for item in items:
            counts[item["category"]] += 1
        knowledge_manifest = {
            "schema": KNOWLEDGE_SCHEMA,
            "kind": "contract_knowledge",
            "version": version,
            "created_at": created_at,
            "counts": counts | {"total": len(items)},
            "items_file": "items.json",
            "items_sha256": file_hashes["items.json"],
            "files": file_hashes,
            "sources": records,
            "source_versions": {record["id"]: record["version"] for record in records},
        }
        manifest_bytes = canonical_json_bytes(knowledge_manifest)
        _write_bytes(knowledge_tmp / "manifest.json", manifest_bytes)
        knowledge_manifest_sha256 = sha256_bytes(manifest_bytes)

        import faiss
        import numpy as np

        embed_started = perf_counter()
        vectors = embedder.encode(search_texts)
        embedding_seconds = perf_counter() - embed_started
        vectors = np.asarray(vectors, dtype="float32")
        if vectors.ndim != 2 or vectors.shape[0] != len(items) or vectors.shape[1] <= 0:
            raise ValueError("向量编码结果形状与知识条目数量不匹配")
        if not np.isfinite(vectors).all():
            raise ValueError("向量编码结果包含非有限值")
        norms = np.linalg.norm(vectors, axis=1)
        if not np.allclose(norms, 1.0, atol=1e-4):
            raise ValueError("向量编码结果必须经过 L2 归一化")
        dimension = int(vectors.shape[1])
        faiss_index = faiss.IndexFlatIP(dimension)
        faiss_index.add(np.ascontiguousarray(vectors, dtype="float32"))
        index_tmp.mkdir(parents=True, exist_ok=True)
        faiss.write_index(faiss_index, str(index_tmp / "vectors.faiss"))
        bm25_payload = canonical_json_bytes({
            "schema": INDEX_SCHEMA,
            "item_ids": [item["id"] for item in items],
            "tokens": tokens,
        })
        _write_bytes(index_tmp / "bm25.json", bm25_payload)
        index_files = {
            "bm25.json": sha256_bytes(bm25_payload),
            "vectors.faiss": sha256_bytes((index_tmp / "vectors.faiss").read_bytes()),
        }
        total_seconds = perf_counter() - started
        index_manifest = {
            "schema": INDEX_SCHEMA,
            "kind": "contract_knowledge_index",
            "version": version,
            "knowledge_version": version,
            "knowledge_manifest_sha256": knowledge_manifest_sha256,
            "items_sha256": file_hashes["items.json"],
            "item_count": len(items),
            "dimension": dimension,
            "created_at": created_at,
            "model": model_info,
            "bm25": {"tokenizer": "jieba-0.42.1-punctuation-filtered", **BM25_PARAMS},
            "rrf": {"k": RRF_K},
            "search": {
                "default_limit": 10, "max_limit": 20,
                "vector_metric": "inner_product", "index_type": "IndexFlatIP",
                "normalize_embeddings": True,
            },
            "build": {
                "device": device,
                "batch_size": int(batch_size),
                "embedding_seconds": round(embedding_seconds, 3),
                "total_seconds": round(total_seconds, 3),
            },
            "files": index_files,
        }
        index_manifest_bytes = canonical_json_bytes(index_manifest)
        _write_bytes(index_tmp / "manifest.json", index_manifest_bytes)

        if knowledge_target.exists() or index_target.exists():
            raise FileExistsError(f"版本目录已存在，拒绝覆盖：{version}")
        os.replace(knowledge_tmp, knowledge_target)
        moved_knowledge = True
        os.replace(index_tmp, index_target)
        return {
            "version": version,
            "items": len(items),
            "counts": counts,
            "dimension": dimension,
            "knowledge_dir": str(knowledge_target),
            "index_dir": str(index_target),
            "knowledge_manifest_sha256": knowledge_manifest_sha256,
            "index_manifest_sha256": sha256_bytes(index_manifest_bytes),
            "items_sha256": file_hashes["items.json"],
            "files": index_files | {"items.json": file_hashes["items.json"]},
            "embedding_seconds": round(embedding_seconds, 3),
            "total_seconds": round(total_seconds, 3),
        }
    except Exception:
        if knowledge_tmp.exists():
            shutil.rmtree(knowledge_tmp, ignore_errors=True)
        if index_tmp.exists():
            shutil.rmtree(index_tmp, ignore_errors=True)
        if moved_knowledge and knowledge_target.exists() and not index_target.exists():
            shutil.rmtree(knowledge_target, ignore_errors=True)
        raise
