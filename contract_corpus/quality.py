"""生成统计并检查跨集合重复。"""

from collections import Counter
from itertools import combinations
import re
import unicodedata

from .annotation import CLAUSE_LABELS, ENTITY_LABELS, SPLITS


def normalized(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"\d+", "0", text)
    return "".join(char for char in text if char.isalnum())


def clause_key(clause):
    text = clause["text"]
    offset = clause["start"]
    for entity in reversed(clause["entities"]):
        left, right = entity["start"] - offset, entity["end"] - offset
        text = text[:left] + f" {entity['label']} " + text[right:]
    return normalized(text)


def near_duplicates(documents, level):
    buckets = {split: {} for split in SPLITS}
    for doc in documents:
        if level == "document":
            units = [(doc["id"], normalized(doc["text"]))]
        else:
            units = [(clause["id"], clause_key(clause)) for clause in doc["clauses"]]
        for identifier, key in units:
            if key:
                buckets[doc["split"]].setdefault(key, []).append(identifier)

    grams = {
        key: {key[i:i + 3] for i in range(len(key) - 2)}
        for bucket in buckets.values() for key in bucket
    }
    candidates, comparisons = [], 0
    for first, second in combinations(SPLITS, 2):
        for left, left_ids in buckets[first].items():
            for right, right_ids in buckets[second].items():
                comparisons += 1
                if left == right:
                    score = 1
                elif min(len(left), len(right)) >= 12:
                    common = len(grams[left] & grams[right])
                    union = len(grams[left]) + len(grams[right]) - common
                    if common * 100 < 85 * union:
                        continue
                    score = common / union
                else:
                    continue
                candidates.append({
                    "left_split": first, "right_split": second,
                    "left_ids": left_ids, "right_ids": right_ids, "similarity": round(score, 4),
                })
    return {"unique_key_comparisons": comparisons, "candidates": candidates}


def report(documents, groups):
    stats = {}
    for split in SPLITS:
        subset = [doc for doc in documents if doc["split"] == split]
        clauses = [clause for doc in subset for clause in doc["clauses"]]
        stats[split] = {
            "documents": len(subset), "clauses": len(clauses),
            "contract_types": dict(Counter(doc["kind"] for doc in subset)),
            "origins": dict(Counter(groups[doc["source"]]["method"] for doc in subset)),
        }
        entities = Counter(entity["label"] for clause in clauses for entity in clause["entities"])
        labels = Counter(label for clause in clauses for label in clause["labels"])
        stats[split]["entity_counts"] = {label: entities[label] for label in ENTITY_LABELS}
        stats[split]["clause_label_counts"] = {label: labels[label] for label in CLAUSE_LABELS}
        stats[split]["multilabel_clauses"] = sum(len(clause["labels"]) > 1 for clause in clauses)
    return {
        "splits": stats,
        "review": {
            "program_validated_documents": len(documents),
            "model_reviewed_documents": 0, "human_reviewed_documents": 0,
            "human_verified_test_documents": 0,
            "annotation_origins": {
                "official": "代理选段与条款类别配置，程序对角色和明确比例生成实体",
                "synthetic": "代理编写仿真模板和类别，程序从字段位置生成实体",
            },
        },
        "near_duplicates": {
            "method": "原文 NFKC、数字归一、去标点及空白；条款另遮盖实体；短文本查精确重复，长文本字符三元组 Jaccard ≥ 0.85",
            "document": near_duplicates(documents, "document"),
            "clause": near_duplicates(documents, "clause"),
        },
    }
