"""智能体白名单工具注册、调用次数与截止时间控制及无正文审计。"""
from time import monotonic


class AgentSignal(Exception):
    """请求取消、服务停止等需要中断当前审查的控制信号。"""

    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class AgentToolError(Exception):
    pass


class ToolNotAllowed(AgentToolError):
    pass


class ToolLimitExceeded(AgentToolError):
    pass


class AgentDeadlineExceeded(AgentToolError):
    pass


class AgentToolbox:
    """只允许白名单工具，记录不含合同正文和参数文本的审计元数据。"""

    def __init__(self, agent: str, tools: dict, *, max_calls: int, deadline: float,
                 audit: list[dict] | None = None):
        self.agent = agent
        self.tools = dict(tools)
        self.max_calls = int(max_calls)
        self.deadline = float(deadline)
        self.audit = audit if audit is not None else []
        self.calls = 0

    def _record(self, tool: str, status: str, started: float, result_count: int = 0) -> None:
        self.audit.append({
            "kind": "tool", "agent": self.agent, "seq": self.calls, "tool": tool,
            "status": status, "elapsed_ms": max(0, round((monotonic() - started) * 1000)),
            "result_count": int(result_count),
        })

    def call(self, name: str, **kwargs):
        started = monotonic()
        if name not in self.tools:
            self._record(name, "denied", started)
            raise ToolNotAllowed(f"当前智能体未获授权调用工具 {name}")
        if monotonic() > self.deadline:
            self._record(name, "timeout", started)
            raise AgentDeadlineExceeded("智能体超出总时长限制")
        if self.calls >= self.max_calls:
            self._record(name, "limit", started)
            raise ToolLimitExceeded(f"智能体工具调用次数已达上限 {self.max_calls}")
        self.calls += 1
        started = monotonic()
        try:
            result = self.tools[name](**kwargs)
        except BaseException:
            self._record(name, "error", started)
            raise
        count = len(result) if isinstance(result, (list, tuple, set, dict)) else 1
        if monotonic() > self.deadline:
            self._record(name, "timeout", started, count)
            raise AgentDeadlineExceeded("智能体超出总时长限制")
        self._record(name, "ok", started, count)
        return result
