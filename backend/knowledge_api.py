"""法律知识库检索、条目详情与来源回查 API。"""
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Path as ApiPath, Query
from pydantic import BaseModel, Field, field_validator

from backend.api_errors import failure
from backend.knowledge_runtime import KnowledgeRepository
from contract_knowledge.errors import KnowledgeError

Category = Literal["law", "model_clause", "rule"]
ContractType = Literal["sale", "service", "lease", "common"]
Mode = Literal["keyword", "vector", "hybrid"]


class KnowledgeListParams(BaseModel):
    category: Category | None = None
    contract_type: ContractType | None = None


class KnowledgeSearchParams(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    mode: Mode = "hybrid"
    category: Category | None = None
    contract_type: ContractType | None = None
    limit: int = Field(default=10, ge=1, le=20)

    @field_validator("query")
    @classmethod
    def trimmed_query(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("检索词不能为空")
        return value


def knowledge_router(storage: Path, *, embedder=None) -> APIRouter:
    router = APIRouter(prefix="/api/knowledge")
    repository = KnowledgeRepository(storage, embedder=embedder)

    @router.get("/items")
    def list_items(params: Annotated[KnowledgeListParams, Query()]):
        try:
            items = repository.get().list_items(
                category=params.category, contract_type=params.contract_type,
            )
        except KnowledgeError as error:
            raise failure(error.status, error.message, retryable=error.retryable, code=error.code) from None
        return {
            "version": repository.version,
            "category": params.category,
            "contract_type": params.contract_type,
            "total": len(items),
            "items": items,
        }

    @router.get("/search")
    def search(params: Annotated[KnowledgeSearchParams, Query()]):
        try:
            items = repository.get().search(
                params.query, mode=params.mode, category=params.category,
                contract_type=params.contract_type, limit=params.limit,
            )
        except KnowledgeError as error:
            raise failure(error.status, error.message, retryable=error.retryable, code=error.code) from None
        payload = {
            "version": repository.version,
            "query": params.query,
            "mode": params.mode,
            "category": params.category,
            "contract_type": params.contract_type,
            "limit": params.limit,
            "total": len(items),
            "items": items,
        }
        if not items:
            payload["message"] = "未找到相关资料，请调整关键词或筛选条件。本结果不虚构依据。"
        return payload

    @router.get("/items/{item_id}")
    def get_item(item_id: Annotated[
        str, ApiPath(min_length=3, max_length=81, pattern=r"^[a-z0-9][a-z0-9-]+$")
    ]):
        try:
            item = repository.get().get_item(item_id)
        except KnowledgeError as error:
            raise failure(error.status, error.message, retryable=error.retryable, code=error.code) from None
        return {"version": repository.version, "item": item}

    return router
