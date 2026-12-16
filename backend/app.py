from contextlib import asynccontextmanager
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.agent_api import agent_router
from backend.archive import archive_router
from backend.database import connect, migrate, own_worker
from backend.documents import UploadDrafts, document_router
from backend.knowledge_api import knowledge_router
from backend.lab_api import lab_router
from backend.qa import QaService
from backend.qa_api import qa_router
from backend.report_api import report_router
from backend.revision_api import revision_router
from backend.risk_api import risk_router
from backend.settings_api import settings_router, system_router
from backend.workflow import NODE_TIMEOUT, WorkflowWorker, step_command
from backend.workflow_api import workflow_router


def create_app(
    database: Path, web_root: Path | None = None, *, workflow_command=step_command, workflow_timeout=NODE_TIMEOUT,
    migrate_schema=False, artifact_root: Path | None = None, knowledge_embedder=None,
    storage_root: Path | None = None, cloud_transport=None, cloud_timeout: float = 10.0,
    qa_chunk_delay: float = 0.01, qa_chunk_size: int = 24,
) -> FastAPI:
    runtime_dir = database.resolve().parent
    default_storage = runtime_dir.parent if runtime_dir.name == "runtime" else runtime_dir
    resolved_storage = (storage_root or default_storage).resolve()
    resolved_artifact = (artifact_root or resolved_storage).resolve()
    engine = connect(database)
    drafts = UploadDrafts()
    worker = WorkflowWorker(
        engine, database, command=workflow_command, timeout=workflow_timeout, artifact_root=artifact_root,
        storage_root=resolved_storage, knowledge_root=artifact_root or database.parent,
        knowledge_embedder=knowledge_embedder, cloud_transport=cloud_transport, cloud_timeout=cloud_timeout,
    )
    qa_service = QaService(worker, chunk_delay=qa_chunk_delay, chunk_size=qa_chunk_size)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            with own_worker(database):
                if migrate_schema:
                    migrate(database)
                with worker:
                    qa_service.recover_interrupted()
                    yield
        finally:
            engine.dispose()

    app = FastAPI(lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def local_requests(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            if origin and origin != f"{request.url.scheme}://{request.headers.get('host')}":
                return JSONResponse({"detail": "请从本机工作台打开。"}, status_code=403)
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            return response
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: RequestValidationError):
        return JSONResponse({"detail": {
            "message": "合同信息不完整或格式错误，请检查后重试。",
            "trace_id": str(uuid4()),
            "retryable": True,
        }}, status_code=422)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(_request: Request, error: SQLAlchemyError):
        trace_id = str(uuid4())
        logging.getLogger(__name__).error("本地数据库请求失败 %s %s", trace_id, type(error).__name__)
        return JSONResponse({"detail": {
            "message": "无法访问本机合同记录，请稍后重试。",
            "trace_id": trace_id,
            "retryable": True,
        }}, status_code=503)

    app.include_router(document_router(engine, drafts))
    app.include_router(workflow_router(worker))
    app.include_router(archive_router(engine, drafts))
    app.include_router(risk_router(worker))
    app.include_router(agent_router(worker))
    app.include_router(revision_router(worker))
    app.include_router(report_router(engine))
    app.include_router(qa_router(qa_service))
    app.include_router(lab_router(artifact_root or database.parent))
    app.include_router(knowledge_router(artifact_root or database.parent, embedder=knowledge_embedder))
    app.include_router(settings_router(
        database, resolved_storage, cloud_transport=cloud_transport, cloud_timeout=cloud_timeout,
    ))
    app.include_router(system_router(engine, resolved_storage, resolved_artifact))
    if web_root is not None:
        app.mount("/", StaticFiles(directory=web_root, html=True), name="desktop")
    return app
