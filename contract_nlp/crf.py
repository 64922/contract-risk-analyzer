"""带 BIO 约束的线性链 CRF。"""

import torch
from torch import nn

from .data import BIO_LABELS


class LinearCRF(nn.Module):
    def __init__(self):
        super().__init__()
        count = len(BIO_LABELS)
        self.transitions = nn.Parameter(torch.zeros(count, count))
        self.start = nn.Parameter(torch.zeros(count))
        self.end = nn.Parameter(torch.zeros(count))
        self.register_buffer("valid_start", torch.tensor([
            not tag.startswith("I-") for tag in BIO_LABELS
        ]), persistent=False)
        self.register_buffer("valid_transitions", torch.tensor([
            [not right.startswith("I-") or left[2:] == right[2:] for right in BIO_LABELS]
            for left in BIO_LABELS
        ]), persistent=False)

    def loss(self, emissions, tags, mask):
        emissions = emissions.float()
        transitions = self.transitions.masked_fill(~self.valid_transitions, -torch.inf)
        score = self.start.masked_fill(~self.valid_start, -torch.inf) + emissions[:, 0]
        token_scores = emissions.gather(2, tags.unsqueeze(2)).squeeze(2)
        gold = self.start[tags[:, 0]] + token_scores[:, 0]
        for index in range(1, emissions.shape[1]):
            candidates = score.unsqueeze(2) + transitions
            updated = candidates.logsumexp(dim=1) + emissions[:, index]
            active = mask[:, index]
            score = torch.where(active.unsqueeze(1), updated, score)
            step = self.transitions[tags[:, index - 1], tags[:, index]] + token_scores[:, index]
            gold = gold + torch.where(active, step, 0.0)
        last = tags.gather(1, (mask.sum(dim=1, keepdim=True) - 1)).squeeze(1)
        return ((score + self.end).logsumexp(dim=1) - gold - self.end[last]).mean()

    def decode(self, emissions, mask):
        emissions = emissions.float()
        transitions = self.transitions.masked_fill(~self.valid_transitions, -torch.inf)
        score = self.start.masked_fill(~self.valid_start, -torch.inf) + emissions[:, 0]
        previous_tags = []
        for index in range(1, emissions.shape[1]):
            candidates = score.unsqueeze(2) + transitions
            updated, previous = candidates.max(dim=1)
            score = torch.where(mask[:, index:index + 1], updated + emissions[:, index], score)
            previous_tags.append(previous)
        last_tags = (score + self.end).argmax(dim=1).tolist()
        lengths = mask.sum(dim=1).tolist()
        history = torch.stack(previous_tags, dim=1).tolist() if previous_tags else []
        paths = []
        for row, (last, length) in enumerate(zip(last_tags, lengths, strict=True)):
            path = [last]
            for index in range(length - 2, -1, -1):
                path.append(history[row][index][path[-1]])
            paths.append(path[::-1])
        return paths
