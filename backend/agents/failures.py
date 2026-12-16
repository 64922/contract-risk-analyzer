"""智能体共享失败原因归一与文案选择。"""
BUDGET_REASONS = frozenset({"budget_unavailable", "budget_exhausted"})


def normalize_reason(reason: str, *, unavailable: str = "unavailable") -> str:
    return unavailable if reason in BUDGET_REASONS else reason


def message_for(messages: dict[str, str], reason: str, fallback: str = "request_failed") -> str:
    return messages.get(reason, messages.get(fallback, fallback))
