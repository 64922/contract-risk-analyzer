"""对冻结语料执行四组实体方法和关键条款的离线评估。"""

import argparse
from hashlib import sha256 as hash_bytes
from importlib.metadata import version
import json
from math import isfinite
import os
from pathlib import Path
import platform
from string import hexdigits
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from contract_corpus.annotation import CLAUSE_LABELS, ENTITY_LABELS, KINDS

from . import rules
from .__main__ import code_commit, common_arguments, run_id, save_json
from .clause_semantic import (
    DEFAULT_C, DEFAULT_MAX_ITER, DEFAULT_POS_WEIGHT, MAX_LENGTH, POOLING, MacBertClauseClassifier,
    encoder_file_hashes, load_clause_model, save_clause_model, train_macbert_clause_model,
)
from .clauses import (
    RECALL_FLOOR, RECALL_TARGET, clause_labeler, identify_clauses, score_clauses,
)
from .data import load_splits, metrics, sha256
from .development import DEV_PROTOCOL, build_development_manifest

METHODS = ("rules", "bilstm-crf", "macbert-softmax", "macbert-crf")
VERSION = 2


def summarize(rows, scorer, labels):
    pairs = [(gold, predicted) for _, gold, predicted in rows]
    return {
        "overall": scorer(pairs),
        "by_category": {label: scorer(pairs, label) for label in labels},
        "by_contract_type": {
            kind: scorer([(gold, predicted) for doc_kind, gold, predicted in rows if doc_kind == kind])
            for kind in KINDS
        },
    }


def entity_metrics(pairs, label=None):
    if label is None:
        return metrics(pairs)
    return metrics(
        ([span for span in gold if span["label"] == label], [span for span in predicted if span["label"] == label])
        for gold, predicted in pairs
    )


def collect_predictions(documents, predict):
    rows, durations = [], []
    for document in documents:
        start = perf_counter()
        gold, predicted = predict(document)
        durations.append(perf_counter() - start)
        rows.append((document["kind"], gold, predicted))
    samples = sorted(durations)
    return rows, {
        "documents": len(samples),
        "seconds": sum(samples),
        "mean_ms_per_document": 1000 * sum(samples) / len(samples),
        "p95_ms_per_document": 1000 * samples[(95 * len(samples) - 1) // 100],
    }


def evaluate_entities(documents, predictor):
    def predict(document):
        gold, predicted = [], []
        for clause in document["clauses"]:
            gold.extend(clause["entities"])
            predicted.extend(predictor(clause["text"], clause["start"]))
        return gold, predicted

    rows, timing = collect_predictions(documents, predict)
    return {**summarize(rows, entity_metrics, ENTITY_LABELS), "inference": timing}


def evaluate_clauses(documents, mode, threshold, classifier):
    labeler = clause_labeler(mode, classifier, threshold)
    rows, timing = collect_predictions(
        documents, lambda document: (document["clauses"], identify_clauses(document["text"], labeler)),
    )
    return {**summarize(rows, score_clauses, CLAUSE_LABELS), "inference": timing}


def environment(device, threads):
    import sklearn
    import torch
    import transformers

    if threads < 1:
        raise ValueError("线程数须为正数")
    torch.set_num_threads(threads)
    processor = platform.processor() or platform.machine()
    return {
        "platform": platform.platform(), "cpu": os.environ.get("PROCESSOR_IDENTIFIER", processor),
        "device": device, "threads": threads, "torch": str(torch.__version__),
        "transformers": transformers.__version__, "sklearn": sklearn.__version__,
        "python": platform.python_version(),
        "dependencies": {name: version(name) for name in ("numpy", "scipy", "safetensors", "tokenizers")},
        "gpu": torch.cuda.get_device_name() if device == "cuda" else None,
    }


def evaluate_methods(documents, model_dirs, device):
    from .bilstm import load_predictor as load_bilstm
    from .macbert import load_predictor as load_macbert

    reports = {}
    for method in METHODS:
        if method == "rules":
            predict = rules.predict
        else:
            model_dir = model_dirs[method]
            if json.loads((model_dir / "config.json").read_bytes())["model"] != method:
                raise ValueError(f"模型配置与方法不符：{method}")
            loader = load_bilstm if method == "bilstm-crf" else load_macbert
            predict = loader(model_dir, device).predict
        predict("交付后五日内支付100元。")
        reports[method] = evaluate_entities(documents, predict)
        del predict
    return reports


def source_hash(path):
    # Git 可按宿主配置签出 CRLF，代码摘要使用统一换行。
    return hash_bytes(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def fingerprints(dataset, models, training_reports, encoder_dir=None, encoder_revision=None):
    package = Path(__file__).resolve().parent
    hashed_models = {
        method: {path.relative_to(directory).as_posix(): sha256(path)
                 for path in sorted(directory.rglob("*")) if path.is_file()}
        for method, directory in models.items()
    }
    result = {
        "code": {**{path.name: source_hash(path) for path in sorted(package.glob("*.py"))},
                 "contract_corpus/annotation.py": source_hash(package.parent / "contract_corpus" / "annotation.py")},
        "corpus": {name: sha256(dataset / name) for name in ("manifest.json", "documents.jsonl", "splits.json", "quality.json")},
        "entity_models": hashed_models,
        "entity_training_reports": {method: sha256(path) for method, path in training_reports.items()},
    }
    if encoder_dir is not None:
        if not encoder_revision:
            raise ValueError("缺少条款编码器版本")
        result["clause_encoder"] = {
            "revision": encoder_revision,
            "sha256": encoder_file_hashes(encoder_dir),
        }
    return result


def dataset_details(dataset, split, documents, manifest):
    quality = json.loads((dataset / "quality.json").read_bytes())
    return {
        "version": manifest["dataset_version"], "split": split, "seed": manifest["seed"],
        "documents": len(documents),
        "by_contract_type": {kind: sum(doc["kind"] == kind for doc in documents) for kind in KINDS},
        "source_families": sorted({doc["family"] for doc in documents}),
        "quality": quality["splits"][split], "annotation_review": quality["review"],
    }


def training_report_paths(storage, runs):
    return {method: storage / "experiments" / run / "metrics.json" for method, run in runs.items()}


def validate_training_reports(fingerprint, paths):
    macbert = {}
    for method, path in paths.items():
        report = json.loads(path.read_bytes())
        weight = "weights.safetensors" if method == "bilstm-crf" else "model.safetensors"
        if (not isinstance(report, dict) or report.get("model") != method
                or report.get("manifest_sha256") != fingerprint["corpus"]["manifest.json"]
                or not report.get("weights_sha256")
                or report["weights_sha256"] != fingerprint["entity_models"][method].get(weight)):
            raise ValueError(f"训练记录与语料或模型权重不一致：{method}")
        config = report.get("config")
        if not isinstance(config, dict):
            raise ValueError(f"训练配置缺失或无效：{method}")
        history = report.get("epochs")
        count = config.get("epochs")
        if (config.get("model") != method or type(count) is not int or count < 1
                or not isinstance(history, list) or len(history) != count):
            raise ValueError(f"训练记录不完整：{method}")
        ranks = []
        for index, entry in enumerate(history, 1):
            if not isinstance(entry, dict) or type(entry.get("epoch")) is not int or entry["epoch"] != index:
                raise ValueError(f"训练轮次无效：{method}")
            f1 = entry.get("entity_f1")
            loss = entry.get("validation_loss") if method == "bilstm-crf" else 0
            if (type(f1) not in (int, float) or not 0 <= f1 <= 1
                    or type(loss) not in (int, float) or not isfinite(loss) or loss < 0):
                raise ValueError(f"验证指标无效：{method}")
            ranks.append((f1, -loss))
        best = report.get("best_epoch")
        if type(best) is not int or best != ranks.index(max(ranks)) + 1:
            raise ValueError(f"最佳轮次与验证指标不一致：{method}")
        if method.startswith("macbert-"):
            revision = config.get("encoder_revision")
            checksums = config.get("encoder_sha256")
            if (not isinstance(revision, str) or not revision.strip() or not isinstance(checksums, dict)
                    or not checksums or any(not isinstance(digest, str) or len(digest) != 64
                                           or set(digest) - set(hexdigits) for digest in checksums.values())):
                raise ValueError(f"训练记录缺少编码器版本或文件校验值：{method}")
            if type(report.get("seed")) is not int:
                raise ValueError(f"训练记录缺少随机种子：{method}")
            macbert[method] = {
                "config": {key: value for key, value in config.items() if key not in {"model", "head"}},
                **{key: value for key, value in report.items()
                   if key in {"seed", "device", "hardware", "dependencies"} or key.endswith("_version")},
            }
    if len(macbert) == 2 and macbert["macbert-softmax"] != macbert["macbert-crf"]:
        raise ValueError("两组 MacBERT 的训练条件不一致")


def _development_selection(path, mode, threshold, fingerprint, encoder_revision,
                           expected_manifest_sha256, expected_seed, storage=None):
    from .dev_compare import choose_candidate

    path = Path(path)
    payload = json.loads(path.read_bytes())
    selection = payload.get("selection")
    if not isinstance(selection, dict):
        raise ValueError("开发选型记录缺少选择结果")
    expected = f"macbert_{mode}_{threshold}"
    if selection.get("selected") != expected:
        raise ValueError(f"开发选型与锁定候选不一致：{selection.get('selected')} != {expected}")
    if selection.get("independent_test_seen") is not False:
        raise ValueError("开发选型记录须在未查看独立测试结果前固定")
    if payload.get("protocol") != DEV_PROTOCOL:
        raise ValueError("开发选型记录协议不符")
    if payload.get("development_manifest_sha256") != expected_manifest_sha256:
        raise ValueError("开发选型记录的开发清单摘要与当前语料不符")
    if payload.get("corpus_sha256") != fingerprint["corpus"]:
        raise ValueError("开发选型记录的语料摘要与当前语料不符")
    encoder = payload.get("encoder")
    expected_encoder = fingerprint.get("clause_encoder")
    if (not isinstance(encoder, dict) or not isinstance(expected_encoder, dict)
            or encoder.get("revision") != encoder_revision
            or encoder.get("sha256") != expected_encoder.get("sha256")):
        raise ValueError("开发选型记录的编码器摘要与当前编码器不符")
    expected_head = {
        "encoder_revision": encoder_revision, "pooling": POOLING, "max_length": MAX_LENGTH,
        "C": DEFAULT_C, "pos_weight": DEFAULT_POS_WEIGHT, "max_iter": DEFAULT_MAX_ITER,
        "seed": expected_seed,
    }
    if selection.get("head_config") != expected_head:
        raise ValueError("开发选型记录的条款头配置与当前实现不符")
    candidates = payload.get("candidates")
    if not isinstance(candidates, dict):
        raise ValueError("开发选型记录缺少候选比较结果")
    recomputed = choose_candidate(candidates)
    if (recomputed.get("selected") != selection.get("selected")
            or recomputed.get("selection_pool") != selection.get("selection_pool")):
        raise ValueError("开发选型结果与预先声明的决策规则不符")
    report_relative_path = None
    if storage is not None:
        try:
            report_relative_path = path.resolve().relative_to(Path(storage).resolve()).as_posix()
        except ValueError:
            report_relative_path = None
    return {
        "report_sha256": sha256(path), "run_id": payload.get("run_id"),
        "protocol": payload.get("protocol"),
        "manifest_sha256": payload.get("development_manifest_sha256"),
        "report_relative_path": report_relative_path,
        "selected": selection["selected"], "selection_pool": selection.get("selection_pool"),
        "rule": selection.get("rule"), "limitations": selection.get("limitations"),
        "selected_at_utc": selection.get("selected_at_utc"),
        "owner": selection.get("owner"),
        "previous_independent_report_sha256": selection.get("previous_independent_report_sha256"),
        "head_config": selection.get("head_config"),
        "independent_test_seen": selection.get("independent_test_seen"),
    }


def lock_evaluation(args):
    output = args.storage / "experiments" / args.run_id
    if output.exists():
        raise ValueError(f"实验目录已存在：{output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    runs = dict(zip(METHODS[1:], (args.bilstm_run, args.softmax_run, args.crf_run), strict=True))
    models = {method: args.storage / "models" / method / run for method, run in runs.items()}
    training_reports = training_report_paths(args.storage, runs)
    encoder_dir = args.storage / "cache" / "macbert" / args.encoder_revision
    fingerprint = fingerprints(
        args.dataset, models, training_reports, encoder_dir=encoder_dir,
        encoder_revision=args.encoder_revision,
    )
    validate_training_reports(fingerprint, training_reports)
    hardware = environment(args.device, args.threads)
    dev_manifest, manifest, splits, _, _ = build_development_manifest(args.dataset)
    if manifest["clause_labels"] != list(CLAUSE_LABELS):
        raise ValueError("语料关键条款标签不一致")
    selection = _development_selection(
        args.selection_file, args.clause_mode, args.clause_threshold, fingerprint,
        args.encoder_revision, dev_manifest["manifest_sha256"], manifest["seed"], storage=args.storage,
    )
    train, validation = splits["train"], splits["validation"]
    clause_model = train_macbert_clause_model(
        train, encoder_dir, args.encoder_revision, manifest["seed"], device=args.device,
        threshold=args.clause_threshold,
    )
    classifier = MacBertClauseClassifier(clause_model, encoder_dir, device=args.device)
    validation_clause = evaluate_clauses(
        validation, args.clause_mode, args.clause_threshold, classifier,
    )
    if not validation_clause["overall"]["passes_recall_floor"]:
        raise ValueError(
            f"验证集关键条款召回率未达 {RECALL_FLOOR}，候选召回率：{validation_clause['overall']['recall']}"
        )
    entities = evaluate_methods(validation, models, args.device)
    entity_choice = max(entities, key=lambda method: entities[method]["overall"]["entity_f1"])
    if fingerprint != fingerprints(
        args.dataset, models, training_reports, encoder_dir=encoder_dir,
        encoder_revision=args.encoder_revision,
    ):
        raise ValueError("验证期间评估输入发生变化")
    report = {
        "data": {split: dataset_details(args.dataset, split, documents, manifest) for split, documents in splits.items()},
        "entity_methods": entities,
        "clause_evaluation": {
            "mode": args.clause_mode, "threshold": args.clause_threshold, **validation_clause,
        },
        "development_selection": selection,
    }
    with TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "evaluation"
        stage.mkdir()
        classifier_file = stage / "clause-model.json"
        save_clause_model(classifier_file, clause_model)
        save_json(stage / "validation.json", report)
        clause_model_sha256 = sha256(classifier_file)
        lock = {
            "version": VERSION, "code_commit": code_commit(), "fingerprints": fingerprint,
            "environment": hardware, "entity_model_runs": runs, "selected_entity_model": entity_choice,
            "selected_clause": {"mode": args.clause_mode, "threshold": args.clause_threshold},
            "clause_model_sha256": clause_model_sha256,
            "clause_model": {
                "sha256": clause_model_sha256, "kind": clause_model["kind"],
                "encoder_revision": args.encoder_revision, "encoder_sha256": clause_model["encoder_sha256"],
                "preprocessing": clause_model["preprocessing"], "threshold": args.clause_threshold,
                "head": clause_model["head"], "training": clause_model["training"],
            },
            "development_selection": selection,
            "validation_sha256": sha256(stage / "validation.json"),
            "clause_recall_floor": RECALL_FLOOR, "clause_recall_target": RECALL_TARGET,
        }
        save_json(stage / "lock.json", lock)
        stage.rename(output)
    return {
        "output": str(output), "lock_sha256": sha256(output / "lock.json"), "selected_entity_model": entity_choice,
        "selected_clause": lock["selected_clause"], "validation_clause": validation_clause["overall"],
    }


def evaluate_locked(args):
    from filelock import FileLock, Timeout

    directory = args.storage / "experiments" / args.run_id
    if not directory.is_dir():
        raise ValueError(f"评估实验目录不存在：{directory}")
    try:
        with FileLock(directory / "test.lock", timeout=0):
            return _evaluate_locked(args, directory)
    except Timeout as error:
        raise ValueError("此实验的独立测试正在执行") from error


def _evaluate_locked(args, directory):
    output = directory / "test.json"
    if output.exists():
        raise ValueError("独立测试结果已存在")
    lock_path = directory / "lock.json"
    lock_bytes = lock_path.read_bytes()
    if hash_bytes(lock_bytes).hexdigest() != args.lock_sha256:
        raise ValueError("锁定记录的 SHA-256 不匹配")
    lock = json.loads(lock_bytes)
    if lock["version"] != VERSION:
        raise ValueError("评估锁定记录版本不匹配")
    clause_lock = lock.get("clause_model")
    if not isinstance(clause_lock, dict) or not clause_lock.get("encoder_revision"):
        raise ValueError("锁定记录缺少条款模型配置")
    encoder_revision = clause_lock["encoder_revision"]
    encoder_dir = args.storage / "cache" / "macbert" / encoder_revision
    models = {method: args.storage / "models" / method / run_id(run) for method, run in lock["entity_model_runs"].items()}
    classifier_file = directory / "clause-model.json"
    training_reports = training_report_paths(args.storage, lock["entity_model_runs"])
    selection_lock = lock.get("development_selection")
    dev_manifest, _, _, _, _ = build_development_manifest(args.dataset)

    def verify_selection():
        if (not isinstance(selection_lock, dict)
                or selection_lock.get("manifest_sha256") != dev_manifest["manifest_sha256"]):
            raise ValueError("开发选型清单摘要与锁定配置不符")
        relative = selection_lock.get("report_relative_path")
        if relative:
            report_path = args.storage / relative
            if not report_path.is_file() or sha256(report_path) != selection_lock.get("report_sha256"):
                raise ValueError("开发选型报告与锁定配置不符")

    def verify_inputs():
        if (lock["fingerprints"] != fingerprints(
                args.dataset, models, training_reports, encoder_dir=encoder_dir,
                encoder_revision=encoder_revision)
                or lock["clause_model_sha256"] != sha256(classifier_file)
                or clause_lock.get("sha256") != lock["clause_model_sha256"]
                or clause_lock.get("threshold") != lock["selected_clause"].get("threshold")
                or lock["validation_sha256"] != sha256(directory / "validation.json")
                or args.lock_sha256 != sha256(lock_path)):
            raise ValueError("代码、语料、权重或验证记录与锁定配置不符")
        verify_selection()

    verify_inputs()
    device = lock["environment"]["device"]
    hardware = environment(device, lock["environment"]["threads"])
    if lock["environment"] != hardware:
        raise ValueError("运行环境与锁定配置不符")
    classifier_state = load_clause_model(classifier_file)
    if (classifier_state["encoder_revision"] != encoder_revision
            or classifier_state["encoder_sha256"] != clause_lock.get("encoder_sha256")
            or classifier_state["preprocessing"] != clause_lock.get("preprocessing")
            or classifier_state["threshold"] != lock["selected_clause"].get("threshold")
            or classifier_state["head"] != clause_lock.get("head")
            or classifier_state["training"] != clause_lock.get("training")):
        raise ValueError("条款模型配置与锁定记录不符")
    classifier = MacBertClauseClassifier(classifier_state, encoder_dir, device=device)
    manifest, splits = load_splits(args.dataset, ("test",))
    documents = splits["test"]
    selected = lock["selected_clause"]
    result = {
        "lock_sha256": args.lock_sha256, "environment": hardware,
        "data": dataset_details(args.dataset, "test", documents, manifest),
        "entity_methods": evaluate_methods(documents, models, device), "selected_entity_model": lock["selected_entity_model"],
        "selected_clause": selected,
        "clauses": evaluate_clauses(documents, selected["mode"], selected["threshold"], classifier),
    }
    with TemporaryDirectory(dir=directory) as temp:
        staged = Path(temp) / output.name
        save_json(staged, result)
        verify_inputs()
        # 同卷原子发布完整文件。Windows 重命名拒绝覆盖，POSIX 使用硬链接。
        if os.name == "nt":
            staged.rename(output)
        else:
            os.link(staged, output)
    return {"output": str(output), "clauses": result["clauses"]["overall"], "lock_sha256": args.lock_sha256}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    lock = commands.add_parser("lock", help="只用训练集和验证集选型并锁定")
    common_arguments(lock)
    lock.add_argument("--bilstm-run", required=True, type=run_id)
    lock.add_argument("--softmax-run", required=True, type=run_id)
    lock.add_argument("--crf-run", required=True, type=run_id)
    lock.add_argument("--encoder-revision", required=True)
    lock.add_argument("--selection-file", type=Path, required=True)
    lock.add_argument("--clause-mode", choices=("rules", "classifier", "union"), default="classifier")
    lock.add_argument("--clause-threshold", type=float, choices=(0.5, 0.3, 0.2), default=0.5)
    lock.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    lock.add_argument("--threads", type=int, default=2)
    locked = commands.add_parser("evaluate", help="使用已锁定配置执行独立测试")
    common_arguments(locked)
    locked.add_argument("--lock-sha256", required=True)
    args = parser.parse_args()
    try:
        result = lock_evaluation(args) if args.command == "lock" else evaluate_locked(args)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"运行失败：{error}\n")
    print(json.dumps(result, ensure_ascii=False))
    if args.command == "evaluate" and not result["clauses"]["passes_recall_floor"]:
        sys.exit(2)


if __name__ == "__main__":
    main()
