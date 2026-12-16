"""排序融合与检索指标。"""


def rrf_fuse(rankings: list[list[str]], *, k: int = 60, limit: int | None = None):
    """按 Reciprocal Rank Fusion 融合多路有序 ID 列表。

    返回按融合得分降序、同分按标识字典序排列的
    ``(item_id, score, ranks)`` 列表，``ranks`` 对应每一路的名次或 None。
    """
    scores: dict[str, float] = {}
    ranks: dict[str, list[int | None]] = {}
    for position, ranking in enumerate(rankings):
        seen = set()
        for rank, item_id in enumerate(ranking, start=1):
            if item_id in seen:
                continue
            seen.add(item_id)
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank)
            row = ranks.setdefault(item_id, [None] * len(rankings))
            row[position] = rank
    ordered = sorted(scores, key=lambda item_id: (-scores[item_id], item_id))
    if limit is not None:
        ordered = ordered[:limit]
    return [(item_id, scores[item_id], tuple(ranks[item_id])) for item_id in ordered]


def retrieval_metrics(ranked_ids: list[str], relevant_ids: list[str], *,
                      recall_at: int = 5, mrr_cutoff: int = 10) -> dict[str, float]:
    """Recall@k 与截断 MRR；无相关标注时视为调用方错误。"""
    relevant = set(relevant_ids)
    if not relevant:
        raise ValueError("相关性标注不能为空")
    top = list(dict.fromkeys(ranked_ids))[:recall_at]
    recall = len(set(top) & relevant) / len(relevant)
    window = list(dict.fromkeys(ranked_ids))[:mrr_cutoff]
    reciprocal = 0.0
    for index, item_id in enumerate(window, start=1):
        if item_id in relevant:
            reciprocal = 1.0 / index
            break
    return {"recall_at_5": recall, "mrr": reciprocal}
