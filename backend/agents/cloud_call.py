"""受控云端模型调用：保留超时、取消轮询与异常语义。"""
import asyncio
from time import monotonic

from .tools import AgentSignal


async def complete_guarded(
    client, operation, fragments, sensitive, timeout: float, poll_control,
    *, cancel_message: str = "审查已取消。",
):
    task = asyncio.create_task(client.complete(operation, fragments, sensitive))
    started = monotonic()
    try:
        while not task.done():
            if poll_control is not None:
                poll_control()
            if monotonic() - started > timeout:
                task.cancel()
                try:
                    await task
                except BaseException:
                    pass
                return None, "timeout"
            await asyncio.wait({task}, timeout=0.05)
    except BaseException:
        if not task.done():
            task.cancel()
            try:
                await task
            except BaseException:
                pass
        raise
    try:
        return task.result(), None
    except AgentSignal:
        raise
    except asyncio.CancelledError:
        raise AgentSignal("cancelled", cancel_message) from None
    except Exception:
        return None, "request_failed"
