"""以冻结训练集拟合模型，并在验证集选择最佳轮次。"""

import json
import os
import platform
import random
from time import perf_counter

from .data import BIO_LABELS, decode_spans, load_splits, metrics, sha256, windows


def positive_integer(value):
    result = int(value)
    if result <= 0:
        raise ValueError("须大于零")
    return result


def add_training_arguments(parser):
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    parser.add_argument("--seed", type=int, default=20261214)
    parser.add_argument("--epochs", type=positive_integer, default=12)
    parser.add_argument("--batch-size", type=positive_integer, default=32)
    parser.add_argument("--embedding-dim", type=positive_integer, default=64)
    parser.add_argument("--hidden-dim", type=positive_integer, default=64)
    parser.add_argument("--dropout", type=float, default=0.1)
    parser.add_argument("--learning-rate", type=float, default=0.003)
    parser.add_argument("--window", type=positive_integer, default=128)
    parser.add_argument("--overlap", type=int, default=24)


def dataset_windows(clauses, config):
    return sorted(
        (window for clause in clauses for window in windows(
            clause["text"], config["window"], config["overlap"], clause["bio"],
        )),
        key=lambda window: len(window.text),
    )


def batches(examples, size, randomizer=None):
    examples = [examples[start:start + size] for start in range(0, len(examples), size)]
    if randomizer is not None:
        randomizer.shuffle(examples)
    return examples


def train(args, code_commit, save_json):
    if not 0 <= args.dropout < 1 or not 0 < args.learning_rate < float("inf"):
        raise ValueError("dropout 或学习率无效")
    if not 0 <= args.overlap < args.window:
        raise ValueError("窗口重叠长度无效")
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    import torch
    from safetensors.torch import save_file

    from .bilstm import Predictor, collate, collate_gold, load_predictor, make_model

    model_name = "bilstm-crf"
    model_dir = args.storage / "models" / model_name / args.run_id
    experiment = args.storage / "experiments" / args.run_id
    if model_dir.exists() or experiment.exists():
        raise ValueError("运行编号已存在")
    if args.device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("请求了 CUDA，但 PyTorch 无法使用 CUDA")
    device = torch.device(args.device)
    torch.set_num_threads(2)
    torch.use_deterministic_algorithms(True)
    torch.manual_seed(args.seed)
    randomizer = random.Random(args.seed)

    config = {
        "model": model_name, "labels": list(BIO_LABELS),
        **{key: getattr(args, key) for key in (
            "seed", "epochs", "batch_size", "embedding_dim", "hidden_dim", "dropout",
            "learning_rate", "window", "overlap",
        )},
    }
    manifest, splits = load_splits(args.dataset)
    training = [clause for doc in splits["train"] for clause in doc["clauses"]]
    validation = [clause for doc in splits["validation"] for clause in doc["clauses"]]
    vocab = {char: index for index, char in enumerate(
        sorted({char for clause in training for char in clause["text"]}), start=2,
    )}
    model = make_model(config, vocab, device)
    optimizer = torch.optim.Adam(model.parameters(), lr=args.learning_rate)
    train_windows = dataset_windows(training, config)
    validation_windows = dataset_windows(validation, config)
    model_dir.mkdir(parents=True)
    experiment.mkdir(parents=True)
    weights = model_dir / "weights.safetensors"
    save_json(model_dir / "config.json", config)
    save_json(model_dir / "vocab.json", vocab)

    def run_epoch(examples, training):
        model.train(training)
        total = torch.zeros((), device=device)
        offsets = batches(examples, args.batch_size, randomizer if training else None)
        with torch.set_grad_enabled(training):
            for batch in offsets:
                inputs, lengths, mask = collate(batch, vocab, device)
                scores = model(inputs, lengths)
                loss = model.crf.loss(scores, collate_gold(batch, device), mask)
                if training:
                    optimizer.zero_grad(set_to_none=True)
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=5.0)
                    optimizer.step()
                total += loss.detach() * len(batch)
        return total.item() / len(examples)

    @torch.inference_mode()
    def score_validation():
        # 常规条款在同一批解码，跨窗口条款沿完整序列解码。
        short = sorted(
            (clause for clause in validation if len(clause["text"]) <= args.window),
            key=lambda clause: len(clause["text"]),
        )
        for batch in batches(short, args.batch_size):
            sequences = [next(windows(clause["text"], args.window, args.overlap)) for clause in batch]
            inputs, lengths, mask = collate(sequences, vocab, device)
            decoded = model.crf.decode(model(inputs, lengths), mask)
            for clause, path in zip(batch, decoded, strict=True):
                yield clause["entities"], decode_spans(
                    clause["text"], [BIO_LABELS[tag] for tag in path], clause["start"],
                )
        predictor = Predictor(model, vocab, config, device)
        for clause in validation:
            if len(clause["text"]) > args.window:
                yield clause["entities"], predictor.predict(clause["text"], clause["start"])

    history = []
    best = None
    for epoch in range(1, args.epochs + 1):
        if device.type == "cuda":
            torch.cuda.reset_peak_memory_stats(device)
        began = perf_counter()
        train_loss = run_epoch(train_windows, True)
        validation_loss = run_epoch(validation_windows, False)
        if not 0 <= train_loss < float("inf") or not 0 <= validation_loss < float("inf"):
            raise RuntimeError("训练或验证损失无效")
        entry = {
            "epoch": epoch, "train_loss": train_loss, "validation_loss": validation_loss,
            **metrics(score_validation()), "elapsed_seconds": perf_counter() - began,
            "peak_vram_bytes": torch.cuda.max_memory_allocated(device) if device.type == "cuda" else None,
            "peak_reserved_bytes": torch.cuda.max_memory_reserved(device) if device.type == "cuda" else None,
        }
        history.append(entry)
        rank = (entry["entity_f1"], -validation_loss)
        if best is None or rank > best[0]:
            best = (rank, epoch)
            # cuDNN 将 LSTM 权重展平到同一块存储，保存时独立复制每个张量。
            save_file({
                name: tensor.detach().to(device="cpu", copy=True).contiguous()
                for name, tensor in model.state_dict().items()
            }, weights)
        with (experiment / "epochs.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")

    sample = "甲方应于2027年2月3日支付人民币8600元，逾期按5%赔偿。"
    reloaded = load_predictor(model_dir, device=str(device))
    spans = reloaded.predict(sample)
    if any(sample[span["start"]:span["end"]] != span["text"] for span in spans):
        raise RuntimeError("重新加载后的要素偏移无法回查")
    result = {
        "model": model_name, "dataset_version": manifest["dataset_version"],
        "manifest_sha256": sha256(args.dataset / "manifest.json"), "code_commit": code_commit(),
        "seed": args.seed, "device": str(device), "torch_version": torch.__version__,
        "hardware": torch.cuda.get_device_name(device) if device.type == "cuda" else platform.processor(),
        "config": config, "epochs": history, "best_epoch": best[1],
        "weights_sha256": sha256(weights), "reload_example": {"text": sample, "spans": spans},
        "train_documents": len(splits["train"]), "validation_documents": len(splits["validation"]),
    }
    save_json(experiment / "metrics.json", result)
    return result
