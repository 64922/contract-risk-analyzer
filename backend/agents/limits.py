"""智能体调用次数、工具调用与时长限制。"""
from dataclasses import dataclass


@dataclass(frozen=True)
class AgentLimits:
    model_calls: int = 0
    tool_calls: int = 0
    timeout_seconds: float = 15.0


# 语义审查最多发起三次模型调用，每次最多三个脱敏片段；依据核验只做本地检索回查。
SEMANTIC_LIMITS = AgentLimits(model_calls=3, tool_calls=4, timeout_seconds=45.0)
# 首次混合检索会在 search 内加载 BGE，Windows 实测冷启动超过 25 秒。
RETRIEVAL_LIMITS = AgentLimits(model_calls=0, tool_calls=6, timeout_seconds=60.0)
VERIFICATION_LIMITS = AgentLimits(model_calls=0, tool_calls=12, timeout_seconds=15.0)
# 条款修订按需单次执行：最多一次模型调用与四次只读工具调用。
REVISION_LIMITS = AgentLimits(model_calls=1, tool_calls=4, timeout_seconds=30.0)
MAX_FRAGMENTS_PER_CALL = 3
MAX_FRAGMENT_CHARS = 400
MAX_TOTAL_FRAGMENT_CHARS = 600
MAX_CITATIONS_PER_FINDING = 2
MAX_QUERY_RESULTS = 3
