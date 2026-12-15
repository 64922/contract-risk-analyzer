import argparse
import json
import math
import random
from pathlib import Path
from time import perf_counter

import torch
import transformers
from transformers import BertModel, BertTokenizerFast, get_linear_schedule_with_warmup

from .__main__ import code_commit, common_arguments
from .data import BIO_LABELS, TAG_IDS, decode_spans, load_splits, metrics, sha256, windows
from .macbert import MacBertPredictor, MacBertTagger, batch_windows, encode_characters, save_predictor


def training_rows(documents, tokenizer, size, overlap):
    rows = []
    for document in documents:
        for clause in document["clauses"]:
            token_ids = encode_characters(tokenizer, clause["text"])
            for window in windows(clause["text"], size, overlap, clause["bio"]):
                rows.append((token_ids[window.start:window.end], [TAG_IDS[tag] for tag in window.bio]))
    return rows


def train_epoch(predictor, rows, args, epoch, device, optimizer, scheduler, scaler):
    model = predictor.model.train()
    order = list(range(len(rows)))
    random.Random(args.seed + epoch).shuffle(order)
    total_loss = 0.
    total_characters = 0
    group_size = args.batch_size * args.accumulation
    for start in range(0, len(order), group_size):
        group = order[start:start + group_size]
        group_characters = sum(len(rows[index][0]) for index in group)
        optimizer.zero_grad(set_to_none=True)
        for position in range(0, len(group), args.batch_size):
            batch_ids = group[position:position + args.batch_size]
            inputs, tags = zip(*(rows[index] for index in batch_ids))
            count = sum(map(len, inputs))
            batch = batch_windows(predictor.tokenizer, inputs, tags).to(device)
            with torch.autocast(device.type, dtype=torch.float16, enabled=scaler.is_enabled()):
                emissions = model(batch)
            # CRF 和交叉熵保持 float32，按累积组的总字符数加权。
            loss = model.loss(emissions, batch)
            scaler.scale(loss * (count / group_characters)).backward()
            total_loss += loss.detach().item() * count
            total_characters += count
        scaler.unscale_(optimizer)
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        scale = scaler.get_scale()
        scaler.step(optimizer)
        scaler.update()
        if scaler.get_scale() >= scale:
            scheduler.step()
    return total_loss / total_characters


@torch.inference_mode()
def validate(predictor, documents, device):
    predictor.model.eval()
    pairs = []
    total_loss = 0.
    count = 0
    for document in documents:
        for clause in document["clauses"]:
            with torch.autocast(device.type, dtype=torch.float16, enabled=device.type == "cuda"):
                predicted, loss, characters = predictor.evaluate(clause["text"], clause["start"], clause["bio"])
            pairs.append((decode_spans(clause["text"], clause["bio"], clause["start"]), predicted))
            total_loss += loss
            count += characters
    return {"validation_loss": total_loss / count, **metrics(pairs)}


def train(args):
    model_name = f"macbert-{args.head}"
    run_dir = args.storage / "models" / model_name / args.run_id
    experiment_dir = args.storage / "experiments" / args.run_id
    if run_dir.exists() or experiment_dir.exists():
        raise FileExistsError(f"运行编号已存在：{args.run_id}")
    manifest, splits = load_splits(args.dataset)
    device = torch.device(args.device)
    cuda = device.type == "cuda"
    torch.manual_seed(args.seed)
    tokenizer = BertTokenizerFast.from_pretrained(args.encoder, local_files_only=True)
    encoder = BertModel.from_pretrained(args.encoder, local_files_only=True, add_pooling_layer=False)
    if args.window_size + 2 > encoder.config.max_position_embeddings:
        raise ValueError("窗口与两个特殊标记的总长度超过编码器的位置上限")
    if cuda:
        encoder.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model = MacBertTagger(encoder, args.head).to(device)
    predictor = MacBertPredictor(model, tokenizer, args.window_size, args.overlap, args.batch_size)
    rows = training_rows(splits["train"], tokenizer, args.window_size, args.overlap)
    if not rows or not any(document["clauses"] for document in splits["validation"]):
        raise ValueError("训练集和验证集均须包含标准条款")
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.learning_rate, fused=cuda)
    steps = math.ceil(len(rows) / (args.batch_size * args.accumulation)) * args.epochs
    scheduler = get_linear_schedule_with_warmup(optimizer, round(steps * .1), steps)
    scaler = torch.amp.GradScaler(device.type, enabled=cuda)
    experiment_dir.mkdir(parents=True, exist_ok=False)
    config = {"model": model_name, "labels": BIO_LABELS, "encoder_revision": args.encoder_revision,
              "encoder_sha256": {path.name: sha256(path) for path in sorted(args.encoder.iterdir()) if path.is_file()},
              "epochs": args.epochs, "learning_rate": args.learning_rate, "batch_size": args.batch_size,
              "accumulation": args.accumulation, "window_size": args.window_size, "overlap": args.overlap,
              "precision": "amp-fp16" if cuda else "fp32", "gradient_checkpointing": cuda,
              "optimizer": "AdamW", "schedule": "linear", "warmup_steps": round(steps * .1),
              "training_windows": len(rows), "gradient_clip_norm": 1.0}
    report = {"model": model_name, "run_id": args.run_id, "seed": args.seed, "device": str(device),
              "hardware": torch.cuda.get_device_name(device) if cuda else "CPU",
              "torch_version": torch.__version__, "transformers_version": transformers.__version__,
              "dataset_version": manifest["dataset_version"], "manifest_sha256": sha256(args.dataset / "manifest.json"),
              "code_commit": code_commit(),
              "config": config, "epochs": []}
    best_f1 = -1.
    # CRF 参数初始化不能改变两组后续的随机序列。
    torch.manual_seed(args.seed)
    for epoch in range(1, args.epochs + 1):
        if cuda:
            torch.cuda.reset_peak_memory_stats(device)
        start = perf_counter()
        train_loss = train_epoch(predictor, rows, args, epoch, device, optimizer, scheduler, scaler)
        validation = validate(predictor, splits["validation"], device)
        if not math.isfinite(train_loss) or not math.isfinite(validation["validation_loss"]):
            raise RuntimeError(f"第 {epoch} 轮出现非有限损失")
        entry = {"epoch": epoch, "train_loss": train_loss, **validation, "elapsed_seconds": perf_counter() - start,
                 "peak_vram_bytes": torch.cuda.max_memory_allocated(device) if cuda else None,
                 "peak_reserved_vram_bytes": torch.cuda.max_memory_reserved(device) if cuda else None}
        report["epochs"].append(entry)
        if validation["entity_f1"] > best_f1:
            best_f1 = validation["entity_f1"]
            save_predictor(predictor, run_dir)
            report["best_epoch"] = epoch
            report["weights_sha256"] = sha256(run_dir / "model.safetensors")
        pending = experiment_dir / "metrics.tmp"
        pending.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        pending.replace(experiment_dir / "metrics.json")
        print(json.dumps(entry, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description="从同一份本地 MacBERT 编码器微调字符级实体识别模型")
    common_arguments(parser)
    parser.add_argument("--encoder", type=Path, required=True)
    parser.add_argument("--encoder-revision", required=True)
    parser.add_argument("--head", choices=("softmax", "crf"), required=True)
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--epochs", type=int, default=6)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--accumulation", type=int, default=2)
    parser.add_argument("--window-size", type=int, default=128)
    parser.add_argument("--overlap", type=int, default=32)
    parser.add_argument("--learning-rate", type=float, default=3e-5)
    parser.add_argument("--seed", type=int, default=20261214)
    args = parser.parse_args()
    if min(args.epochs, args.batch_size, args.accumulation, args.window_size) < 1:
        parser.error("轮次、批大小、累积次数和窗口长度必须大于零")
    if not 0 <= args.overlap < args.window_size or not math.isfinite(args.learning_rate) or args.learning_rate <= 0:
        parser.error("重叠长度必须小于窗口长度且非负，学习率必须是有限正数")
    train(args)


if __name__ == "__main__":
    main()
