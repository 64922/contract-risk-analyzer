from contract_nlp.dev_compare import ALL_CANDIDATES, CONTROL_NAME, choose_candidate
from contract_nlp.development import evaluate_clause_documents, segmentation_details


def _candidate(recalls, f1, predicted=100, precision=0.8):
    folds = {
        fold_id: {"overall": {"recall": recall}}
        for fold_id, recall in zip(("F1", "F2", "F3", "F4", "F5", "F6"), recalls)
    }
    gold = 1000
    tp = round(gold * recalls[0])
    pooled = {
        "overall": {
            "tp": tp, "gold": gold, "predicted": predicted, "precision": precision,
            "recall": recalls[0], "f1": f1, "passes_recall_floor": recalls[0] >= 0.65,
        }
    }
    return {"folds": folds, "pooled": pooled}


def _candidates(overrides):
    candidates = {
        name: _candidate([0.5] * 6, 0.4) for name in ALL_CANDIDATES
    }
    candidates[CONTROL_NAME] = _candidate([0.6] * 6, 0.5, predicted=600)
    candidates.update(overrides)
    return candidates


def test_selection_requires_retention_margin_and_breaks_ties():
    candidates = _candidates({
        "macbert_classifier_0.5": _candidate([0.85] * 6, 0.80, predicted=200),
        "macbert_union_0.5": _candidate([0.90] * 6, 0.75, predicted=300),
        "macbert_classifier_0.3": _candidate([0.88] * 6, 0.79, predicted=250),
    })
    result = choose_candidate(candidates)
    assert result["selection_pool"] == "margin"
    assert result["selected"] == "macbert_classifier_0.5"
    tied = _candidates({
        "macbert_classifier_0.5": _candidate([0.85] * 6, 0.80, predicted=220),
        "macbert_union_0.5": _candidate([0.85] * 6, 0.80, predicted=210),
    })
    assert choose_candidate(tied)["selected"] == "macbert_union_0.5"
    fewer = _candidates({
        "macbert_classifier_0.5": _candidate([0.85] * 6, 0.80, predicted=210),
        "macbert_union_0.5": _candidate([0.85] * 6, 0.80, predicted=200),
    })
    assert choose_candidate(fewer)["selected"] == "macbert_union_0.5"


def test_selection_falls_back_to_floor_candidate_or_control():
    fallback = _candidates({
        "macbert_classifier_0.5": _candidate([0.70] * 6, 0.60, predicted=150),
    })
    result = choose_candidate(fallback)
    assert (result["selection_pool"], result["selected"]) == ("fallback", "macbert_classifier_0.5")
    unstable = _candidates({
        "macbert_classifier_0.5": _candidate([0.90, 0.90, 0.55, 0.55, 0.90, 0.90], 0.80),
    })
    result = choose_candidate(unstable)
    assert (result["selection_pool"], result["selected"]) == ("control", CONTROL_NAME)
    lower_f1 = _candidates({
        "macbert_classifier_0.5": _candidate([0.90] * 6, 0.49),
    })
    assert choose_candidate(lower_f1)["selected"] == CONTROL_NAME


def test_clause_diagnostics_separate_segmentation_and_classification_counts():
    first = "付款并保密条款。"
    second = "同一原文"
    third = "跨行第一行\n跨行第二行"
    extra = "多余行"
    text = f"  {first}  \r\n{second}\n跨行第一行\n跨行第二行\n{second}\n{extra}"
    clauses = []
    def add(clause_id, substring, labels, occurrence=0):
        start = -1
        for _ in range(occurrence + 1):
            start = text.index(substring, start + 1)
        clauses.append({"id": clause_id, "start": start, "end": start + len(substring),
                        "text": substring, "labels": labels})
    add("d:000", first, ["PAYMENT", "CONFIDENTIALITY"])
    add("d:001", second, ["BREACH"], occurrence=0)
    add("d:002", third, ["PERFORMANCE"])
    add("d:003", second, ["BREACH"], occurrence=1)
    document = {"id": "d", "family": "f", "kind": "sales", "text": text, "clauses": clauses}
    mapping = {
        first: ["PAYMENT", "CONFIDENTIALITY"],
        second: ["BREACH"],
        "跨行第一行": ["BREACH"],
        "跨行第二行": [],
        extra: [],
        third: [],
    }

    def labeler(rows):
        return [{label: ["rule"] for label in mapping[row]} for row in rows]

    report, _ = evaluate_clause_documents([document], labeler)
    overall = report["overall"]
    assert (overall["tp"], overall["gold"], overall["predicted"]) == (4, 5, 5)
    assert overall["precision"] == overall["recall"] == overall["f1"] == 0.8
    assert report["classification"] == {
        "gold_pairs": 5, "covered_gold_pairs": 4, "tp": 4, "missed_on_covered": 0,
        "uncovered_by_segmentation": 1, "predicted_pairs": 5,
        "category_false_positives": 0, "position_false_positives": 1,
    }
    assert report["segmentation"]["pairs"] == {
        "gold_pairs": 5, "covered_pairs": 4, "uncovered_pairs": 1, "coverage_rate": 0.8,
    }
    assert report["segmentation"]["clauses"] == {
        "gold_clauses": 4, "matched_gold_clauses": 3, "unmatched_gold_clauses": 1,
        "candidate_segments": 6, "exact_segments": 3, "unmatched_segments": 3,
        "coverage_rate": 0.75,
    }
    details = segmentation_details([document])
    assert {item["text"] for item in details["unmatched_segments"]} == {"跨行第一行", "跨行第二行", extra}
    assert [item["clause_id"] for item in details["uncovered_gold_clauses"]] == ["d:002"]
    gold_report, _ = evaluate_clause_documents([document], labeler, gold_spans_only=True)
    assert gold_report["segmentation"]["pairs"]["covered_pairs"] == 5
    assert gold_report["overall"]["tp"] == 4
