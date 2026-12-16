"""加载已校验的知识版本并执行 BM25、向量与 RRF 混合检索。"""
from pathlib import Path
from threading import Lock

from . import DEFAULT_VERSION
from .corpus import CATEGORIES, CONTRACT_TYPES
from .errors import ItemNotFoundError, ModelInvalidError
from .model import load_embedder
from .ranking import rrf_fuse
from .store import VerifiedVersion, verify_version
from .text import tokenize

MODES = ("keyword", "vector", "hybrid")


class KnowledgeSearcher:
    def __init__(self, verified: VerifiedVersion, *, embedder=None):
        self.verified = verified
        self.items = list(verified.items)
        self.by_id = {item["id"]: item for item in self.items}
        self.tokens = [list(row) for row in verified.tokens]
        self.manifest = verified.index_manifest
        self.knowledge_manifest = verified.knowledge_manifest
        self._embedder = embedder
        self._bm25 = None
        self._faiss = None
        self._lock = Lock()

    def _matches(self, item: dict, category: str | None, contract_type: str | None) -> bool:
        if category is not None and item["category"] != category:
            return False
        if contract_type is not None:
            types = item["contract_types"]
            if contract_type == "common":
                return "common" in types
            return contract_type in types or "common" in types
        return True

    def _filtered(self, category: str | None, contract_type: str | None) -> list[dict]:
        if category is not None and category not in CATEGORIES:
            raise ValueError("未知知识分类")
        if contract_type is not None and contract_type not in CONTRACT_TYPES:
            raise ValueError("未知合同类型")
        return [item for item in self.items if self._matches(item, category, contract_type)]

    def _get_embedder(self):
        if self._embedder is None:
            self._embedder = load_embedder(self.verified.storage, self.manifest["model"])
        return self._embedder

    def _keyword_ranking(self, query: str, allowed_ids: set[str]) -> list[tuple[str, float]]:
        import numpy as np
        from rank_bm25 import BM25Okapi

        if self._bm25 is None:
            params = self.manifest["bm25"]
            self._bm25 = BM25Okapi(self.tokens, k1=float(params["k1"]), b=float(params["b"]))
        query_tokens = tokenize(query)
        if not query_tokens:
            return []
        scores = np.asarray(self._bm25.get_scores(query_tokens), dtype="float64")
        rows = []
        for item, score in zip(self.items, scores):
            value = float(score)
            if item["id"] in allowed_ids and value > 0 and value == value:
                rows.append((item["id"], value))
        rows.sort(key=lambda row: (-row[1], row[0]))
        return rows

    def _vector_ranking(self, query: str, allowed_ids: set[str]) -> list[tuple[str, float]]:
        import faiss
        import numpy as np

        if self._faiss is None:
            try:
                index = faiss.read_index(str(self.verified.index_dir / "vectors.faiss"))
            except Exception:
                raise ModelInvalidError("知识库向量索引无法加载，请重新构建索引后重试。") from None
            if index.ntotal != len(self.items) or index.d != self.manifest["dimension"]:
                raise ModelInvalidError("知识库向量索引维度或条目数量不匹配，请重新构建索引。")
            self._faiss = index
        embedder = self._get_embedder()
        raw = embedder.encode([query])
        vectors = np.asarray(raw, dtype="float32")
        if vectors.ndim != 2 or vectors.shape[0] != 1 or vectors.shape[1] != self.manifest["dimension"]:
            raise ModelInvalidError("知识库查询向量维度与索引不一致，请检查向量模型版本。")
        vector = vectors[0]
        norm = float(np.linalg.norm(vector))
        if not np.isfinite(vector).all() or norm == 0.0:
            raise ModelInvalidError("知识库查询向量无效，请检查向量模型输出。")
        vector = vector / norm
        scores, indices = self._faiss.search(np.ascontiguousarray(vector.reshape(1, -1)), len(self.items))
        rows = []
        for score, index in zip(scores[0], indices[0]):
            if index < 0 or index >= len(self.items):
                continue
            item = self.items[int(index)]
            value = float(score)
            if item["id"] in allowed_ids and value == value:
                rows.append((item["id"], value))
        rows.sort(key=lambda row: (-row[1], row[0]))
        return rows

    def _result(self, item: dict, *, rank: int, score: float, keyword_rank: int | None,
                vector_rank: int | None, matched_by: list[str]) -> dict:
        result = {
            key: value for key, value in item.items()
        }
        result["source"] = dict(item["source"])
        result.update({
            "rank": rank,
            "score": round(float(score), 8),
            "keyword_rank": keyword_rank,
            "vector_rank": vector_rank,
            "matched_by": matched_by,
        })
        return result

    def search(self, query: str, *, mode: str = "hybrid", category: str | None = None,
               contract_type: str | None = None, limit: int = 10) -> list[dict]:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("检索词不能为空")
        if mode not in MODES:
            raise ValueError("检索模式必须为 keyword、vector 或 hybrid")
        if not isinstance(limit, int) or limit <= 0:
            raise ValueError("返回数量必须为正整数")
        with self._lock:
            return self._search_locked(query.strip(), mode, category, contract_type, limit)

    def _search_locked(self, query: str, mode: str, category: str | None,
                       contract_type: str | None, limit: int) -> list[dict]:
        candidates = self._filtered(category, contract_type)
        allowed_ids = {item["id"] for item in candidates}
        if not allowed_ids:
            return []
        if mode == "keyword":
            ranking = self._keyword_ranking(query, allowed_ids)
            return [
                self._result(self.by_id[item_id], rank=rank, score=score,
                             keyword_rank=rank, vector_rank=None, matched_by=["keyword"])
                for rank, (item_id, score) in enumerate(ranking[:limit], start=1)
            ]
        if mode == "vector":
            ranking = self._vector_ranking(query, allowed_ids)
            return [
                self._result(self.by_id[item_id], rank=rank, score=score,
                             keyword_rank=None, vector_rank=rank, matched_by=["vector"])
                for rank, (item_id, score) in enumerate(ranking[:limit], start=1)
            ]
        keyword_rows = self._keyword_ranking(query, allowed_ids)
        vector_rows = self._vector_ranking(query, allowed_ids)
        fused = rrf_fuse(
            [[item_id for item_id, _ in keyword_rows], [item_id for item_id, _ in vector_rows]],
            k=int(self.manifest["rrf"]["k"]), limit=limit,
        )
        results = []
        for rank, (item_id, score, ranks) in enumerate(fused, start=1):
            keyword_rank, vector_rank = ranks
            matched = []
            if keyword_rank is not None:
                matched.append("keyword")
            if vector_rank is not None:
                matched.append("vector")
            results.append(self._result(
                self.by_id[item_id], rank=rank, score=score, keyword_rank=keyword_rank,
                vector_rank=vector_rank, matched_by=matched,
            ))
        return results

    def list_items(self, *, category: str | None = None, contract_type: str | None = None) -> list[dict]:
        results = []
        for item in self._filtered(category, contract_type):
            row = {key: value for key, value in item.items()}
            row["source"] = dict(item["source"])
            results.append(row)
        return results

    def get_item(self, item_id: str) -> dict:
        item = self.by_id.get(item_id)
        if item is None:
            raise ItemNotFoundError()
        row = {key: value for key, value in item.items()}
        row["source"] = dict(item["source"])
        row["source_verified"] = True
        return row


def load_searcher(storage_root: Path, version: str = DEFAULT_VERSION, *, embedder=None) -> KnowledgeSearcher:
    verified = verify_version(storage_root, version)
    return KnowledgeSearcher(verified, embedder=embedder)
