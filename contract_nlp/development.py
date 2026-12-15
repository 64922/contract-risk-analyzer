"""只用训练和验证划分进行关键条款开发诊断与候选比较。"""

import argparse
from collections.abc import Mapping
from hashlib import sha256 as hash_bytes
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from contract_corpus.annotation import CLAUSE_LABELS, KINDS

from .__main__ import code_commit, common_arguments, save_json
from .clauses import (
    RECALL_FLOOR, ClauseClassifier, clause_labeler, identify_clauses, line_segments, train_clause_classifier,
)
from .data import load_splits, sha256

DEV_FOLDS = (
    ("F1", "lease-machinery"),
    ("F2", "lease-residential"),
    ("F3", "sales-equipment"),
    ("F4", "sales-farm"),
    ("F5", "service-maintenance"),
    ("F6", "service-software"),
)
DEV_PROTOCOL = "docs/implementation/batch03-recovery-dev.md"


def _canonical_digest(payload):
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hash_bytes(raw).hexdigest()


def _document_counts(documents):
    clauses = [clause for document in documents for clause in document["clauses"]]
    return {
        "documents": len(documents),
        "clauses": len(clauses),
        "labeled_clauses": sum(bool(clause["labels"]) for clause in clauses),
        "gold_pairs": sum(len(clause["labels"]) for clause in clauses),
        "by_contract_type": {
            kind: {
                "documents": sum(document["kind"] == kind for document in documents),
                "gold_pairs": sum(len(clause["labels"]) for document in documents
                                  if document["kind"] == kind for clause in document["clauses"]),
            }
            for kind in KINDS
        },
        "by_category": {
            label: sum(label in clause["labels"] for clause in clauses)
            for label in CLAUSE_LABELS
        },
    }


def build_development_manifest(dataset):
    """从冻结语料的训练和验证划分构建家族隔离折，不解析测试划分。"""
    dataset = Path(dataset)
    manifest, splits = load_splits(dataset, ("train", "validation"))
    if manifest["clause_labels"] != list(CLAUSE_LABELS):
        raise ValueError("语料关键条款标签不一致")
    groups = json.loads((dataset / "splits.json").read_bytes())
    all_documents = sorted(splits["train"] + splits["validation"], key=lambda document: document["id"])
    by_family = {}
    for document in all_documents:
        by_family.setdefault(document["family"], []).append(document)
    expected_families = {family for _, family in DEV_FOLDS}
    missing = expected_families - set(by_family)
    if missing:
        raise ValueError(f"开发折缺少家族：{sorted(missing)}")
    for family in expected_families:
        kinds = {document["kind"] for document in by_family[family]}
        splits_in_family = {document["split"] for document in by_family[family]}
        if len(kinds) != 1 or len(splits_in_family) != 1:
            raise ValueError(f"开发折家族元数据不一致：{family}")
    folds = []
    for fold_id, family in DEV_FOLDS:
        evaluation_documents = by_family[family]
        training_documents = [document for document in all_documents if document["family"] != family]
        training_families = sorted({document["family"] for document in training_documents})
        evaluation_families = sorted({document["family"] for document in evaluation_documents})
        if set(training_families) & set(evaluation_families):
            raise ValueError(f"开发折训练与评估家族交叉：{fold_id}")
        folds.append({
            "id": fold_id,
            "held_out_family": family,
            "held_out_kind": evaluation_documents[0]["kind"],
            "held_out_split": evaluation_documents[0]["split"],
            "training_families": training_families,
            "evaluation_families": evaluation_families,
            "training_document_ids": [document["id"] for document in training_documents],
            "evaluation_document_ids": [document["id"] for document in evaluation_documents],
            "training_counts": _document_counts(training_documents),
            "evaluation_counts": _document_counts(evaluation_documents),
        })
    control = {
        "id": "original-validation",
        "training_families": sorted({document["family"] for document in splits["train"]}),
        "evaluation_families": sorted({document["family"] for document in splits["validation"]}),
        "training_document_ids": [document["id"] for document in splits["train"]],
        "evaluation_document_ids": [document["id"] for document in splits["validation"]],
        "training_counts": _document_counts(splits["train"]),
        "evaluation_counts": _document_counts(splits["validation"]),
    }
    dev_manifest = {
        "protocol": DEV_PROTOCOL,
        "dataset_version": manifest["dataset_version"],
        "seed": manifest["seed"],
        "corpus_sha256": {
            name: sha256(dataset / name)
            for name in ("manifest.json", "documents.jsonl", "splits.json", "quality.json")
        },
        "label_order": list(CLAUSE_LABELS),
        "family_metadata": {
            family: {
                "split": groups[family].get("split"),
                "family": groups[family].get("family"),
                "kind": groups[family].get("kind"),
                "method": groups[family].get("method"),
                "source_version": groups[family].get("version"),
                "annotation_source": groups[family].get("annotation_source"),
                "documents": len(by_family[family]),
            }
            for family in sorted(by_family)
        },
        "folds": folds,
        "shared_validation_control": control,
    }
    dev_manifest["manifest_sha256"] = _canonical_digest(dev_manifest)
    return dev_manifest, manifest, splits, folds, control


def _evaluate_clause_documents(documents, labeler, gold_spans_only=False):
    """返回逐文档事件记录，严格匹配与 score_clauses 一致，并区分分段与分类状态。"""
    records = []
    if gold_spans_only:
        batches = [labeler([clause["text"] for clause in document["clauses"]]) for document in documents]
    else:
        batches = None
    for index, document in enumerate(documents):
        segments = line_segments(document["text"])
        segment_positions = {(start, end) for start, end, _ in segments}
        if gold_spans_only:
            labels_batch = batches[index]
            predicted = []
            for clause, labels in zip(document["clauses"], labels_batch, strict=True):
                names = [label for label in CLAUSE_LABELS if label in labels] if isinstance(labels, Mapping) else list(labels)
                if set(names) - set(CLAUSE_LABELS):
                    raise ValueError("包含未知条款类别")
                if names:
                    predicted.append({
                        "start": clause["start"], "end": clause["end"], "text": clause["text"],
                        "labels": names, "sources": labels if isinstance(labels, Mapping) else {},
                    })
            used_segments = segment_positions | {(clause["start"], clause["end"]) for clause in document["clauses"]}
        else:
            predicted = identify_clauses(document["text"], labeler)
            used_segments = segment_positions
        gold_spans = {(clause["start"], clause["end"]) for clause in document["clauses"]}
        ids = {(clause["start"], clause["end"]): clause["id"] for clause in document["clauses"]}
        expected = {
            (clause["id"], category): (clause["start"], clause["end"])
            for clause in document["clauses"] for category in clause["labels"]
        }
        observed = {}
        for clause in predicted:
            position = (clause["start"], clause["end"])
            identifier = ids.get(position, position)
            for category in clause["labels"]:
                observed[(identifier, category)] = position
        gold_events = []
        for (identifier, category), position in sorted(expected.items(), key=lambda item: (item[1], item[0][1])):
            status = (
                "tp" if (identifier, category) in observed
                else "classification_miss" if position in used_segments
                else "segmentation_uncovered"
            )
            gold_events.append({
                "category": category, "position": position, "status": status,
            })
        predicted_events = []
        for (identifier, category), position in sorted(observed.items(), key=lambda item: (item[1], item[0][1])):
            status = (
                "tp" if (identifier, category) in expected
                else "category_false_positive" if position in gold_spans
                else "position_false_positive"
            )
            predicted_events.append({
                "category": category, "position": position, "status": status,
            })
        if gold_spans_only:
            matched_gold_spans = len(gold_spans)
            matched_segments = len(gold_spans)
            candidate_segments = len(gold_spans)
        else:
            matched_gold_spans = len(gold_spans & segment_positions)
            matched_segments = sum(position in gold_spans for position in segment_positions)
            candidate_segments = len(segments)
        records.append({
            "kind": document["kind"],
            "family": document["family"],
            "document_id": document["id"],
            "gold_events": gold_events,
            "predicted_events": predicted_events,
            "segmentation": {
                "gold_clauses": len(gold_spans),
                "matched_gold_clauses": matched_gold_spans,
                "unmatched_gold_clauses": len(gold_spans) - matched_gold_spans,
                "candidate_segments": candidate_segments,
                "exact_segments": matched_segments,
                "unmatched_segments": candidate_segments - matched_segments,
            },
        })
    return records


def _aggregate_records(records, category=None, kind=None):
    gold = [
        event for record in records if kind is None or record["kind"] == kind
        for event in record["gold_events"] if category is None or event["category"] == category
    ]
    predicted = [
        event for record in records if kind is None or record["kind"] == kind
        for event in record["predicted_events"] if category is None or event["category"] == category
    ]
    tp = sum(event["status"] == "tp" for event in gold)
    gold_count = len(gold)
    predicted_count = len(predicted)
    predicted_tp = sum(event["status"] == "tp" for event in predicted)
    if tp != predicted_tp:
        raise AssertionError("真正例计数不一致")
    recall = tp / gold_count if gold_count else 0.0
    return {
        "tp": tp, "gold": gold_count, "predicted": predicted_count,
        "precision": tp / predicted_count if predicted_count else 0.0,
        "recall": recall,
        "f1": 2 * tp / (gold_count + predicted_count) if gold_count + predicted_count else 0.0,
        "passes_recall_floor": gold_count > 0 and recall >= RECALL_FLOOR,
        "classification": {
            "gold_pairs": gold_count,
            "covered_gold_pairs": sum(event["status"] in {"tp", "classification_miss"} for event in gold),
            "tp": tp,
            "missed_on_covered": sum(event["status"] == "classification_miss" for event in gold),
            "uncovered_by_segmentation": sum(event["status"] == "segmentation_uncovered" for event in gold),
            "predicted_pairs": predicted_count,
            "category_false_positives": sum(event["status"] == "category_false_positive" for event in predicted),
            "position_false_positives": sum(event["status"] == "position_false_positive" for event in predicted),
        },
    }


def _segmentation_summary(records, kind=None):
    selected = [record["segmentation"] for record in records if kind is None or record["kind"] == kind]
    keys = ("gold_clauses", "matched_gold_clauses", "unmatched_gold_clauses",
            "candidate_segments", "exact_segments", "unmatched_segments")
    totals = {key: sum(item[key] for item in selected) for key in keys}
    totals["coverage_rate"] = (
        totals["matched_gold_clauses"] / totals["gold_clauses"] if totals["gold_clauses"] else 0.0
    )
    return totals


def segmentation_details(documents):
    """列出未对齐的预测段与未被逐行分段覆盖的标准条款，供开发诊断使用。"""
    unmatched_segments, uncovered_clauses = [], []
    for document in documents:
        gold_spans = {(clause["start"], clause["end"]) for clause in document["clauses"]}
        segment_positions = set()
        for start, end, text in line_segments(document["text"]):
            segment_positions.add((start, end))
            if (start, end) not in gold_spans:
                unmatched_segments.append({
                    "document_id": document["id"], "start": start, "end": end, "text": text,
                })
        for clause in document["clauses"]:
            if (clause["start"], clause["end"]) not in segment_positions:
                uncovered_clauses.append({
                    "document_id": document["id"], "clause_id": clause["id"],
                    "start": clause["start"], "end": clause["end"], "text": clause["text"],
                    "labels": clause["labels"],
                })
    return {"unmatched_segments": unmatched_segments, "uncovered_gold_clauses": uncovered_clauses}


def build_clause_report(records):
    """按折汇总严格配对、分段覆盖和分类缺口。"""
    overall = _aggregate_records(records)
    classification = overall["classification"]
    pairs_segmentation = {
        "gold_pairs": classification["gold_pairs"],
        "covered_pairs": classification["covered_gold_pairs"],
        "uncovered_pairs": classification["uncovered_by_segmentation"],
        "coverage_rate": (
            classification["covered_gold_pairs"] / classification["gold_pairs"]
            if classification["gold_pairs"] else 0.0
        ),
    }
    return {
        "overall": overall,
        "segmentation": {
            "pairs": pairs_segmentation,
            "clauses": _segmentation_summary(records),
        },
        "classification": classification,
        "by_category": {
            label: _aggregate_records(records, category=label) for label in CLAUSE_LABELS
        },
        "by_contract_type": {
            kind: {
                **_aggregate_records(records, kind=kind),
                "segmentation_detail": _segmentation_summary(records, kind=kind),
            }
            for kind in KINDS
        },
    }


def evaluate_clause_documents(documents, labeler, gold_spans_only=False):
    records = _evaluate_clause_documents(documents, labeler, gold_spans_only=gold_spans_only)
    return build_clause_report(records), records


def fit_char_classifier(training_documents, seed):
    state = train_clause_classifier(training_documents, seed)
    return ClauseClassifier(state)


def _publish(output, files):
    if output.exists():
        raise ValueError(f"实验目录已存在：{output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "run"
        stage.mkdir()
        for name, payload in files.items():
            save_json(stage / name, payload)
        stage.rename(output)


def run_diagnostic(args):
    dev_manifest, manifest, splits, folds, control = build_development_manifest(args.dataset)
    output = args.storage / "experiments" / args.run_id
    if output.exists():
        raise ValueError(f"实验目录已存在：{output}")
    documents_by_id = {document["id"]: document for document in splits["train"] + splits["validation"]}
    seed = manifest["seed"]
    fold_reports = []
    pooled_records = {"union_0.5": [], "classifier_0.5": [], "rules": []}
    pooled_gold_span = {"union_0.5": [], "classifier_0.5": [], "rules": []}
    for fold in folds:
        training = [documents_by_id[identifier] for identifier in fold["training_document_ids"]]
        evaluation = [documents_by_id[identifier] for identifier in fold["evaluation_document_ids"]]
        classifier = fit_char_classifier(training, seed)
        union_labeler = clause_labeler("union", classifier, 0.5)
        classifier_labeler = clause_labeler("classifier", classifier, 0.5)
        rules_labeler = clause_labeler("rules", classifier, 0.5)
        fold_entry = {
            "id": fold["id"],
            "held_out_family": fold["held_out_family"],
            "held_out_kind": fold["held_out_kind"],
            "evaluation_counts": fold["evaluation_counts"],
            "segmentation_details": segmentation_details(evaluation),
            "end_to_end": {},
            "gold_span": {},
        }
        for name, labeler in (("union_0.5", union_labeler), ("classifier_0.5", classifier_labeler), ("rules", rules_labeler)):
            report, records = evaluate_clause_documents(evaluation, labeler)
            fold_entry["end_to_end"][name] = report
            pooled_records[name].extend(records)
            gold_report, gold_records = evaluate_clause_documents(evaluation, labeler, gold_spans_only=True)
            fold_entry["gold_span"][name] = gold_report
            pooled_gold_span[name].extend(gold_records)
        fold_reports.append(fold_entry)
    control_training = [documents_by_id[identifier] for identifier in control["training_document_ids"]]
    control_evaluation = [documents_by_id[identifier] for identifier in control["evaluation_document_ids"]]
    control_classifier = fit_char_classifier(control_training, seed)
    control_entry = {
        "id": control["id"],
        "evaluation_families": control["evaluation_families"],
        "evaluation_counts": control["evaluation_counts"],
        "segmentation_details": segmentation_details(control_evaluation),
        "end_to_end": {},
        "gold_span": {},
    }
    for name, mode, threshold in (
        ("union_0.5", "union", 0.5), ("classifier_0.5", "classifier", 0.5), ("rules", "rules", 0.5),
    ):
        labeler = clause_labeler(mode, control_classifier, threshold)
        report, _ = evaluate_clause_documents(control_evaluation, labeler)
        control_entry["end_to_end"][name] = report
        gold_report, _ = evaluate_clause_documents(control_evaluation, labeler, gold_spans_only=True)
        control_entry["gold_span"][name] = gold_report
    report = {
        "protocol": DEV_PROTOCOL,
        "code_commit": code_commit(),
        "run_id": args.run_id,
        "development_manifest_sha256": dev_manifest["manifest_sha256"],
        "folds": fold_reports,
        "pooled": {
            "end_to_end": {name: build_clause_report(records) for name, records in pooled_records.items()},
            "gold_span": {name: build_clause_report(records) for name, records in pooled_gold_span.items()},
        },
        "shared_validation_control": control_entry,
    }
    _publish(output, {"folds.json": dev_manifest, "diagnostic.json": report})
    return {
        "output": str(output),
        "manifest_sha256": dev_manifest["manifest_sha256"],
        "pooled_union": report["pooled"]["end_to_end"]["union_0.5"]["overall"],
        "control_union": control_entry["end_to_end"]["union_0.5"]["overall"],
    }


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    diagnostic = commands.add_parser("diagnose", help="只用训练和验证划分计算分段覆盖与分类缺口")
    common_arguments(diagnostic)
    compare = commands.add_parser("compare", help="在家族隔离开发折上比较预先声明的候选")
    common_arguments(compare)
    compare.add_argument("--encoder-revision", default="a986e004d2a7f2a1c2f5a3edef4e20604a974ed1")
    compare.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    try:
        if args.command == "diagnose":
            result = run_diagnostic(args)
        else:
            from .dev_compare import run_comparison

            result = run_comparison(args)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"运行失败：{error}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
