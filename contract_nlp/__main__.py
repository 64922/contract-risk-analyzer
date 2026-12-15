"""离线评估规则与训练合同要素模型。"""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter

from . import rules, train_bilstm
from .data import load_splits, metrics, sha256


def run_id(value):
    if not value or len(value) > 80 or not all(char.isascii() and (char.isalnum() or char in "_-") for char in value):
        raise argparse.ArgumentTypeError("运行编号须由字母、数字、下划线或连字符组成")
    if value.upper() in {"CON", "PRN", "AUX", "NUL", *(f"{p}{i}" for p in ("COM", "LPT") for i in range(10))}:
        raise argparse.ArgumentTypeError("运行编号不得使用保留文件名")
    return value


def common_arguments(parser):
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--storage", type=Path, required=True)
    parser.add_argument("--run-id", required=True, type=run_id)


def code_commit():
    return subprocess.check_output(
        ["git", "-C", str(Path(__file__).resolve().parents[1]), "rev-parse", "HEAD"],
        text=True,
    ).strip()


def save_json(path, content):
    path.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def evaluate_rules(args):
    output = args.storage / "experiments" / args.run_id
    if output.exists():
        raise ValueError(f"实验目录已存在：{output}")
    manifest, splits = load_splits(args.dataset, ("validation",))
    began = perf_counter()
    results = metrics(
        (clause["entities"], rules.predict(clause["text"], clause["start"]))
        for doc in splits["validation"] for clause in doc["clauses"]
    )
    result = {
        "model": "rules", "dataset_version": manifest["dataset_version"],
        "manifest_sha256": sha256(args.dataset / "manifest.json"), "split": "validation",
        "code_commit": code_commit(), "device": "cpu", "elapsed_seconds": perf_counter() - began,
        **results,
    }
    output.mkdir(parents=True)
    save_json(output / "metrics.json", result)
    return result


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prediction = commands.add_parser("predict", help="定位合同要素")
    prediction.add_argument("--text-file", type=Path, required=True)
    prediction.add_argument("--model-dir", type=Path)
    training = commands.add_parser("train-bilstm", help="训练 BiLSTM-CRF")
    common_arguments(training)
    train_bilstm.add_training_arguments(training)
    baseline = commands.add_parser("rule-baseline", help="在验证集评估规则基线")
    common_arguments(baseline)
    args = parser.parse_args()
    try:
        if args.command == "predict":
            text = args.text_file.read_bytes().decode("utf-8")
            if args.model_dir is None:
                result = rules.predict(text)
            else:
                from .bilstm import load_predictor

                result = load_predictor(args.model_dir).predict(text)
        elif args.command == "train-bilstm":
            result = train_bilstm.train(args, code_commit, save_json)
        else:
            result = evaluate_rules(args)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"运行失败：{error}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
