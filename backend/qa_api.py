"""合同问答历史、SSE 提问与取消接口。"""
from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from backend.api_errors import failure
from backend.qa import QaDocumentUnavailable, QaReviewNotFound, QaService
from backend.qa_retrieval import normalize_question


logger = logging.getLogger(__name__)


def qa_router(service: QaService) -> APIRouter:
    router = APIRouter(prefix="/api/reviews/{review_id}/qa")

    @router.get("")
    def read_history(review_id: UUID):
        view = service.history(str(review_id))
        if view is None:
            raise failure(404, "找不到审查记录，请返回工作台。")
        return view

    @router.post("/questions")
    async def ask_question(review_id: UUID, request: Request):
        key = str(review_id)
        try:
            payload = await request.json()
        except Exception:
            raise failure(
                422, "请输入有效的合同问题。", code="invalid_question", retryable=False,
            ) from None
        if not isinstance(payload, dict) or set(payload) != {"question"}:
            raise failure(
                422, "请输入有效的合同问题，不要包含额外字段。",
                code="invalid_question", retryable=False,
            )
        try:
            normalize_question(payload.get("question"))
        except ValueError as error:
            raise failure(
                422, str(error), code="invalid_question", retryable=False,
            ) from None
        try:
            _message, job = service.create_question(key, payload.get("question"))
        except QaReviewNotFound:
            raise failure(404, "找不到审查记录，请返回工作台。") from None
        except QaDocumentUnavailable:
            raise failure(404, "合同不可用，无法开始合同问答。") from None
        except ValueError as error:
            raise failure(
                422, str(error), code="invalid_question", retryable=False,
            ) from None
        return StreamingResponse(
            service.stream_answer(job, request),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    @router.put("/messages/{message_id}/cancel")
    def cancel_question(review_id: UUID, message_id: str):
        view = service.cancel_message(str(review_id), message_id)
        if view is None:
            raise failure(404, "找不到该审查记录中的问答消息。")
        return view

    return router
