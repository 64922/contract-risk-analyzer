"""审查工作流的快照、控制与 SSE 重放接口。"""
import asyncio
from copy import deepcopy
import json
from time import monotonic
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend.models import Workflow, WorkflowEvent
from backend.workflow import (
    ACTIVE, MAX_ATTEMPTS, TERMINAL, QueueFull,
    check_capacity, empty_node, now, publish,
)


def workflow_error(status, message):
    return HTTPException(status, detail={
        "message": message, "retryable": status == 503, "trace_id": str(uuid4()),
    })


def find_workflow(db, review_id):
    workflow = db.get(Workflow, str(review_id))
    if workflow is None:
        raise workflow_error(404, "找不到审查任务，请返回工作台。")
    return workflow


def workflow_router(worker):
    router = APIRouter(prefix="/api/reviews/{review_id}/workflow")

    def snapshot(review_id):
        with Session(worker.engine) as db:
            return find_workflow(db, review_id).snapshot

    @router.get("")
    def get_snapshot(review_id: UUID):
        return snapshot(review_id)

    def updates(review_id, cursor):
        with Session(worker.engine) as db:
            workflow = db.get(Workflow, review_id)
            if workflow is None:
                return None, ()
            rows = db.execute(
                select(WorkflowEvent.sequence, WorkflowEvent.snapshot)
                .where(WorkflowEvent.review_id == review_id, WorkflowEvent.sequence > cursor)
                .order_by(WorkflowEvent.sequence)
            ).all()
            return workflow.snapshot, rows

    @router.get("/events")
    async def stream(review_id: UUID, request: Request,
                     last_event_id: Annotated[str | None, Header()] = None):
        current = await run_in_threadpool(snapshot, review_id)
        # 无效游标从头重放；既有浏览器在重连时发送最后收到的事件编号。
        cursor = int(last_event_id) if last_event_id and last_event_id.isascii() and last_event_id.isdigit() and len(last_event_id) <= 9 else 0
        if cursor > current["sequence"]:
            cursor = 0

        async def generate():
            last_message = monotonic()
            position = cursor
            while not await request.is_disconnected():
                latest, rows = await run_in_threadpool(updates, str(review_id), position)
                if latest is None:
                    return
                for position, event in rows:
                    yield f"id: {position}\nevent: workflow\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
                    last_message = monotonic()
                if latest["status"] in TERMINAL and latest["sequence"] <= position:
                    # 历史重放也可能出现失败事件，仅当前序列的终态结束连接。
                    yield "event: settled\ndata: {}\n\n"
                    return
                if monotonic() - last_message > 10:
                    yield ": heartbeat\n\n"
                    last_message = monotonic()
                await asyncio.sleep(0.1)

        return StreamingResponse(generate(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @router.put("/cancel")
    def cancel(review_id: UUID):
        with worker.transaction() as db:
            workflow = find_workflow(db, review_id)
            if workflow.status == "queued":
                worker.end(db, workflow, "cancelled", "审查已取消。")
            elif workflow.status == "running":
                publish(db, workflow, deepcopy(workflow.snapshot), "cancelling")
            return workflow.snapshot

    @router.put("/retries/{attempt}")
    def retry(review_id: UUID, attempt: int):
        with worker.transaction() as db:
            workflow = find_workflow(db, review_id)
            snapshot = deepcopy(workflow.snapshot)
            current = snapshot["attempt"]
            if attempt == current and current > 1:
                return snapshot
            if workflow.status in ACTIVE or not snapshot["retryable"] or attempt != current + 1 or attempt > MAX_ATTEMPTS:
                raise workflow_error(409, "当前任务无法重试，或已达到重试上限。")
            try:
                check_capacity(db)
            except QueueFull as error:
                raise workflow_error(503, "本机审查队列已满，请稍后重试。") from error
            snapshot["attempt"] = attempt
            failed = {name for name, node in snapshot["nodes"].items() if node["status"] == "failed"}
            reset = set(failed)
            if "semantics" in failed:
                reset |= {"merge", "retrieval", "verification", "result"}
            if "merge" in failed:
                reset |= {"result"}
            if "retrieval" in failed:
                reset |= {"verification", "result"}
            if "verification" in failed:
                reset |= {"result"}
            for name in reset:
                snapshot["nodes"][name] = empty_node()
            workflow.queued_at = now()
            publish(db, workflow, snapshot, "queued")
            return snapshot

    return router
