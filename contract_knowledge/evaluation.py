"""固定查询集与相关性标注上的三路检索离线评测。"""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter

from .corpus import CATEGORIES, CONTRACT_TYPES
from .ranking import retrieval_metrics
from .searcher import MODES, load_searcher

RECALL_AT = 5
MRR_CUTOFF = 10


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_queries(path: Path) -> dict:
    raw = Path(path).read_bytes()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("固定查询集文件格式无效") from None
    if not isinstance(payload, dict) or payload.get("schema") != 1 or not isinstance(payload.get("queries"), list):
        raise ValueError("固定查询集缺少 schema 或 queries")
    queries = []
    seen = set()
    for row in payload["queries"]:
        if not isinstance(row, dict):
            raise ValueError("固定查询集条目格式无效")
        query_id = row.get("id")
        text = row.get("query")
        category = row.get("category")
        contract_type = row.get("contract_type")
        relevant = row.get("relevant")
        if not isinstance(query_id, str) or not query_id.strip() or query_id in seen:
            raise ValueError("固定查询集编号缺失或重复")
        seen.add(query_id)
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"查询 {query_id} 检索词为空")
        if category not in (None, *CATEGORIES):
            raise ValueError(f"查询 {query_id} 知识分类无效")
        if contract_type not in (None, *CONTRACT_TYPES):
            raise ValueError(f"查询 {query_id} 合同类型无效")
        if (not isinstance(relevant, list) or not relevant
                or any(not isinstance(item_id, str) or not item_id for item_id in relevant)
                or len(set(relevant)) != len(relevant)):
            raise ValueError(f"查询 {query_id} 相关性标注必须为去重的非空条目列表")
        queries.append({
            "id": query_id, "query": text, "category": category,
            "contract_type": contract_type, "relevant": list(relevant),
        })
    if not queries:
        raise ValueError("固定查询集不能为空")
    digest = sha256(raw).hexdigest()
    return {"raw": raw, "sha256": digest, "version": payload.get("version"), "queries": queries}


def evaluate_version(
    storage_root: Path,
    version: str,
    queries_path: Path,
    *,
    output_path: Path | None = None,
    embedder=None,
    created_at: str | None = None,
) -> dict:
    storage_root = Path(storage_root)
    queries_doc = load_queries(Path(queries_path))
    queries = queries_doc["queries"]
    searcher = load_searcher(storage_root, version, embedder=embedder)
    known_ids = set(searcher.by_id)
    for row in queries:
        missing = [item_id for item_id in row["relevant"] if item_id not in known_ids]
        if missing:
            raise ValueError(f"查询 {row['id']} 的相关性标注引用了不存在的知识条目：{', '.join(missing)}")

    generated_at = created_at or _utc_now()
    started = perf_counter()
    per_query = []
    method_results = {}
    method_timing = {}
    for mode in MODES:
        mode_started = perf_counter()
        recalls = []
        reciprocal_ranks = []
        details = {}
        for row in queries:
            results = searcher.search(
                row["query"], mode=mode, category=row["category"],
                contract_type=row["contract_type"], limit=MRR_CUTOFF,
            )
            ranked_ids = [result["id"] for result in results]
            metrics = retrieval_metrics(
                ranked_ids, row["relevant"], recall_at=RECALL_AT, mrr_cutoff=MRR_CUTOFF,
            )
            recalls.append(metrics["recall_at_5"])
            reciprocal_ranks.append(metrics["mrr"])
            details[row["id"]] = {
                "top": ranked_ids,
                "recall_at_5": metrics["recall_at_5"],
                "mrr": metrics["mrr"],
            }
        method_results[mode] = {
            "recall_at_5": sum(recalls) / len(recalls),
            "mrr": sum(reciprocal_ranks) / len(reciprocal_ranks),
            "queries": len(queries),
            "recall_hits": sum(1 for value in recalls if value > 0),
        }
        method_timing[mode] = round((perf_counter() - mode_started) * 1000, 3)
        per_query.append({"method": mode, "details": details})
    total_ms = round((perf_counter() - started) * 1000, 3)
    report = {
        "schema": 1,
        "version": version,
        "generated_at": generated_at,
        "queries_version": queries_doc["version"],
        "queries_file_sha256": queries_doc["sha256"],
        "knowledge_manifest_sha256": searcher.verified.knowledge_manifest_sha256,
        "index_manifest_sha256": searcher.verified.index_manifest_sha256,
        "items": len(searcher.items),
        "metric_definition": {
            "recall_at_5": "每个查询的前 5 条结果中命中相关性标注条目数除以该查询标注条目总数，再对查询取宏平均。",
            "mrr": "首个相关性标注条目在完整检索排序前的倒数名次；仅在前 10 条内计算，未命中记 0，再对查询取宏平均。",
            "mrr_cutoff": MRR_CUTOFF,
            "aggregation": "macro_average_over_queries",
        },
        "method_parameters": {
            "bm25": searcher.manifest["bm25"],
            "vector": {
                "model": searcher.manifest["model"]["name"],
                "revision": searcher.manifest["model"]["revision"],
                "pooling": searcher.manifest["model"]["pooling"],
                "dimension": searcher.manifest["dimension"],
                "index": searcher.manifest["search"]["index_type"],
            },
            "hybrid": {"rrf_k": searcher.manifest["rrf"]["k"]},
        },
        "results": method_results,
        "timing_ms": {"methods": method_timing, "total": total_ms},
        "per_query": {
            row["id"]: {
                "query": row["query"],
                "category": row["category"],
                "contract_type": row["contract_type"],
                "relevant": row["relevant"],
                "methods": {
                    method["method"]: method["details"][row["id"]]
                    for method in per_query
                },
            } for row in queries
        },
    }
    destination = Path(output_path) if output_path is not None else storage_root / "knowledge" / version / "evaluation.json"
    if destination.exists():
        raise FileExistsError(f"评测报告已存在，拒绝覆盖：{destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with destination.open("xb") as handle:
            handle.write((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    except FileExistsError:
        raise FileExistsError(f"评测报告已存在，拒绝覆盖：{destination}") from None
    report["output"] = str(destination)
    return report
