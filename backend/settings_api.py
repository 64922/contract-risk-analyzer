"""系统设置接口。"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import APIRouter, Request
from pydantic import ValidationError
from sqlalchemy import Engine

from backend.api_errors import failure
from backend.cloud import Operation, SensitiveValues
from backend.cloud.service import build_cloud_client
from backend.settings import Settings, SettingsStore, settings_path
from backend.system_status import system_status

logger = logging.getLogger(__name__)
_MAX_REQUEST_BYTES = 1024
CLOUD_TEST_FRAGMENTS = ("甲方应支付货款。",)
_CLOUD_OUTCOMES = {
    "ok": ("ok", "连接测试成功：已通过本地脱敏边界完成最小测试调用。"),
    "disabled": ("disabled", "云端增强默认未开启，未发送任何内容。请先开启默认开关后再测试连接。"),
    "missing_key": ("missing_key", "未检测到本机 DEEPSEEK_API_KEY，未发送任何内容。请配置密钥后重试。"),
    "unsafe_fragments": ("unsafe_fragments", "测试片段未通过本地脱敏校验，未发送任何内容。"),
    "unknown_pricing": ("unknown_pricing", "尚未配置有效期内已核验的云端计价，未发送任何内容。请核对官方计价后更新本机配置。"),
    "timeout": ("timeout", "云端连接超时，未返回结果。本地审查功能不受影响，请稍后重试。"),
    "request_failed": ("request_failed", "云端连接失败，未返回结果。本地审查功能不受影响，请稍后重试。"),
    "invalid_response": ("invalid_response", "云端返回内容不符合约定，未返回结果。本地审查功能不受影响，请稍后重试。"),
    "unavailable": ("unavailable", "云端增强当前不可用，未返回结果。本地审查功能不受影响，请稍后重试。"),
}
_BUDGET_STATUSES = frozenset({"budget_unavailable", "budget_exhausted"})


def _cloud_outcome(status: str) -> dict:
    key = "unavailable" if status in _BUDGET_STATUSES else status
    code, message = _CLOUD_OUTCOMES.get(key, _CLOUD_OUTCOMES["request_failed"])
    return {"status": code, "message": message}


def settings_router(
    database: Path, storage_root: Path, *, cloud_transport=None, cloud_timeout: float = 10.0,
) -> APIRouter:
    router = APIRouter(prefix="/api")
    store = SettingsStore(settings_path(database))

    @router.get("/settings")
    def read_settings():
        return store.load().as_response()

    @router.put("/settings")
    async def update_settings(request: Request):
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > _MAX_REQUEST_BYTES:
                raise failure(413, "设置请求过大，请检查后重试。", retryable=False)
            body.extend(chunk)
        try:
            payload = json.loads(bytes(body))
        except (UnicodeDecodeError, ValueError):
            raise failure(422, "设置格式不正确，请只提交云端增强默认开关的布尔值。", retryable=False) from None
        if not isinstance(payload, dict):
            raise failure(422, "设置格式不正确，请只提交云端增强默认开关的布尔值。", retryable=False)
        try:
            settings = Settings.model_validate(payload)
        except ValidationError:
            raise failure(422, "设置格式不正确，请只提交云端增强默认开关的布尔值。", retryable=False) from None
        try:
            return store.save(settings).as_response()
        except OSError as error:
            logger.warning("保存本机设置失败 %s", type(error).__name__)
            raise failure(503, "无法保存本机设置，请检查磁盘空间或文件权限后重试。", retryable=True) from None

    @router.post("/cloud/test")
    async def test_cloud_connection():
        snapshot = store.load()
        try:
            client = build_cloud_client(
                storage_root, enabled=snapshot.settings.cloud_enhancement_default,
                timeout=cloud_timeout, transport=cloud_transport,
            )
            result = await client.complete(
                Operation.DEMO, CLOUD_TEST_FRAGMENTS, SensitiveValues(empty_categories_verified=True),
            )
        except Exception as error:
            logger.warning("云端连接测试异常 %s", type(error).__name__)
            return _cloud_outcome("request_failed")
        return _cloud_outcome(result.status)

    return router


def system_router(engine: Engine, storage_root: Path, artifact_root: Path) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/system/status")
    def read_system_status():
        return system_status(engine, artifact_root=artifact_root, storage_root=storage_root)

    return router
