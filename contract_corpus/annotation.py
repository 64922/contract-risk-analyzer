"""合同语料的原文映射和字符级 BIO 规范。"""


ENTITY_LABELS = ("PARTY", "AMOUNT", "DATE", "DURATION", "RATIO", "SUBJECT", "LOCATION")
CLAUSE_LABELS = ("PAYMENT", "PERFORMANCE", "ACCEPTANCE", "BREACH", "CONFIDENTIALITY", "TERMINATION", "DISPUTE")
KINDS = ("sales", "service", "lease")
SPLITS = ("train", "validation", "test")


def bio_tags(text, entities, offset):
    tags = ["O"] * len(text)
    previous_end = offset
    for entity in entities:
        label, start, end = (entity[key] for key in ("label", "start", "end"))
        if label not in ENTITY_LABELS or not offset <= start < end <= offset + len(text):
            raise ValueError("实体类别或原文边界无效")
        if start < previous_end:
            raise ValueError("实体重叠或顺序错误")
        if text[start - offset:end - offset] != entity["text"]:
            raise ValueError("实体原文映射不一致")
        tags[start - offset] = f"B-{label}"
        tags[start - offset + 1:end - offset] = [f"I-{label}"] * (end - start - 1)
        previous_end = end
    return tags


def make_clause(document_id, number, text, start, labels, spans):
    entities = [
        {"label": label, "start": start + left, "end": start + right, "text": text[left:right]}
        for label, left, right in sorted(spans, key=lambda span: span[1:])
    ]
    return {
        "id": f"{document_id}:{number:03}", "start": start, "end": start + len(text),
        "text": text, "labels": list(labels), "entities": entities, "bio": bio_tags(text, entities, start),
    }


def validate_documents(documents, groups):
    seen = set()
    for doc in documents:
        identifier, text = doc["id"], doc["text"]
        if identifier in seen or not isinstance(text, str) or not text or not doc["clauses"]:
            raise ValueError("文档重复或缺少原文与条款")
        seen.add(identifier)
        group = groups[doc["source"]]
        if any(doc[key] != group[key] for key in ("family", "kind", "split")):
            raise ValueError("文档和来源/模板家族划分不一致")
        previous_end = 0
        annotations_by_text = {}
        for number, clause in enumerate(doc["clauses"]):
            start, end = clause["start"], clause["end"]
            if (
                not previous_end <= start < end <= len(text)
                or clause["text"] != text[start:end]
                or clause["id"] != f"{identifier}:{number:03}"
            ):
                raise ValueError("分段边界或原文映射错误")
            labels = clause["labels"]
            if len(labels) != len(set(labels)) or not set(labels) <= set(CLAUSE_LABELS):
                raise ValueError("条款标签重复或类别无效")
            if clause["bio"] != bio_tags(clause["text"], clause["entities"], start):
                raise ValueError("BIO 序列与原文实体不一致")
            annotation = (sorted(labels), clause["bio"])
            if annotations_by_text.setdefault(clause["text"], annotation) != annotation:
                raise ValueError("同一文档的重复条款存在歧义标注")
            previous_end = end
