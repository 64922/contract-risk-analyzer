"""合同智能问答服务：本机检索、受控云端调用、引用校验、SSE 与取消。"""
from __future__ import annotations

import asyncio
from copy import deepcopy
import json
import logging
import math
from pathlib import Path
from threading import Event, Lock
from time import monotonic

from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from backend.cloud import Operation, SensitiveValues
from backend.cloud.service import build_cloud_client
from backend.document_structure import text_structure
from backend.knowledge_runtime import KnowledgeRepository
from backend.models import Document, Review
from backend.qa_answer import (
    cloud_failure_spec, cloud_success_spec, disabled_spec, insufficient_spec,
    local_fact_spec, retrieval_failure_spec, unsafe_fragments_spec,
)
from backend.qa_retrieval import local_retrieval, normalize_question, select_outbound_fragments
from backend.sensitive import review_sensitive_values
from backend.qa_store import (
    TERMINAL, cancel_message_atomic, checkpoint_message, create_message, finalize_message,
    list_messages, now, read_message, recover_interrupted,
)


logger = logging.getLogger(__name__)


class QaReviewNotFound(Exception):
    """当前审查任务不存在。"""


class QaDocumentUnavailable(Exception):
    """当前审查任务对应的合同不可用。"""


class QaJob:
    def __init__(
        self, *, review_id: str, message_id: str, sequence: int, created_at: str,
        question: str, cloud_enabled: bool, contract_type: str, body: str, parsed: dict,
        sensitive: SensitiveValues,
    ):
        self.review_id = review_id
        self.message_id = message_id
        self.sequence = sequence
        self.created_at = created_at
        self.question = question
        self.cloud_enabled = cloud_enabled
        self.contract_type = contract_type
        self.body = body
        self.parsed = parsed
        self.sensitive = sensitive
        self.cancel = Event()
        self.finished = Event()


def _chunks(text: str, size: int) -> list[str]:
    return [text[index:index + size] for index in range(0, len(text), size)] or [""]


class QaService:
    def __init__(self, worker, *, chunk_delay: float = 0.01, chunk_size: int = 24):
        if not isinstance(chunk_delay, (int, float)) or isinstance(chunk_delay, bool):
            raise ValueError("问答流式间隔必须是非负数字")
        if not math.isfinite(float(chunk_delay)) or float(chunk_delay) < 0 or float(chunk_delay) > 1:
            raise ValueError("问答流式间隔必须在 0 到 1 秒之间")
        if not isinstance(chunk_size, int) or isinstance(chunk_size, bool) or not 1 <= chunk_size <= 400:
            raise ValueError("问答流式分块长度必须在 1 到 400 之间")
        self.worker = worker
        self.chunk_delay = float(chunk_delay)
        self.chunk_size = chunk_size
        self.knowledge = KnowledgeRepository(
            Path(worker.knowledge_root), embedder=worker.knowledge_embedder,
        )
        self._jobs: dict[str, QaJob] = {}
        self._jobs_lock = Lock()

    # ---- 检索器与任务登记 ----
    def _get_searcher(self):
        return self.knowledge.get()

    def _register(self, job: QaJob) -> None:
        with self._jobs_lock:
            self._jobs[job.message_id] = job

    def _unregister(self, job: QaJob) -> None:
        with self._jobs_lock:
            if self._jobs.get(job.message_id) is job:
                self._jobs.pop(job.message_id, None)

    def recover_interrupted(self) -> int:
        count = recover_interrupted(self.worker.engine)
        if count:
            logger.info("合同问答服务重启，标记未完成回答 count=%s", count)
        return count

    # ---- 查询与创建 ----
    def history(self, review_id: str) -> dict | None:
        with Session(self.worker.engine) as db:
            review = db.get(Review, review_id)
            if review is None:
                return None
            cloud_enabled = bool(review.cloud_enabled)
        return {
            "status": "available",
            "review_id": review_id,
            "cloud_enabled": cloud_enabled,
            "messages": list_messages(self.worker.engine, review_id),
        }

    def create_question(self, review_id: str, raw_question: object) -> tuple[dict, QaJob]:
        question = normalize_question(raw_question)
        with Session(self.worker.engine) as db:
            review = db.get(Review, review_id)
            if review is None:
                raise QaReviewNotFound("找不到审查记录")
            document = db.scalar(
                select(Document).options(defer(Document.original)).where(Document.id == review.document_id)
            )
            if document is None:
                raise QaDocumentUnavailable("合同不可用")
            cloud_enabled = bool(review.cloud_enabled)
            contract_type = review.contract_type
            body = document.body
            parsed = document.parsed or text_structure(body, legacy=True)
            sensitive = review_sensitive_values(review)
        message = create_message(
            self.worker.engine, review_id, question, cloud_enabled=cloud_enabled,
        )
        if message is None:
            raise QaReviewNotFound("找不到审查记录")
        job = QaJob(
            review_id=review_id, message_id=message["id"], sequence=message["sequence"],
            created_at=message["created_at"], question=question, cloud_enabled=cloud_enabled,
            contract_type=contract_type, body=body, parsed=parsed, sensitive=sensitive,
        )
        self._register(job)
        return message, job

    def cancel_message(self, review_id: str, message_id: str) -> dict | None:
        view = read_message(self.worker.engine, review_id, message_id)
        if view is None:
            return None
        if view["status"] in TERMINAL:
            return view
        with self._jobs_lock:
            job = self._jobs.get(message_id)
        if job is not None and job.review_id == review_id:
            job.cancel.set()
            job.finished.wait(timeout=5.0)
            latest = read_message(self.worker.engine, review_id, message_id)
            if latest is not None and latest["status"] in TERMINAL:
                return latest
        # 生成器未在等待时间内收尾时按数据库最新进度原子取消；后续生成器写入会被终态条件拦截。
        cancelled = cancel_message_atomic(self.worker.engine, review_id, message_id)
        return cancelled or read_message(self.worker.engine, review_id, message_id)

    # ---- SSE 流式回答 ----
    @staticmethod
    async def _cancel_task(task: asyncio.Task | None) -> None:
        if task is None or task.done():
            return
        task.cancel()
        try:
            await task
        except BaseException:
            pass

    async def stream_answer(self, job: QaJob, request):
        event_seq = 0

        def frame(name: str, data: dict) -> str:
            nonlocal event_seq
            event_seq += 1
            return f"id: {event_seq}\nevent: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        state = {
            "mode": "local", "partial": "", "answer": None, "citations": [],
            "notice": "", "error": None, "evidence_status": None, "review_required": False,
            "rejected": {"count": 0, "reasons": {}}, "retrieval": None,
            "audit": [], "model_calls": 0,
        }
        persisted = False
        cloud_task: asyncio.Task | None = None
        retrieval_task: asyncio.Task | None = None

        def payload_updates() -> dict:
            return {
                "mode": state["mode"], "cloud_enabled": job.cloud_enabled,
                "evidence_status": state["evidence_status"],
                "review_required": state["review_required"],
                "notice": state["notice"], "error": state["error"],
                "retrieval": state["retrieval"],
                "rejected_citations": state["rejected"],
                "audit": state["audit"], "model_calls": state["model_calls"],
            }

        def current_answer() -> str:
            return state["answer"] if state["answer"] is not None else state["partial"]

        def fallback_view(view: dict | None, status: str, answer: str) -> dict:
            if view is not None:
                return view
            timestamp = now()
            return {
                "id": job.message_id, "review_id": job.review_id, "sequence": job.sequence,
                "question": job.question, "answer": answer, "status": status,
                "mode": state["mode"], "cloud_enabled": job.cloud_enabled,
                "evidence_status": state["evidence_status"],
                "review_required": state["review_required"],
                "notice": state["notice"], "citations": deepcopy(state["citations"]),
                "rejected_citations": deepcopy(state["rejected"]),
                "error": deepcopy(state["error"]), "retrieval": deepcopy(state["retrieval"]),
                "audit": deepcopy(state["audit"]), "model_calls": state["model_calls"],
                "created_at": job.created_at, "updated_at": timestamp, "completed_at": timestamp,
            }

        def checkpoint() -> None:
            checkpoint_message(
                self.worker.engine, job.review_id, job.message_id,
                answer=current_answer(), citations=state["citations"],
                payload_updates=payload_updates(),
            )

        def finalize(status: str) -> dict:
            nonlocal persisted
            answer = current_answer()
            view = finalize_message(
                self.worker.engine, job.review_id, job.message_id,
                status=status, answer=answer, citations=state["citations"],
                payload_updates=payload_updates(),
            )
            persisted = True
            return fallback_view(view, status, answer)

        def cancelled() -> dict:
            state["notice"] = (
                "回答已取消，已保留已生成的部分内容。" if state["partial"]
                else ("回答已取消，已保留本机检索线索。" if state["citations"] else "回答已取消。")
            )
            state["error"] = None
            view = finalize("cancelled")
            logger.info(
                "合同问答 review=%s message=%s status=cancelled mode=%s citations=%s",
                job.review_id, job.message_id, state["mode"], len(state["citations"]),
            )
            return view

        async def emit_result(spec: dict):
            state["mode"] = spec["mode"]
            state["citations"] = spec["citations"]
            state["rejected"] = spec["rejected"]
            state["notice"] = spec["notice"]
            state["error"] = spec["error"]
            state["evidence_status"] = spec["evidence_status"]
            state["review_required"] = spec["review_required"]
            checkpoint()
            for index, citation in enumerate(spec["citations"]):
                yield frame("citation", {
                    "message_id": job.message_id, "index": index, "citation": citation,
                })
                if self.chunk_delay > 0:
                    await asyncio.sleep(0)
            for index, chunk in enumerate(_chunks(spec["answer"], self.chunk_size)):
                if job.cancel.is_set() or await request.is_disconnected():
                    job.cancel.set()
                    yield frame("cancelled", cancelled())
                    return
                state["partial"] += chunk
                checkpoint()
                yield frame("delta", {
                    "message_id": job.message_id, "index": index, "delta": chunk,
                })
                if self.chunk_delay > 0:
                    await asyncio.sleep(self.chunk_delay)
            if job.cancel.is_set():
                yield frame("cancelled", cancelled())
                return
            state["answer"] = spec["answer"]
            view = finalize(spec["status"])
            if view["status"] != spec["status"]:
                terminal = {"completed": "done", "failed": "failed", "cancelled": "cancelled"}[view["status"]]
                yield frame(terminal, view)
                return
            logger.info(
                "合同问答 review=%s message=%s status=%s mode=%s citations=%s reason=%s",
                job.review_id, job.message_id, spec["status"], spec["mode"],
                len(spec["citations"]), (spec.get("error") or {}).get("code"),
            )
            yield frame(spec["terminal"], view)

        try:
            try:
                yield frame("start", {
                    "message_id": job.message_id, "review_id": job.review_id,
                    "sequence": job.sequence, "status": "running",
                    "mode": "cloud" if job.cloud_enabled else "local",
                    "cloud_enabled": job.cloud_enabled, "created_at": job.created_at,
                })
                yield frame("phase", {
                    "message_id": job.message_id, "stage": "retrieval",
                    "message": "正在本机检索当前合同与知识库。",
                })
                retrieval_task = asyncio.create_task(asyncio.to_thread(
                    local_retrieval, body=job.body, parsed=job.parsed, question=job.question,
                    contract_type=job.contract_type, searcher_loader=self._get_searcher,
                    review_id=job.review_id,
                ))
                while not retrieval_task.done():
                    if job.cancel.is_set() or await request.is_disconnected():
                        job.cancel.set()
                        await self._cancel_task(retrieval_task)
                        retrieval_task = None
                        yield frame("cancelled", cancelled())
                        return
                    await asyncio.wait({retrieval_task}, timeout=0.05)
                try:
                    retrieval = retrieval_task.result()
                except Exception as error:
                    logger.info("合同问答本机检索阶段失败 review=%s error=%s",
                                job.review_id, type(error).__name__)
                    state["retrieval"] = {
                        "mode": "hybrid", "version": None, "status": "failed",
                        "contract_hits": 0, "knowledge_hits": 0, "note": "本机检索失败。",
                    }
                    async for line in emit_result(retrieval_failure_spec()):
                        yield line
                    return
                finally:
                    retrieval_task = None
                contract_cits = retrieval["contract_citations"]
                knowledge_cits = retrieval["knowledge_citations"]
                local_citations = contract_cits + knowledge_cits
                state["retrieval"] = retrieval["retrieval"]
                state["citations"] = local_citations
                state["audit"].append({
                    "kind": "retrieval", "agent": "qa", "status": retrieval["retrieval"]["status"],
                    "contract_hits": len(contract_cits), "knowledge_hits": len(knowledge_cits),
                    "version": retrieval["retrieval"].get("version"),
                    "elapsed_ms": retrieval["elapsed_ms"],
                })
                checkpoint()
                yield frame("retrieval", {"message_id": job.message_id, **retrieval["retrieval"]})
                if job.cancel.is_set() or await request.is_disconnected():
                    job.cancel.set()
                    yield frame("cancelled", cancelled())
                    return

                if not job.cloud_enabled:
                    spec = disabled_spec(
                        question=job.question, contract_citations=contract_cits,
                        knowledge_citations=knowledge_cits,
                    )
                    async for line in emit_result(spec):
                        yield line
                    return
                if not contract_cits:
                    spec = insufficient_spec(
                        question=job.question, contract_citations=contract_cits,
                        knowledge_citations=knowledge_cits,
                    )
                    async for line in emit_result(spec):
                        yield line
                    return
                fact = local_fact_spec(job.question, contract_cits, job.body, job.parsed)
                if fact:
                    async for line in emit_result(fact):
                        yield line
                    return
                fragments, outbound_citations, fragment_error = select_outbound_fragments(
                    job.question, contract_cits, job.sensitive,
                )
                if fragments is None:
                    spec = unsafe_fragments_spec(
                        question=job.question, contract_citations=contract_cits,
                        knowledge_citations=knowledge_cits, detail=fragment_error,
                    )
                    async for line in emit_result(spec):
                        yield line
                    return

                yield frame("phase", {
                    "message_id": job.message_id, "stage": "generating",
                    "message": "正在生成云端回答。",
                })
                client = build_cloud_client(
                    Path(self.worker.storage_root), enabled=True,
                    timeout=self.worker.cloud_timeout, transport=self.worker.cloud_transport,
                )
                started = monotonic()
                cloud_task = asyncio.create_task(
                    client.complete(Operation.QUESTION, fragments, job.sensitive)
                )
                last_heartbeat = monotonic()
                while not cloud_task.done():
                    if job.cancel.is_set() or await request.is_disconnected():
                        job.cancel.set()
                        await self._cancel_task(cloud_task)
                        cloud_task = None
                        yield frame("cancelled", cancelled())
                        return
                    await asyncio.wait({cloud_task}, timeout=0.05)
                    if monotonic() - last_heartbeat > 1.0:
                        last_heartbeat = monotonic()
                        yield ": heartbeat\n\n"
                try:
                    result = cloud_task.result()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    result = None
                cloud_task = None
                state["model_calls"] += 1
                status = result.status if result is not None else "request_failed"
                state["audit"].append({
                    "kind": "model", "agent": "qa", "seq": state["model_calls"],
                    "operation": "question", "status": status,
                    "elapsed_ms": max(0, round((monotonic() - started) * 1000)),
                    "fragment_count": len(fragments), "fragment_chars": sum(map(len, fragments)),
                })
                if status != "ok":
                    logger.info("合同问答云端调用未完成 review=%s message=%s status=%s",
                                job.review_id, job.message_id, status)
                    spec = cloud_failure_spec(
                        question=job.question, status=status, contract_citations=contract_cits,
                        knowledge_citations=knowledge_cits,
                    )
                else:
                    spec = cloud_success_spec(
                        content=result.content, outbound_citations=outbound_citations,
                        knowledge_citations=knowledge_cits, body=job.body, parsed=job.parsed,
                        question=job.question, contract_citations=contract_cits,
                    )
                async for line in emit_result(spec):
                    yield line
                return
            except (asyncio.CancelledError, GeneratorExit):
                job.cancel.set()
                if cloud_task is not None and not cloud_task.done():
                    cloud_task.cancel()
                if not persisted:
                    try:
                        cancelled()
                    except Exception as error:
                        logger.error("合同问答取消落库失败 message=%s error=%s",
                                     job.message_id, type(error).__name__)
                raise
            except Exception as error:
                job.cancel.set()
                await self._cancel_task(cloud_task)
                cloud_task = None
                logger.error("合同问答处理异常 review=%s message=%s error=%s",
                             job.review_id, job.message_id, type(error).__name__)
                if not persisted:
                    state["notice"] = "回答生成失败，已保留本机检索线索，请稍后重试。"
                    state["error"] = {
                        "code": "internal_error", "message": "回答生成失败，请稍后重试。",
                        "retryable": True,
                    }
                    try:
                        view = finalize("failed")
                    except Exception as persist_error:
                        logger.error("合同问答失败状态落库失败 message=%s error=%s",
                                     job.message_id, type(persist_error).__name__)
                        view = None
                    if view is not None:
                        yield frame("failed", view)
                return
        finally:
            if cloud_task is not None and not cloud_task.done():
                cloud_task.cancel()
            if retrieval_task is not None and not retrieval_task.done():
                retrieval_task.cancel()
            if not persisted:
                try:
                    if state["error"] and state["error"].get("code") == "internal_error":
                        finalize("failed")
                    else:
                        job.cancel.set()
                        cancelled()
                except Exception as error:
                    logger.error("合同问答终态清理失败 message=%s error=%s",
                                 job.message_id, type(error).__name__)
            self._unregister(job)
            job.finished.set()
