"""审查任务调度及其持久化状态转换。"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from functools import partial
import json
import logging
from pathlib import Path
import subprocess
import sys
from threading import Event, Thread
from time import monotonic

from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend.models import ReviewExtraction, ReviewRuleRun, Workflow, WorkflowEvent
from contract_nlp.inference import UNAVAILABLE_MESSAGE, runtime_lock_path


logger = logging.getLogger(__name__)
TERMINAL = {"completed", "partial", "failed", "cancelled"}
ACTIVE = {"queued", "running", "cancelling"}
MAX_ATTEMPTS = 3
MAX_QUEUE = 8
NODE_TIMEOUT = 20
EXTRACTION_TIMEOUT = 300
# 整个工作流只由一个执行器串行调度，后续 GPU 节点也须在执行器内运行。
NODES = {
    "document": None,
    "elements": None,
    "rules": None,
    "semantics": None,
    "merge": None,
    "retrieval": None,
    "verification": None,
    "result": None,
}
AGENT_NODES = {"semantics", "merge", "retrieval", "verification"}


class QueueFull(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def empty_node():
    return {"status": "waiting", "summary": "", "elapsed_ms": None}


def publish(db: Session, workflow: Workflow, snapshot: dict, status: str):
    snapshot["sequence"] += 1
    snapshot["status"] = status
    snapshot["completed"] = sum(node["status"] == "completed" for node in snapshot["nodes"].values())
    failed = any(node["status"] == "failed" for node in snapshot["nodes"].values())
    snapshot["retryable"] = snapshot["attempt"] < MAX_ATTEMPTS and (
        status == "failed" or (status == "partial" and failed)
    )
    workflow.status = status
    workflow.snapshot = snapshot
    db.flush()
    db.add(WorkflowEvent(review_id=workflow.review_id, sequence=snapshot["sequence"], snapshot=snapshot))


def check_capacity(db):
    pending = db.scalar(select(func.count()).select_from(Workflow).where(Workflow.status == "queued"))
    if pending >= MAX_QUEUE:
        raise QueueFull


def enqueue(db: Session, review_id: str):
    # 审查创建先用 INSERT 取得 SQLite 写锁，队列容量与任务入库处于同一事务。
    if db.get(Workflow, review_id) is not None:
        return
    check_capacity(db)
    snapshot = {
        "sequence": 0, "attempt": 1, "result_available": False,
        "nodes": {name: empty_node() for name in NODES},
    }
    workflow = Workflow(review_id=review_id, queued_at=now())
    db.add(workflow)
    publish(db, workflow, snapshot, "queued")


def step_command(database: Path, review_id: str, node: str, artifact_root: Path | None = None):
    command = [sys.executable, "-m", "backend.workflow_step", str(database), review_id, node]
    if artifact_root is not None and node == "elements":
        command.append(str(artifact_root))
    return command


class StepStopped(Exception):
    def __init__(self, status: str, summary: str):
        self.status = status
        self.summary = summary


class WorkflowWorker:
    def __init__(self, engine, database: Path, *, command=step_command, timeout=NODE_TIMEOUT,
                 artifact_root: Path | None = None, storage_root: Path | None = None,
                 knowledge_root: Path | None = None, knowledge_embedder=None,
                 cloud_transport=None, cloud_timeout: float = 10.0):
        self.engine = engine
        self.database = database.resolve()
        self.standard_command = command is step_command
        self.artifact_root = artifact_root.resolve() if artifact_root is not None else None
        self.command = partial(command, artifact_root=self.artifact_root) if self.standard_command else command
        self.timeout = timeout
        self.storage_root = Path(storage_root).resolve() if storage_root is not None else self.database.parent
        self.knowledge_root = (
            Path(knowledge_root).resolve() if knowledge_root is not None
            else (self.artifact_root or self.database.parent)
        )
        self.knowledge_embedder = knowledge_embedder
        self.cloud_transport = cloud_transport
        self.cloud_timeout = cloud_timeout
        self.stopping = Event()

    @contextmanager
    def transaction(self):
        with Session(self.engine) as db:
            db.execute(text("BEGIN IMMEDIATE"))
            yield db
            db.commit()

    def __enter__(self):
        self.stopping.clear()
        with self.transaction() as db:
            interrupted = db.scalars(select(Workflow).where(Workflow.status.in_(("running", "cancelling"))))
            for workflow in interrupted:
                cancelled = workflow.status == "cancelling"
                self.end(db, workflow, "cancelled" if cancelled else "failed", "服务中断，当前步骤未完成。")
        self.thread = Thread(target=self.run, name="review-workflow")
        self.thread.start()
        return self

    def __exit__(self, *_error):
        self.stopping.set()
        self.thread.join()

    def run(self):
        interrupted_id = None
        while not self.stopping.is_set():
            review_id = None
            try:
                if interrupted_id is not None:
                    with self.transaction() as db:
                        workflow = db.get(Workflow, interrupted_id)
                        if workflow is not None and workflow.status in {"running", "cancelling"}:
                            status = "cancelled" if workflow.status == "cancelling" else "failed"
                            self.end(db, workflow, status, "本机存储暂时不可用，当前步骤未完成。")
                    interrupted_id = None
                with Session(self.engine) as db:
                    review_id = db.scalar(
                        select(Workflow.review_id).where(Workflow.status == "queued")
                        .order_by(Workflow.queued_at, Workflow.review_id).limit(1)
                    )
                if review_id is not None:
                    with self.transaction() as db:
                        workflow = db.get(Workflow, review_id)
                        if workflow is None or workflow.status != "queued":
                            continue
                        publish(db, workflow, deepcopy(workflow.snapshot), "running")
                    self.execute(review_id)
                    continue
            except SQLAlchemyError as error:
                logger.error("工作流数据库操作失败 %s", type(error).__name__)
                # 存储恢复后先收尾中断的任务，再领取下一项。
                interrupted_id = interrupted_id or review_id
                self.stopping.wait(0.5)
            self.stopping.wait(0.1)

    def local_model_available(self):
        if self.artifact_root is None:
            return False
        try:
            return runtime_lock_path(self.artifact_root).exists()
        except OSError as error:
            logger.warning("无法读取本地模型锁 %s", type(error).__name__)
            return False

    def execute(self, review_id):
        for name, reason in NODES.items():
            if name in AGENT_NODES:
                if name == "semantics" and not self.run_agent_graph(review_id):
                    return
                continue
            with self.transaction() as db:
                workflow = db.get(Workflow, review_id)
                if workflow is None:
                    return
                if workflow.status == "cancelling":
                    self.end(db, workflow, "cancelled", "审查已取消。")
                    return
                if self.stopping.is_set():
                    self.end(db, workflow, "failed", "本机服务停止，后续步骤未执行。")
                    return
                snapshot = deepcopy(workflow.snapshot)
                node = snapshot["nodes"][name]
                if node["status"] == "completed" and (name != "rules" or db.get(ReviewRuleRun, review_id) is not None):
                    continue
                # 旧版本会跳过这些步骤，重试时补齐结果，已经结束的审查保留原记录。
                if node["status"] == "skipped" and (
                    reason or name == "elements" and db.get(ReviewExtraction, review_id) is not None
                ):
                    continue
                node.update(status="skipped" if reason else "running", summary=reason or "")
                publish(db, workflow, snapshot, "running")
            if reason:
                continue

            started = monotonic()
            try:
                if name == "elements" and self.standard_command and not self.local_model_available():
                    result = {"status": "unavailable", "message": UNAVAILABLE_MESSAGE}
                else:
                    result = self.run_step(review_id, name, started)
            except StepStopped as error:
                with self.transaction() as db:
                    workflow = db.get(Workflow, review_id)
                    if workflow is not None:
                        status = "cancelled" if workflow.status == "cancelling" else error.status
                        self.end(db, workflow, status, error.summary, started)
                return

            with self.transaction() as db:
                workflow = db.get(Workflow, review_id)
                if workflow is None:
                    return
                if workflow.status == "cancelling":
                    self.end(db, workflow, "cancelled", "审查已取消。", started)
                    return
                snapshot = deepcopy(workflow.snapshot)
                node = snapshot["nodes"][name]
                if name == "elements":
                    extraction = insert(ReviewExtraction).values(review_id=review_id, payload=result)
                    db.execute(extraction.on_conflict_do_update(
                        index_elements=[ReviewExtraction.review_id], set_={"payload": extraction.excluded.payload},
                    ))
                    if result["status"] == "unavailable":
                        node.update(status="skipped", summary=result["message"])
                    else:
                        summary = f'已定位 {len(result["entities"])} 处要素、{len(result["clauses"])} 处关键条款。'
                        node.update(status="completed", summary=summary, elapsed_ms=elapsed(started))
                elif name == "rules":
                    run = insert(ReviewRuleRun).values(review_id=review_id, payload=result)
                    db.execute(run.on_conflict_do_update(
                        index_elements=[ReviewRuleRun.review_id], set_={"payload": run.excluded.payload},
                    ))
                    summary = f'已执行 {len(result["evaluated_rule_ids"])} 条本地规则，发现 {len(result["findings"])} 项待核实风险。'
                    if result["coverage"] == "reduced" and result.get("message"):
                        summary += result["message"]
                    node.update(status="completed", summary=summary, elapsed_ms=elapsed(started))
                else:
                    node.update(status="completed", summary=result, elapsed_ms=elapsed(started))
                status = "running"
                if name == "document":
                    snapshot["result_available"] = True
                if name == "result":
                    statuses = [item["status"] for item in snapshot["nodes"].values()]
                    status = "partial" if any(value in {"skipped", "failed"} for value in statuses) else "completed"
                publish(db, workflow, snapshot, status)

    def run_agent_graph(self, review_id):
        from backend.agents.graph import WorkflowAgentRunner
        from backend.agents.tools import AgentSignal

        try:
            WorkflowAgentRunner(self, review_id).run()
            return True
        except AgentSignal as signal:
            with self.transaction() as db:
                workflow = db.get(Workflow, review_id)
                if workflow is not None:
                    status = "cancelled" if workflow.status == "cancelling" else signal.status
                    self.end(db, workflow, status, signal.message)
            return False
        except Exception as error:
            logger.warning("受控智能体工作流失败 %s %s", review_id, type(error).__name__)
            with self.transaction() as db:
                workflow = db.get(Workflow, review_id)
                if workflow is not None:
                    self.end(db, workflow, "failed", "受控智能体工作流执行失败，未完成检查。")
            return False

    def run_step(self, review_id, node, started):
        try:
            with subprocess.Popen(
                self.command(self.database, review_id, node),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            ) as process:
                try:
                    while True:
                        if self.stopping.is_set():
                            raise StepStopped("failed", "本机服务停止，当前步骤未完成。")
                        with Session(self.engine) as db:
                            current = db.get(Workflow, review_id)
                            if current is None or current.status == "cancelling":
                                raise StepStopped("cancelled", "审查已取消。")
                        timeout = EXTRACTION_TIMEOUT if node == "elements" and self.timeout == NODE_TIMEOUT else self.timeout
                        remaining = timeout - (monotonic() - started)
                        if remaining <= 0:
                            raise StepStopped("failed", "步骤超时，可在重试次数内重新执行。")
                        try:
                            output, _ = process.communicate(timeout=min(remaining, 0.1))
                            break
                        except subprocess.TimeoutExpired:
                            continue
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.communicate()
                if process.returncode:
                    raise ValueError("步骤退出失败")
                summary = json.loads(output)
                if node == "elements":
                    if isinstance(summary, dict) and (
                            (summary.get("status") == "available" and isinstance(summary.get("entities"), list)
                             and isinstance(summary.get("clauses"), list))
                            or (summary.get("status") == "unavailable" and isinstance(summary.get("message"), str))):
                        return summary
                    raise ValueError("提取输出格式错误")
                if node == "rules":
                    if isinstance(summary, dict) and (
                            summary.get("status") == "available" and summary.get("coverage") in {"full", "reduced"}
                            and isinstance(summary.get("evaluated_rule_ids"), list)
                            and isinstance(summary.get("findings"), list)):
                        return summary
                    raise ValueError("规则输出格式错误")
                if not isinstance(summary, str) or not summary or len(summary) > 256:
                    raise ValueError("步骤输出格式错误")
                return summary
        except (OSError, ValueError) as error:
            logger.warning("审查步骤失败 %s %s %s", review_id, node, type(error).__name__)
            raise StepStopped("failed", "本地步骤执行失败，可在重试次数内重新执行。") from error

    def end(self, db, workflow, status, summary, started=None):
        snapshot = deepcopy(workflow.snapshot)
        for node in snapshot["nodes"].values():
            if node["status"] == "running":
                node.update(status=status, summary=summary, elapsed_ms=elapsed(started))
            elif node["status"] == "waiting" and status == "cancelled":
                node.update(status="skipped", summary="任务已取消，未执行。")
        publish(db, workflow, snapshot, status)


def elapsed(started):
    return round((monotonic() - started) * 1000) if started is not None else None
