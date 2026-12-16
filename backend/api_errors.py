"""API 统一错误详情结构，避免各路由重复拼装 message/code/retryable/trace_id。"""
from uuid import uuid4

from fastapi import HTTPException


def error_detail(
    message: str, *, retryable: bool = True, code: str | None = None,
    trace_id: str | None = None, detail: str | None = None,
) -> dict:
    payload = {
        "message": message, "retryable": bool(retryable),
        "trace_id": trace_id or str(uuid4()),
    }
    if code is not None:
        payload["code"] = code
    if detail is not None:
        payload["detail"] = detail
    return payload


def failure(
    status: int, message: str, *, retryable: bool = True, code: str | None = None,
    trace_id: str | None = None, detail: str | None = None,
) -> HTTPException:
    return HTTPException(
        status, detail=error_detail(
            message, retryable=retryable, code=code, trace_id=trace_id, detail=detail,
        ),
    )
