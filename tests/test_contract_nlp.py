import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def run_cli(*arguments):
    return subprocess.run(
        [sys.executable, "-B", "-m", "contract_nlp", *map(str, arguments)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True,
    )


def test_rule_baseline_predicts_original_unicode_spans(tmp_path):
    source = tmp_path / "clause.txt"
    source.write_text("📝甲方应付款人民币1200元，逾期按5%赔偿。", encoding="utf-8")
    result = json.loads(run_cli("predict", "--text-file", source).stdout)
    assert result == [
        {"label": "PARTY", "start": 1, "end": 3, "text": "甲方"},
        {"label": "AMOUNT", "start": 6, "end": 14, "text": "人民币1200元"},
        {"label": "RATIO", "start": 18, "end": 20, "text": "5%"},
    ]


def test_bilstm_training_saves_validation_selected_weights_and_reloads(tmp_path):
    dataset = tmp_path / "dataset"
    subprocess.run(
        [sys.executable, "-B", "-m", "contract_corpus", "build", "--synthetic-only",
         "--variants", "1", "--output", str(dataset)],
        cwd=ROOT, check=True, capture_output=True,
    )
    result = json.loads(run_cli(
        "train-bilstm", "--dataset", dataset, "--storage", tmp_path,
        "--run-id", "contract-spans", "--device", "cpu", "--epochs", "1",
    ).stdout)
    assert result["best_epoch"] == 1
    assert 0 < result["epochs"][0]["train_loss"] < float("inf")
    assert result["epochs"][0]["entity_gold"] > 0
    model = tmp_path / "models" / "bilstm-crf" / "contract-spans"
    experiment = tmp_path / "experiments" / "contract-spans" / "metrics.json"
    assert json.loads(experiment.read_bytes()) == result
    source = tmp_path / "new-clause.txt"
    text = "📝卖方于2027年2月3日交付，买方支付900元。"
    source.write_text(text, encoding="utf-8")
    spans = json.loads(run_cli("predict", "--model-dir", model, "--text-file", source).stdout)
    assert all(text[span["start"]:span["end"]] == span["text"] for span in spans)
