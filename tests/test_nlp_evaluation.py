import os
from types import SimpleNamespace

from contract_nlp.clauses import identify_clauses, score_clauses


def test_positioned_multilabel_clauses_keep_nested_entities():
    line = "逾期泄露秘密须赔偿500元。"
    text = f"{line}\n{line}"
    gold = [{"id": "contract:001", "start": len(line) + 1, "end": len(text),
             "labels": ["BREACH", "CONFIDENTIALITY"]}]
    start = text.rindex("500元")
    entities = [{"label": "AMOUNT", "start": start, "end": start + 4, "text": "500元"}]
    predicted = identify_clauses(text, lambda rows: [["BREACH", "BREACH", "CONFIDENTIALITY"]] * len(rows), entities)
    assert predicted[0]["entities"] == []
    assert predicted[1]["entities"] == entities
    assert predicted[1]["text"] == line
    scores = score_clauses([(gold, predicted)])
    assert (scores["tp"], scores["gold"], scores["predicted"]) == (2, 2, 4)
    assert scores["recall"] == 1
    assert scores["precision"] == 0.5
    assert score_clauses([(gold, [{**predicted[1], "start": len(line)}])])["tp"] == 0
    assert score_clauses([([], predicted)])["passes_recall_floor"] is False

def test_evaluation_rejects_changed_lock_before_opening_corpus(tmp_path):
    from pathlib import Path
    import subprocess
    import sys

    run = tmp_path / "experiments" / "tampered"
    run.mkdir(parents=True)
    (run / "lock.json").write_bytes(b'{"version": 1}')
    process = subprocess.run(
        [sys.executable, "-m", "contract_nlp.evaluation", "evaluate",
         "--dataset", str(tmp_path / "missing-corpus"), "--storage", str(tmp_path),
         "--run-id", "tampered", "--lock-sha256", "0" * 64],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, encoding="utf-8", env={
            **os.environ, "PYTHONIOENCODING": "utf-8",
        },
    )
    assert process.returncode == 1
    assert "SHA-256 不匹配" in process.stderr
    assert not (run / "test.json").exists()


def test_clause_model_can_reload_from_plain_json():
    import json

    from contract_nlp.clauses import CLAUSE_LABELS, ClauseClassifier, train_clause_classifier

    examples = ["款项", "交货", "验收", "违约", "权限", "解除", "争议"]
    documents = [{"clauses": [{"text": text, "labels": [label]}
                              for text, label in zip(examples, CLAUSE_LABELS, strict=True)]}]
    stored = json.loads(json.dumps(train_clause_classifier(documents, 42)))
    classifier = ClauseClassifier(stored)
    assert classifier.predict_proba(["争议"])[:, 6].item() > 0.5
    assert classifier.predict_proba(["争议"])[:, 0].item() < 0.5



def test_union_records_each_source_at_the_original_clause_span():
    from contract_nlp.clauses import clause_labeler

    class Classifier:
        def predict_proba(self, rows):
            return [[0.9, 0., 0., 0., 0., 0., 0.] for _ in rows]

    text = "\n  支付500元。\r\n"
    start = text.index("500元")
    entities = [{"start": start, "end": start + 4, "text": "500元"}]
    [clause] = identify_clauses(text, clause_labeler("union", Classifier()), entities)
    assert clause["labels"] == ["PAYMENT"]
    assert clause["sources"] == {"PAYMENT": ["rule", "semantic"]}
    assert text[clause["start"]:clause["end"]] == "支付500元。"
    assert clause["entities"] == entities


def test_training_reports_reject_incomplete_and_noncomparable_runs(tmp_path):
    import json
    import pytest

    from contract_nlp.evaluation import validate_training_reports

    methods = ("macbert-softmax", "macbert-crf")
    fingerprints = {
        "corpus": {"manifest.json": "manifest"},
        "entity_models": {method: {"model.safetensors": "weights"} for method in methods},
    }

    def report(method):
        return {
            "model": method, "manifest_sha256": "manifest", "weights_sha256": "weights",
            "seed": 42, "device": "cuda", "torch_version": "2.9", "transformers_version": "4.57",
            "code_commit": method,
            "config": {"model": method, "encoder_revision": "revision", "encoder_sha256": {"config.json": "a" * 64},
                       "epochs": 2, "batch_size": 8},
            "epochs": [{"epoch": 1, "entity_f1": 0.5}, {"epoch": 2, "entity_f1": 0.6}], "best_epoch": 2,
        }

    paths = {method: tmp_path / (method + ".json") for method in methods}

    def save(method, contents):
        paths[method].write_text(json.dumps(contents), encoding="utf-8")

    for method in methods:
        save(method, report(method))
    validate_training_reports(fingerprints, paths)

    for fields in ({"epochs": [{"epoch": 1, "entity_f1": 0.5}]}, {"best_epoch": 1},
                   {"seed": 7}, {"device": "cpu"}, {"torch_version": "2.8"}):
        save(methods[1], {**report(methods[1]), **fields})
        with pytest.raises(ValueError):
            validate_training_reports(fingerprints, paths)

    for fields in ({"batch_size": 16}, {"encoder_revision": "different"},
                   {"encoder_sha256": {"config.json": "b" * 64}}):
        other = report(methods[1])
        other["config"].update(fields)
        save(methods[1], other)
        with pytest.raises(ValueError):
            validate_training_reports(fingerprints, paths)


def test_evaluation_rejects_concurrent_run_before_reading_inputs(tmp_path):
    from types import SimpleNamespace

    from filelock import FileLock
    import pytest

    from contract_nlp.evaluation import evaluate_locked

    directory = tmp_path / "experiments" / "locked"
    directory.mkdir(parents=True)
    args = SimpleNamespace(storage=tmp_path, run_id="locked")
    with FileLock(directory / "test.lock"):
        with pytest.raises(ValueError, match="正在执行"):
            evaluate_locked(args)
    assert not (directory / "test.json").exists()



def _locked_fixture(tmp_path):
    from contract_corpus.annotation import CLAUSE_LABELS
    from contract_nlp import evaluation

    directory = tmp_path / "experiments" / "locked"
    directory.mkdir(parents=True)
    lock_path = directory / "lock.json"
    validation = directory / "validation.json"
    classifier = directory / "clause-model.json"
    output = directory / "test.json"
    validation.write_bytes(b"{}")
    classifier.write_bytes(b"{}")
    state = {
        "kind": "macbert-linear", "version": 1, "labels": list(CLAUSE_LABELS),
        "encoder_revision": "test-revision", "encoder_sha256": {"x": "a" * 64},
        "preprocessing": {"pooling": "mean-l2", "max_length": 512, "truncation": True},
        "threshold": 0.5, "scaler_mean": [0.0], "scaler_scale": [1.0],
        "coefficients": [[0.0] for _ in CLAUSE_LABELS], "intercepts": [0.0] * len(CLAUSE_LABELS),
        "head": {"type": "logistic"}, "training": {"documents": 0, "clauses": 0},
    }
    clause_lock = {
        "sha256": evaluation.sha256(classifier), "kind": state["kind"],
        "encoder_revision": state["encoder_revision"], "encoder_sha256": state["encoder_sha256"],
        "preprocessing": state["preprocessing"], "threshold": state["threshold"],
        "head": state["head"], "training": state["training"],
    }
    hardware = {"device": "cpu", "threads": 1}
    dev_report = tmp_path / "dev" / "comparison.json"
    dev_report.parent.mkdir()
    dev_report.write_bytes(b"{}")
    evaluation.save_json(lock_path, {
        "version": evaluation.VERSION, "fingerprints": {}, "environment": hardware,
        "entity_model_runs": {}, "clause_model_sha256": evaluation.sha256(classifier),
        "clause_model": clause_lock,
        "development_selection": {
            "manifest_sha256": "m" * 64, "report_sha256": evaluation.sha256(dev_report),
            "report_relative_path": "dev/comparison.json",
        },
        "validation_sha256": evaluation.sha256(validation),
        "selected_clause": {"mode": "rules", "threshold": 0.5}, "selected_entity_model": "rules",
    })
    args = SimpleNamespace(storage=tmp_path, run_id="locked", dataset=tmp_path / "fixture",
                           lock_sha256=evaluation.sha256(lock_path))
    return directory, lock_path, validation, classifier, output, state, args, hardware


def test_changed_input_after_scoring_cannot_publish_and_valid_retry_cannot_overwrite(tmp_path, monkeypatch):
    import json

    import pytest

    from contract_nlp import evaluation

    _, _, validation, classifier, output, state, args, hardware = _locked_fixture(tmp_path)
    monkeypatch.setattr(evaluation, "fingerprints", lambda *args, **kwargs: {})
    monkeypatch.setattr(evaluation, "environment", lambda *args: hardware)
    monkeypatch.setattr(evaluation, "load_clause_model", lambda path: state)
    monkeypatch.setattr(evaluation, "MacBertClauseClassifier", lambda *args, **kwargs: None)
    monkeypatch.setattr(evaluation, "build_development_manifest", lambda *args: (
        {"manifest_sha256": "m" * 64}, {}, {}, [], {},
    ))
    monkeypatch.setattr(evaluation, "load_splits", lambda *args: ({}, {"test": [object()]}))
    monkeypatch.setattr(evaluation, "dataset_details", lambda *args: {})
    monkeypatch.setattr(evaluation, "evaluate_methods", lambda *args: {})
    scores = {"overall": {"passes_recall_floor": True}}
    dev_report = tmp_path / "dev" / "comparison.json"

    def mutate_validation(*args):
        validation.write_bytes(b'{"changed": true}')
        return scores

    monkeypatch.setattr(evaluation, "evaluate_clauses", mutate_validation)
    with pytest.raises(ValueError, match="锁定配置不符"):
        evaluation.evaluate_locked(args)
    assert not output.exists()

    validation.write_bytes(b"{}")
    classifier.write_bytes(b'{"tampered": true}')
    monkeypatch.setattr(evaluation, "evaluate_clauses", lambda *args: scores)
    with pytest.raises(ValueError, match="锁定配置不符"):
        evaluation.evaluate_locked(args)
    assert not output.exists()
    classifier.write_bytes(b"{}")

    dev_report.write_bytes(b'{"changed": true}')
    with pytest.raises(ValueError, match="开发选型报告"):
        evaluation.evaluate_locked(args)
    assert not output.exists()
    dev_report.write_bytes(b"{}")

    def crash(*args):
        raise RuntimeError("crash")

    monkeypatch.setattr(evaluation, "evaluate_clauses", crash)
    with pytest.raises(RuntimeError, match="crash"):
        evaluation.evaluate_locked(args)
    assert not output.exists()

    monkeypatch.setattr(evaluation, "evaluate_clauses", lambda *args: scores)
    evaluation.evaluate_locked(args)
    assert json.loads(output.read_bytes())["clauses"] == scores
    original = output.read_bytes()
    with pytest.raises(ValueError, match="结果已存在"):
        evaluation.evaluate_locked(args)
    assert output.read_bytes() == original


def _selection_report():
    from contract_nlp.clause_semantic import (
        DEFAULT_C, DEFAULT_MAX_ITER, DEFAULT_POS_WEIGHT, MAX_LENGTH, POOLING,
    )
    from contract_nlp.dev_compare import ALL_CANDIDATES, CONTROL_NAME
    from contract_nlp.development import DEV_PROTOCOL

    folds = ("F1", "F2", "F3", "F4", "F5", "F6")

    def entry(recalls, f1, predicted):
        return {
            "folds": {fold_id: {"overall": {"recall": recall}}
                      for fold_id, recall in zip(folds, recalls)},
            "pooled": {"overall": {
                "tp": round(1000 * recalls[0]), "gold": 1000, "predicted": predicted,
                "precision": 0.8, "recall": recalls[0], "f1": f1, "passes_recall_floor": True,
            }},
        }

    candidates = {name: entry([0.5] * 6, 0.4, 100) for name in ALL_CANDIDATES}
    candidates[CONTROL_NAME] = entry([0.6] * 6, 0.5, 600)
    candidates["macbert_classifier_0.5"] = entry([0.85] * 6, 0.8, 200)
    fingerprint = {
        "corpus": {"manifest.json": "a" * 64},
        "clause_encoder": {"revision": "rev", "sha256": {"x": "a" * 64}},
    }
    return {
        "run_id": "dev-compare", "protocol": DEV_PROTOCOL,
        "development_manifest_sha256": "m" * 64,
        "corpus_sha256": fingerprint["corpus"],
        "encoder": {"revision": "rev", "sha256": {"x": "a" * 64}},
        "candidates": candidates,
        "selection": {
            "selected": "macbert_classifier_0.5", "selection_pool": "margin",
            "rule": DEV_PROTOCOL, "limitations": ["limit"],
            "selected_at_utc": "2026-12-15T00:00:00+00:00", "independent_test_seen": False,
            "head_config": {
                "encoder_revision": "rev", "pooling": POOLING, "max_length": MAX_LENGTH,
                "C": DEFAULT_C, "pos_weight": DEFAULT_POS_WEIGHT, "max_iter": DEFAULT_MAX_ITER, "seed": 42,
            },
        },
    }, fingerprint


def test_development_selection_checks_provenance_and_rule(tmp_path):
    import json

    import pytest

    from contract_nlp import evaluation

    report, fingerprint = _selection_report()
    path = tmp_path / "comparison.json"
    path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    selection = evaluation._development_selection(
        path, "classifier", 0.5, fingerprint, "rev", "m" * 64, 42,
    )
    assert selection["selected"] == "macbert_classifier_0.5"
    assert selection["independent_test_seen"] is False
    assert selection["report_sha256"] == evaluation.sha256(path)
    with pytest.raises(ValueError, match="不一致"):
        evaluation._development_selection(path, "union", 0.5, fingerprint, "rev", "m" * 64, 42)
    with pytest.raises(ValueError, match="语料摘要"):
        evaluation._development_selection(
            path, "classifier", 0.5, {**fingerprint, "corpus": {"manifest.json": "b" * 64}},
            "rev", "m" * 64, 42,
        )
    with pytest.raises(ValueError, match="开发清单摘要"):
        evaluation._development_selection(path, "classifier", 0.5, fingerprint, "rev", "n" * 64, 42)
    with pytest.raises(ValueError, match="编码器摘要"):
        evaluation._development_selection(path, "classifier", 0.5, fingerprint, "other", "m" * 64, 42)
    with pytest.raises(ValueError, match="条款头配置"):
        evaluation._development_selection(path, "classifier", 0.5, fingerprint, "rev", "m" * 64, 7)
    report["selection"]["selected"] = "macbert_union_0.5"
    path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="决策规则"):
        evaluation._development_selection(path, "union", 0.5, fingerprint, "rev", "m" * 64, 42)
    report["selection"]["selected"] = "macbert_classifier_0.5"
    report["selection"]["independent_test_seen"] = True
    path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="未查看独立测试"):
        evaluation._development_selection(path, "classifier", 0.5, fingerprint, "rev", "m" * 64, 42)


def test_fingerprints_include_clause_encoder_hashes(tmp_path):
    import pytest
    from contract_nlp.evaluation import fingerprints

    dataset = tmp_path / "dataset"
    dataset.mkdir()
    for name in ("manifest.json", "documents.jsonl", "splits.json", "quality.json"):
        (dataset / name).write_text(name, encoding="utf-8")
    encoder = tmp_path / "encoder"
    encoder.mkdir()
    (encoder / "config.json").write_text("first", encoding="utf-8")
    record = fingerprints(dataset, {}, {}, encoder_dir=encoder, encoder_revision="rev")
    assert record["clause_encoder"]["revision"] == "rev"
    assert record["clause_encoder"]["sha256"]["config.json"]
    (encoder / "config.json").write_text("second", encoding="utf-8")
    changed = fingerprints(dataset, {}, {}, encoder_dir=encoder, encoder_revision="rev")
    assert changed["clause_encoder"] != record["clause_encoder"]
    with pytest.raises(ValueError, match="版本"):
        fingerprints(dataset, {}, {}, encoder_dir=encoder)


def test_score_clauses_counts_unmatched_candidates_and_zero_denominator():
    from contract_nlp.clauses import score_clauses

    gold = [{"id": "d:000", "start": 0, "end": 4, "labels": ["PAYMENT", "BREACH"]}]
    predicted = [
        {"start": 0, "end": 4, "labels": ["PAYMENT", "PAYMENT", "TERMINATION"]},
        {"start": 5, "end": 7, "labels": ["BREACH"]},
    ]
    scores = score_clauses([(gold, predicted)])
    assert (scores["tp"], scores["gold"], scores["predicted"]) == (1, 2, 3)
    assert scores["precision"] == 1 / 3 and scores["recall"] == 1 / 2
    empty = score_clauses([([], [])])
    assert empty["tp"] == empty["gold"] == empty["predicted"] == 0
    assert empty["recall"] == 0 and empty["passes_recall_floor"] is False
    mismatched = score_clauses([(gold, [{**predicted[0], "start": 1}])])
    assert mismatched["tp"] == 0 and mismatched["predicted"] == 2


def test_line_segments_trim_whitespace_and_preserve_codepoint_positions():
    from contract_nlp.clauses import line_segments

    text = "  第一行。\r\n\r\n第二行\u3000\n \t"
    segments = line_segments(text)
    second = text.index("第二行")
    assert [(text[start:end], start, end) for start, end, _ in segments] == [
        ("第一行。", 2, 6), ("第二行", second, second + 3),
    ]
    assert line_segments(" \r\n\t") == []
