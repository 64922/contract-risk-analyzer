"""基于字符嵌入的 BiLSTM-CRF 要素抽取。"""

import json
from pathlib import Path

from safetensors.torch import load_file
import torch
from torch import nn
from torch.nn.utils.rnn import pack_padded_sequence, pad_packed_sequence, pad_sequence

from .crf import LinearCRF
from .data import BIO_LABELS, TAG_IDS, center_slices, decode_spans, windows


class BiLSTMCRF(nn.Module):
    def __init__(self, vocab_size, embedding_dim, hidden_dim, dropout):
        super().__init__()
        self.embed = nn.Embedding(vocab_size, embedding_dim, padding_idx=0)
        self.lstm = nn.LSTM(embedding_dim, hidden_dim, bidirectional=True, batch_first=True)
        self.dropout = nn.Dropout(dropout)
        self.head = nn.Linear(hidden_dim * 2, len(BIO_LABELS))
        self.crf = LinearCRF()

    def forward(self, inputs, lengths):
        packed = pack_padded_sequence(
            self.dropout(self.embed(inputs)), lengths, batch_first=True, enforce_sorted=False,
        )
        encoded, _ = self.lstm(packed)
        padded, _ = pad_packed_sequence(encoded, batch_first=True)
        return self.head(self.dropout(padded))


def collate(batch, vocab, device):
    chars = [torch.tensor([vocab.get(char, 1) for char in window.text]) for window in batch]
    lengths = torch.tensor([len(char_ids) for char_ids in chars])
    inputs = pad_sequence(chars, batch_first=True).to(device)
    mask = torch.arange(inputs.shape[1], device=device) < lengths.to(device).unsqueeze(1)
    return inputs, lengths, mask


def collate_gold(batch, device):
    return pad_sequence([
        torch.tensor([TAG_IDS[tag] for tag in window.bio]) for window in batch
    ], batch_first=True).to(device)


class Predictor:
    def __init__(self, model, vocab, config, device):
        self.model = model.eval()
        self.vocab = vocab
        self.config = config
        self.device = device

    @torch.inference_mode()
    def predict(self, text, offset=0):
        if not text:
            return []
        segments = list(center_slices(windows(text, self.config["window"], self.config["overlap"])))
        emissions = []
        batch_size = self.config["batch_size"]
        for start in range(0, len(segments), batch_size):
            batch = segments[start:start + batch_size]
            inputs, lengths, _ = collate([segment[0] for segment in batch], self.vocab, self.device)
            scores = self.model(inputs, lengths)
            emissions.extend(scores[row, left:right] for row, (_, left, right) in enumerate(batch))
        scores = torch.cat(emissions).unsqueeze(0)
        mask = torch.ones(scores.shape[:2], dtype=torch.bool, device=scores.device)
        predicted = self.model.crf.decode(scores, mask)[0]
        return decode_spans(text, [BIO_LABELS[tag] for tag in predicted], offset)


def make_model(config, vocab, device):
    return BiLSTMCRF(
        len(vocab) + 2, config["embedding_dim"], config["hidden_dim"], config["dropout"],
    ).to(device)


def load_predictor(run_path, device="cpu"):
    run_path = Path(run_path)
    device = torch.device(device)
    config = json.loads((run_path / "config.json").read_bytes())
    if config["model"] != "bilstm-crf" or config["labels"] != list(BIO_LABELS):
        raise ValueError("模型及 BIO 标签与 BiLSTM-CRF 不符")
    vocab = json.loads((run_path / "vocab.json").read_bytes())
    model = make_model(config, vocab, device)
    model.load_state_dict(load_file(run_path / "weights.safetensors"))
    return Predictor(model, vocab, config, device)
