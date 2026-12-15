import hashlib
import json
from pathlib import Path

import numpy as np
import pytest


def tiny_encoder(tmp_path):
    from transformers import BertConfig, BertModel, BertTokenizerFast

    vocab = tmp_path / "vocab.txt"
    vocab.write_text("[PAD]\n[UNK]\n[CLS]\n[SEP]\n[MASK]\n甲\n乙\n丙\n丁\n支\n付\n", encoding="utf-8")
    tokenizer = BertTokenizerFast(vocab_file=str(vocab))
    config = BertConfig(
        vocab_size=11, hidden_size=4, num_hidden_layers=0, num_attention_heads=1,
        intermediate_size=8, max_position_embeddings=64,
    )
    model = BertModel(config, add_pooling_layer=False)
    encoder = tmp_path / "encoder"
    encoder.mkdir()
    tokenizer.save_pretrained(encoder)
    model.save_pretrained(encoder)
    return encoder


def trained_state(tmp_path):
    from contract_corpus.annotation import CLAUSE_LABELS
    from contract_nlp.clause_semantic import train_macbert_clause_model

    encoder = tiny_encoder(tmp_path)
    documents = [{"clauses": [
        {"text": "甲", "labels": list(CLAUSE_LABELS)},
        {"text": "乙", "labels": []},
        {"text": "丙", "labels": ["PAYMENT"]},
    ]}]
    return train_macbert_clause_model(
        documents, encoder, "rev-test", seed=7, threshold=0.3, device="cpu",
    ), encoder


def test_macbert_clause_model_roundtrip_and_validation(tmp_path):
    from contract_nlp.clause_semantic import (
        MacBertClauseClassifier, load_clause_model, save_clause_model, validate_clause_model_state,
    )

    state, encoder = trained_state(tmp_path)
    validate_clause_model_state(state)
    assert state["labels"] == ["PAYMENT", "PERFORMANCE", "ACCEPTANCE", "BREACH", "CONFIDENTIALITY", "TERMINATION", "DISPUTE"]
    assert state["threshold"] == 0.3
    assert state["preprocessing"] == {"pooling": "mean-l2", "max_length": 512, "truncation": True}
    assert len(state["coefficients"]) == 7 and len(state["coefficients"][0]) == 4
    assert state["encoder_sha256"] == {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(encoder.iterdir()) if path.is_file()
    }
    path = tmp_path / "clause-model.json"
    save_clause_model(path, state)
    assert load_clause_model(path) == json.loads(path.read_bytes())

    classifier = MacBertClauseClassifier(state, encoder, device="cpu")
    probabilities = classifier.predict_proba(["甲", "丙"])
    assert probabilities.shape == (2, 7)
    assert np.all((probabilities >= 0) & (probabilities <= 1))
    assert classifier.predict_proba([]).shape == (0, 7)
    assert classifier.threshold == 0.3

    encoder.joinpath("vocab.txt").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="编码器文件与锁定摘要不符"):
        MacBertClauseClassifier(state, encoder, device="cpu")


def test_macbert_clause_classifier_reuses_loaded_encoder(tmp_path, monkeypatch):
    from contract_nlp import clause_semantic

    state, encoder = trained_state(tmp_path)
    original = clause_semantic.load_encoder
    calls = []

    def counting_loader(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(clause_semantic, "load_encoder", counting_loader)
    classifier = clause_semantic.MacBertClauseClassifier(state, encoder, device="cpu")
    assert len(calls) == 1
    assert classifier.predict_proba(["甲"]).shape == (1, 7)
    assert classifier.predict_proba(["乙", "丙"]).shape == (2, 7)
    assert len(calls) == 1


@pytest.mark.parametrize("change", [
    lambda s: s.update(kind="other"),
    lambda s: s.update(version=99),
    lambda s: s.update(labels=["PAYMENT"]),
    lambda s: s.update(threshold=0),
    lambda s: s.update(threshold=1),
    lambda s: s.update(threshold=float("nan")),
    lambda s: s["preprocessing"].update(pooling="cls"),
    lambda s: s["preprocessing"].update(max_length=64),
    lambda s: s["preprocessing"].update(truncation=False),
    lambda s: s.update(coefficients=[[0.0]]),
    lambda s: s.update(intercepts=[0.0]),
    lambda s: s["scaler_scale"].__setitem__(0, 0),
    lambda s: s["encoder_sha256"].__setitem__("x", "bad"),
])
def test_clause_model_rejects_invalid_configuration(tmp_path, change):
    from contract_nlp.clause_semantic import validate_clause_model_state

    state, _ = trained_state(tmp_path)
    change(state)
    with pytest.raises(ValueError):
        validate_clause_model_state(state)


def test_feature_cache_uses_encoder_revision_and_text_digest(tmp_path, monkeypatch):
    from contract_nlp import clause_semantic

    calls = []

    def fake_encoder(encoder_dir, device):
        calls.append(device)
        return object(), object()

    def fake_encode(batch, tokenizer, model, device):
        return np.asarray([[float(len(text)), 1.0] for text in batch], dtype=np.float32)

    monkeypatch.setattr(clause_semantic, "load_encoder", fake_encoder)
    monkeypatch.setattr(clause_semantic, "_encode_batch", fake_encode)
    cache = tmp_path / "cache"
    first = clause_semantic.extract_clause_features(
        ["甲", "乙"], tmp_path / "encoder", "rev-a", device="cpu", batch_size=1, cache_dir=cache,
    )
    assert first.tolist() == [[1.0, 1.0], [1.0, 1.0]]
    assert calls == ["cpu"]
    assert (cache / (hashlib.sha256("甲".encode()).hexdigest() + ".npy")).exists()
    assert (cache / (hashlib.sha256("乙".encode()).hexdigest() + ".npy")).exists()
    second = clause_semantic.extract_clause_features(
        ["乙", "甲"], tmp_path / "encoder", "rev-a", device="cpu", batch_size=1, cache_dir=cache,
    )
    assert second.tolist() == [[1.0, 1.0], [1.0, 1.0]]
    assert calls == ["cpu"]
    other = tmp_path / "other-cache"
    clause_semantic.extract_clause_features(
        ["甲"], tmp_path / "encoder", "rev-b", device="cpu", cache_dir=other,
    )
    assert calls == ["cpu", "cpu"]
    assert (other / (hashlib.sha256("甲".encode()).hexdigest() + ".npy")).exists()
    path = clause_semantic.feature_cache_path(tmp_path / "root", "rev-a", "甲")
    assert path == tmp_path / "root" / "cache" / "clause-features" / "rev-a" / "mean-l2-max512" / (
        hashlib.sha256("甲".encode()).hexdigest() + ".npy"
    )


def test_linear_head_probability_and_threshold_boundary():
    from contract_corpus.annotation import CLAUSE_LABELS
    from contract_nlp.clause_semantic import linear_probabilities
    from contract_nlp.clauses import clause_labeler

    state = {
        "kind": "macbert-linear", "version": 1, "labels": list(CLAUSE_LABELS),
        "encoder_revision": "rev", "encoder_sha256": {"x": "a" * 64},
        "preprocessing": {"pooling": "mean-l2", "max_length": 512, "truncation": True},
        "threshold": 0.5,
        "scaler_mean": [0.0, 0.0], "scaler_scale": [1.0, 1.0],
        "coefficients": [[0.0, 0.0] for _ in CLAUSE_LABELS],
        "intercepts": [0.0] * len(CLAUSE_LABELS),
    }
    probabilities = linear_probabilities(state, np.asarray([[1.0, 2.0], [3.0, 4.0]]))
    assert probabilities.shape == (2, 7)
    assert np.allclose(probabilities, 0.5)

    class BoundaryClassifier:
        def predict_proba(self, rows):
            return np.asarray([[0.5, 0.4999, 0.0, 0.0, 0.0, 0.0, 0.0] for _ in rows])

    labels = clause_labeler("classifier", BoundaryClassifier(), 0.5)(["支付"])
    assert labels == [{"PAYMENT": ["semantic"]}]
    labels = clause_labeler("classifier", BoundaryClassifier(), 0.4999)(["支付"])
    assert labels == [{"PAYMENT": ["semantic"], "PERFORMANCE": ["semantic"]}]


def test_development_folds_are_family_isolated_and_registered(tmp_path, monkeypatch):
    from contract_corpus.annotation import CLAUSE_LABELS
    from contract_nlp import development
    from contract_nlp.development import DEV_FOLDS, build_development_manifest

    dataset = tmp_path / "dataset"
    dataset.mkdir()
    for name in ("manifest.json", "documents.jsonl", "splits.json", "quality.json"):
        (dataset / name).write_text("{}", encoding="utf-8")
    groups = {}
    train, validation = [], []
    for index, (fold_id, family) in enumerate(DEV_FOLDS, 1):
        kind = ("lease", "lease", "sales", "sales", "service", "service")[index - 1]
        split = "train" if fold_id in {"F2", "F4", "F6"} else "validation"
        groups[family] = {"split": split, "family": family, "kind": kind, "method": "synthetic",
                          "version": "1", "annotation_source": "test"}
        document = {"id": f"{family}-000", "family": family, "kind": kind, "split": split,
                    "clauses": [{"labels": ["PAYMENT", "BREACH"]}]}
        (train if split == "train" else validation).append(document)
    for family in ("samr-lease", "samr-sales", "samr-service"):
        groups[family] = {"split": "train", "family": family, "kind": family.split("-")[1],
                          "method": "official", "version": "1", "annotation_source": "test"}
        train.append({"id": family, "family": family, "kind": family.split("-")[1], "split": "train",
                      "clauses": [{"labels": ["PAYMENT"]}]})
    (dataset / "splits.json").write_text(json.dumps(groups, ensure_ascii=False), encoding="utf-8")
    manifest = {"dataset_version": "zh-contracts-test", "seed": 42, "clause_labels": list(CLAUSE_LABELS)}
    monkeypatch.setattr(development, "load_splits", lambda *args: (manifest, {"train": train, "validation": validation}))
    dev_manifest, _, _, folds, control = build_development_manifest(dataset)
    assert len(folds) == 6
    for fold in folds:
        assert set(fold["training_families"]).isdisjoint(fold["evaluation_families"])
        assert fold["evaluation_families"] == [fold["held_out_family"]]
        assert set(fold["training_document_ids"]).isdisjoint(fold["evaluation_document_ids"])
        assert len(fold["evaluation_document_ids"]) == 1
    assert set(control["training_families"]).isdisjoint(control["evaluation_families"])
    assert dev_manifest["manifest_sha256"]
    assert dev_manifest["corpus_sha256"]["manifest.json"]
