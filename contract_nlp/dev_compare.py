"""在家族隔离开发折上比较预先声明的关键条款候选并记录选择依据。"""

from datetime import datetime, timezone

import numpy as np

from contract_corpus.annotation import CLAUSE_LABELS, KINDS

from .__main__ import code_commit
from .clause_semantic import (
    DEFAULT_C, DEFAULT_MAX_ITER, DEFAULT_POS_WEIGHT, MAX_LENGTH, POOLING, linear_probabilities,
    encoder_file_hashes, extract_clause_features, feature_cache_directory, feature_cache_path,
    train_macbert_clause_model,
)
from .clauses import RECALL_FLOOR, RECALL_TARGET, clause_labeler, line_segments
from .data import sha256
from .development import (
    DEV_PROTOCOL, _publish, build_clause_report, build_development_manifest, evaluate_clause_documents,
    fit_char_classifier,
)

CONTROL_NAME = "char_union_0.5"
MACBERT_MODES = tuple(
    (f"macbert_{mode}_{threshold}", mode, threshold)
    for mode in ("classifier", "union") for threshold in (0.5, 0.3, 0.2)
)
ALL_CANDIDATES = (CONTROL_NAME, *(name for name, _, _ in MACBERT_MODES))
SCORE_KEYS = ("tp", "gold", "predicted", "precision", "recall", "f1", "passes_recall_floor")


def _compact_score(score):
    return {key: score[key] for key in SCORE_KEYS}


def _compact_report(report):
    return {
        "overall": _compact_score(report["overall"]),
        "by_category": {label: _compact_score(report["by_category"][label]) for label in CLAUSE_LABELS},
        "by_contract_type": {
            kind: _compact_score(report["by_contract_type"][kind]) for kind in KINDS
        },
    }


class CachedHeadClassifier:
    """用开发特征缓存执行训练好的 MacBERT 线性头。"""

    def __init__(self, state, feature_table):
        self.state = state
        self.feature_table = feature_table

    def predict_proba(self, rows):
        if not rows:
            return np.zeros((0, len(CLAUSE_LABELS)), dtype=float)
        features = np.stack([self.feature_table[row] for row in rows])
        return linear_probabilities(self.state, features)


def _evaluate_candidates(documents, labelers):
    reports, records = {}, {}
    for name, labeler in labelers.items():
        report, candidate_records = evaluate_clause_documents(documents, labeler)
        reports[name] = _compact_report(report)
        records[name] = candidate_records
    return reports, records


def choose_candidate(candidates):
    control = candidates[CONTROL_NAME]["pooled"]["overall"]
    control_folds = candidates[CONTROL_NAME]["folds"]
    eligible = []
    for name in ALL_CANDIDATES[1:]:
        candidate = candidates[name]
        pooled = candidate["pooled"]["overall"]
        stable_folds = sum(
            candidate["folds"][fold_id]["overall"]["recall"]
            >= control_folds[fold_id]["overall"]["recall"] - 1e-12
            for fold_id in control_folds
        )
        eligible.append({
            "name": name,
            "pooled_recall_above_control": pooled["recall"] > control["recall"],
            "pooled_f1_above_control": pooled["f1"] > control["f1"],
            "folds_not_below_recall": stable_folds,
            "passes_retention": (
                pooled["recall"] > control["recall"] and pooled["f1"] > control["f1"]
                and stable_folds >= 5
            ),
        })
    passing = [entry for entry in eligible if entry["passes_retention"]]
    margin = [entry for entry in passing
              if candidates[entry["name"]]["pooled"]["overall"]["recall"] >= RECALL_TARGET]
    fallback = [entry for entry in passing
                if candidates[entry["name"]]["pooled"]["overall"]["recall"] >= RECALL_FLOOR]
    pool = margin or fallback
    if pool:
        selected = max(
            pool,
            key=lambda entry: (
                candidates[entry["name"]]["pooled"]["overall"]["f1"],
                candidates[entry["name"]]["pooled"]["overall"]["recall"],
                -candidates[entry["name"]]["pooled"]["overall"]["predicted"],
            ),
        )["name"]
        mode = "margin" if margin else "fallback"
    else:
        selected = CONTROL_NAME
        mode = "control"
    return {
        "rule": "docs/implementation/batch03-recovery-dev.md",
        "control": _compact_score(control),
        "eligible": eligible,
        "selection_pool": mode,
        "selected": selected,
    }


def run_comparison(args):
    dev_manifest, manifest, splits, folds, control = build_development_manifest(args.dataset)
    output = args.storage / "experiments" / args.run_id
    if output.exists():
        raise ValueError(f"实验目录已存在：{output}")
    by_id = {document["id"]: document for document in splits["train"] + splits["validation"]}
    encoder_revision = args.encoder_revision
    encoder_dir = args.storage / "cache" / "macbert" / encoder_revision
    encoder_hashes = encoder_file_hashes(encoder_dir)
    all_texts = set()
    for document in by_id.values():
        all_texts.update(clause["text"] for clause in document["clauses"])
        all_texts.update(segment for _, _, segment in line_segments(document["text"]))
    all_texts = sorted(all_texts)
    cache_dir = feature_cache_directory(args.storage, encoder_revision)
    cached_count = _cached_feature_count(args.storage, encoder_revision, all_texts)
    features = extract_clause_features(
        all_texts, encoder_dir, encoder_revision, device=args.device, cache_dir=cache_dir,
    )
    feature_table = {text: row for text, row in zip(all_texts, features, strict=True)}
    seed = manifest["seed"]
    candidates = {
        name: {"folds": {}, "pooled": None, "control": None} for name in ALL_CANDIDATES
    }
    pooled_records = {name: [] for name in ALL_CANDIDATES}
    for fold in folds:
        training = [by_id[identifier] for identifier in fold["training_document_ids"]]
        evaluation = [by_id[identifier] for identifier in fold["evaluation_document_ids"]]
        char_classifier = fit_char_classifier(training, seed)
        head_state = train_macbert_clause_model(
            training, encoder_dir, encoder_revision, seed, device=args.device,
            threshold=0.5, cache_dir=cache_dir, encoder_sha256=encoder_hashes,
        )
        head = CachedHeadClassifier(head_state, feature_table)
        labelers = {CONTROL_NAME: clause_labeler("union", char_classifier, 0.5)}
        labelers.update({
            name: clause_labeler(mode, head, threshold) for name, mode, threshold in MACBERT_MODES
        })
        reports, records = _evaluate_candidates(evaluation, labelers)
        for name in ALL_CANDIDATES:
            candidates[name]["folds"][fold["id"]] = reports[name]
            pooled_records[name].extend(records[name])
    for name in ALL_CANDIDATES:
        candidates[name]["pooled"] = _compact_report(build_clause_report(pooled_records[name]))
    control_training = [by_id[identifier] for identifier in control["training_document_ids"]]
    control_evaluation = [by_id[identifier] for identifier in control["evaluation_document_ids"]]
    char_classifier = fit_char_classifier(control_training, seed)
    head_state = train_macbert_clause_model(
        control_training, encoder_dir, encoder_revision, seed, device=args.device,
        threshold=0.5, cache_dir=cache_dir, encoder_sha256=encoder_hashes,
    )
    head = CachedHeadClassifier(head_state, feature_table)
    labelers = {CONTROL_NAME: clause_labeler("union", char_classifier, 0.5)}
    labelers.update({
        name: clause_labeler(mode, head, threshold) for name, mode, threshold in MACBERT_MODES
    })
    control_reports, _ = _evaluate_candidates(control_evaluation, labelers)
    for name in ALL_CANDIDATES:
        candidates[name]["control"] = control_reports[name]
    final_result = choose_candidate(candidates)
    previous_report = args.storage / "experiments" / "batch03-final-evaluation" / "test.json"
    selection = {
        **final_result,
        "owner": "主智能体（第 3 批恢复）",
        "independent_test_seen": False,
        "selected_at_utc": datetime.now(timezone.utc).isoformat(),
        "previous_independent_report_sha256": sha256(previous_report) if previous_report.is_file() else None,
        "head_config": {
            "encoder_revision": encoder_revision,
            "pooling": POOLING, "max_length": MAX_LENGTH,
            "C": DEFAULT_C, "pos_weight": DEFAULT_POS_WEIGHT, "max_iter": DEFAULT_MAX_ITER,
            "seed": seed,
        },
        "limitations": [
            "六个开发折来自同一仿真语料生成方式，每折24份、168个标准配对。",
            "原验证集家族参与过旧规则扩展，共同对照只作复算和可读性参照。",
            "开发安全余量80%不是正式验收门槛，正式门槛仍为独立测试65%。",
        ],
    }
    report = {
        "protocol": DEV_PROTOCOL,
        "code_commit": code_commit(),
        "run_id": args.run_id,
        "development_manifest_sha256": dev_manifest["manifest_sha256"],
        "corpus_sha256": dev_manifest["corpus_sha256"],
        "encoder": {"revision": encoder_revision, "sha256": encoder_hashes},
        "feature_cache": {
            "directory": str(cache_dir),
            "unique_texts": len(all_texts),
            "existing_features_before_run": cached_count,
            "key": "sha256(text) under encoder revision and preprocessing directory",
        },
        "candidates": candidates,
        "selection": selection,
    }
    _publish(output, {"folds.json": dev_manifest, "comparison.json": report})
    return {
        "output": str(output), "manifest_sha256": dev_manifest["manifest_sha256"],
        "selected": selection["selected"], "selection_pool": selection["selection_pool"],
        "pooled": candidates[selection["selected"]]["pooled"]["overall"],
        "control": candidates[CONTROL_NAME]["pooled"]["overall"],
    }


def _cached_feature_count(storage, encoder_revision, texts):
    return sum(feature_cache_path(storage, encoder_revision, text).exists() for text in texts)
