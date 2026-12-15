import json
from dataclasses import dataclass
from pathlib import Path

import torch
from safetensors.torch import load_model, save_file
from torch import nn
from torch.nn import functional as F
from transformers import BertConfig, BertModel, BertTokenizerFast

from .crf import LinearCRF
from .data import BIO_LABELS, TAG_IDS, center_slices, decode_spans, windows


def encode_characters(tokenizer, text):
    # 逐字符运行分词器的规范化。空白及被规范化移除的字符仍占一个位置。
    encoded = tokenizer(list(text), add_special_tokens=False).input_ids if text else []
    return [pieces[0] if pieces else tokenizer.unk_token_id for pieces in encoded]


@dataclass(frozen=True)
class MacBertBatch:
    input_ids: torch.Tensor
    attention_mask: torch.Tensor
    character_mask: torch.Tensor
    tags: torch.Tensor | None

    def to(self, device):
        return MacBertBatch(
            self.input_ids.to(device), self.attention_mask.to(device),
            self.character_mask.to(device), self.tags.to(device) if self.tags is not None else None,
        )


def batch_windows(tokenizer, rows, tags=None):
    width = max(map(len, rows))
    inputs = []
    attention = []
    characters = []
    for row in rows:
        padding = width - len(row)
        inputs.append([tokenizer.cls_token_id, *row, tokenizer.sep_token_id] + [tokenizer.pad_token_id] * padding)
        attention.append([1] * (len(row) + 2) + [0] * padding)
        characters.append([True] * len(row) + [False] * padding)
    targets = None
    if tags is not None:
        targets = torch.tensor([list(row) + [0] * (width - len(row)) for row in tags], dtype=torch.long)
    return MacBertBatch(torch.tensor(inputs), torch.tensor(attention), torch.tensor(characters), targets)


class MacBertTagger(nn.Module):
    def __init__(self, encoder, head):
        super().__init__()
        if head not in ("softmax", "crf"):
            raise ValueError(f"未知的 MacBERT 输出头 {head}")
        self.encoder = encoder
        self.classifier = nn.Linear(encoder.config.hidden_size, len(BIO_LABELS))
        self.crf = LinearCRF() if head == "crf" else None
        self.head = head

    def forward(self, batch):
        encoded = self.encoder(input_ids=batch.input_ids, attention_mask=batch.attention_mask)
        # 开头的 CLS 固定占一格，其余非正文位置通过 character_mask 排除。
        return self.classifier(encoded.last_hidden_state[:, 1:-1]).float()

    def loss(self, emissions, batch):
        mask = batch.character_mask
        if self.crf is not None:
            # 两种输出头均以有效字符数为分母，避免窗口长度放大梯度。
            return self.crf.loss(emissions, batch.tags, mask) * (len(emissions) / mask.sum())
        return F.cross_entropy(emissions[mask], batch.tags[mask])

    def decode(self, emissions):
        if self.crf is not None:
            emissions = emissions.unsqueeze(0)
            return self.crf.decode(emissions, torch.ones_like(emissions[:, :, 0], dtype=torch.bool))[0]
        return emissions.argmax(dim=1).tolist()


class MacBertPredictor:
    def __init__(self, model, tokenizer, window_size, overlap, batch_size):
        self.model = model
        self.tokenizer = tokenizer
        self.window_size = window_size
        self.overlap = overlap
        self.batch_size = batch_size

    @torch.inference_mode()
    def predict(self, text, offset=0):
        return self.evaluate(text, offset)[0]

    @torch.inference_mode()
    def evaluate(self, text, offset=0, tags=None):
        if not text:
            return [], 0., 0
        device = next(self.model.parameters()).device
        segments = list(windows(text, self.window_size, self.overlap, tags))
        token_ids = encode_characters(self.tokenizer, text)
        predictions = []
        total_loss = 0.
        token_count = 0
        for index in range(0, len(segments), self.batch_size):
            group = segments[index:index + self.batch_size]
            rows = [token_ids[window.start:window.end] for window in group]
            targets = [[TAG_IDS[tag] for tag in window.bio] for window in group] if tags is not None else None
            batch = batch_windows(self.tokenizer, rows, targets).to(device)
            emissions = self.model(batch)
            if targets is not None:
                count = sum(map(len, rows))
                total_loss += self.model.loss(emissions, batch).item() * count
                token_count += count
            predictions.extend(emissions)
        # 逐字符保留靠近窗口中心的预测，再在整段序列上解码实体边界。
        centered = [emission[start:end] for emission, (_, start, end) in
                    zip(predictions, center_slices(segments), strict=True)]
        indices = self.model.decode(torch.cat(centered))
        return decode_spans(text, [BIO_LABELS[index] for index in indices], offset), total_loss, token_count


def save_predictor(predictor, run_path):
    run_path = Path(run_path)
    run_path.mkdir(parents=True, exist_ok=True)
    encoder_dir = run_path / "encoder"
    predictor.model.encoder.config.save_pretrained(encoder_dir)
    predictor.tokenizer.save_pretrained(encoder_dir)
    save_file({name: value.detach().cpu() for name, value in predictor.model.state_dict().items()},
              run_path / "model.safetensors")
    config = dict(model=f"macbert-{predictor.model.head}", labels=BIO_LABELS, window_size=predictor.window_size,
                  overlap=predictor.overlap, batch_size=predictor.batch_size)
    (run_path / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")


def load_predictor(run_path, device="cpu"):
    run_path = Path(run_path)
    config = json.loads((run_path / "config.json").read_text(encoding="utf-8"))
    if config["labels"] != list(BIO_LABELS):
        raise ValueError("权重使用了不同的 BIO 标签表")
    encoder_dir = run_path / "encoder"
    bert_config = BertConfig.from_pretrained(encoder_dir, local_files_only=True)
    tagger = MacBertTagger(BertModel(bert_config, add_pooling_layer=False), config["model"].removeprefix("macbert-"))
    load_model(tagger, run_path / "model.safetensors")
    tokenizer = BertTokenizerFast.from_pretrained(encoder_dir, local_files_only=True)
    return MacBertPredictor(tagger.to(device).eval(), tokenizer, config["window_size"], config["overlap"],
                            config["batch_size"])
