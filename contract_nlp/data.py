"""冻结划分、字符窗口和严格实体跨度指标。"""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from contract_corpus.annotation import ENTITY_LABELS, SPLITS, validate_documents

BIO_LABELS = ("O", *(f"{prefix}-{label}" for label in ENTITY_LABELS for prefix in ("B", "I")))
TAG_IDS = {tag: index for index, tag in enumerate(BIO_LABELS)}


def sha256(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def load_splits(dataset, splits=("train", "validation")):
    dataset = Path(dataset)
    if not splits or not set(splits) <= set(SPLITS):
        raise ValueError("缺少或包含未知划分")
    manifest = json.loads((dataset / "manifest.json").read_bytes())
    if (
        manifest["schema_version"] != "1"
        or manifest["entity_labels"] != list(ENTITY_LABELS)
        or manifest["offset_unit"] != "unicode_codepoint"
    ):
        raise ValueError("冻结语料标签或字符偏移不匹配")
    for filename in ("documents.jsonl", "splits.json"):
        if sha256(dataset / filename) != manifest["files"][filename]:
            raise ValueError(f"冻结语料哈希不匹配：{filename}")
    groups = json.loads((dataset / "splits.json").read_bytes())
    selected = {split: [] for split in splits}
    with (dataset / "documents.jsonl").open(encoding="utf-8") as source:
        for line in source:
            # 冻结语料以固定键序紧凑保存。先读取划分元数据，只解析所需划分。
            split_field = line.rpartition(',"split":')[2].partition(',"text":')[0]
            if split_field not in {'"train"', '"validation"', '"test"'}:
                raise ValueError("冻结语料缺少划分元数据")
            split = split_field[1:-1]
            if split in selected:
                document = json.loads(line)
                if document["split"] != split:
                    raise ValueError("冻结语料划分元数据不一致")
                selected[split].append(document)
    for documents in selected.values():
        if not documents:
            raise ValueError("所选划分无合同")
        validate_documents(documents, groups)
    return manifest, selected


@dataclass(frozen=True)
class Window:
    text: str
    start: int
    bio: list[str] | None

    @property
    def end(self):
        return self.start + len(self.text)


def windows(text, size, overlap, bio=None):
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("窗口与重叠长度无效")
    if bio is not None and len(text) != len(bio):
        raise ValueError("字符数量与 BIO 序列长度不符")
    for start in range(0, len(text), size - overlap):
        end = min(start + size, len(text))
        local = list(bio[start:end]) if bio is not None else None
        if local and local[0].startswith("I-"):
            local[0] = f"B-{local[0][2:]}"
        yield Window(text[start:end], start, local)
        if end == len(text):
            break


def center_slices(windows):
    """以重叠区中点归属字符，按原文顺序产出窗口内下标。"""
    windows = iter(windows)
    current = next(windows, None)
    if current is None:
        return
    left = 0
    for following in windows:
        boundary = (current.end + following.start) // 2
        yield current, left, boundary - current.start
        left = boundary - following.start
        current = following
    yield current, left, len(current.text)


def decode_spans(text, tags, offset=0):
    if len(text) != len(tags):
        raise ValueError("字符数量与预测标签数不符")
    result = []
    start = 0
    current = None
    for index, tag in enumerate((*tags, "O")):
        prefix, _, label = tag.partition("-")
        if prefix == "I" and current == label:
            continue
        if current is not None:
            result.append({
                "label": current, "start": offset + start, "end": offset + index,
                "text": text[start:index],
            })
        start = index
        current = label if prefix in ("B", "I") else None
    return result


def metrics(pairs):
    tp = gold_count = predicted_count = 0
    for gold, predicted in pairs:
        gold_keys = {(span["start"], span["end"], span["label"]) for span in gold}
        predicted_keys = {(span["start"], span["end"], span["label"]) for span in predicted}
        tp += len(gold_keys & predicted_keys)
        gold_count += len(gold_keys)
        predicted_count += len(predicted_keys)
    return {
        "entity_tp": tp, "entity_gold": gold_count, "entity_predicted": predicted_count,
        "entity_precision": tp / predicted_count if predicted_count else 0.0,
        "entity_recall": tp / gold_count if gold_count else 0.0,
        "entity_f1": 2 * tp / (gold_count + predicted_count) if gold_count + predicted_count else 0.0,
    }
