"""知识库接口（P1-03）：术语同义词与 Few-shot 样例。

术语写操作要求 `text2sql:knowledge:manage`；样例导入前必须先过校验，
不把不可执行或引用未声明表的 SQL 放进样例库（docs/02 §4.4）。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import get_semantic_service, require_permission
from app.core.middleware import AuthContext
from app.core.permissions import PERMISSION_KNOWLEDGE_MANAGE
from app.schemas.semantic import (
    SampleQaCreate,
    SampleQaOut,
    SampleValidation,
    SemanticDatasourceOut,
    TermCreate,
    TermOut,
)
from app.services.semantic_service import SemanticService

router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])

_ManageAuth = Annotated[AuthContext, Depends(require_permission(PERMISSION_KNOWLEDGE_MANAGE))]
_Service = Annotated[SemanticService, Depends(get_semantic_service)]


@router.get(
    "/datasources",
    response_model=list[SemanticDatasourceOut],
    summary="知识页数据源下拉",
)
async def list_datasources(
    auth: _ManageAuth, service: _Service
) -> list[SemanticDatasourceOut]:
    rows = await service.list_datasources()
    return [SemanticDatasourceOut.model_validate(row) for row in rows]


@router.get("/terms", response_model=list[TermOut], summary="术语与同义词列表")
async def list_terms(
    datasource_id: int,
    auth: _ManageAuth,
    service: _Service,
    keyword: str | None = Query(default=None, max_length=64),
) -> list[TermOut]:
    rows = await service.list_terms(datasource_id, keyword)
    return [TermOut.model_validate(row) for row in rows]


@router.put("/terms", response_model=TermOut, summary="新增或更新术语（同义词归一）")
async def upsert_term(payload: TermCreate, auth: _ManageAuth, service: _Service) -> TermOut:
    row = await service.save_term(payload)
    return TermOut.model_validate(row)


@router.delete(
    "/terms/{word}", status_code=status.HTTP_204_NO_CONTENT, summary="删除术语"
)
async def delete_term(
    word: str, datasource_id: int, auth: _ManageAuth, service: _Service
) -> Response:
    await service.delete_term(datasource_id, word)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/samples", response_model=list[SampleQaOut], summary="样例列表（可按表过滤）")
async def list_samples(
    datasource_id: int,
    auth: _ManageAuth,
    service: _Service,
    table: str | None = Query(default=None, max_length=128),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[SampleQaOut]:
    rows = await service.list_samples(datasource_id, table, limit)
    return [SampleQaOut.model_validate(row) for row in rows]


@router.post(
    "/samples/validate", response_model=SampleValidation, summary="导入前校验样例 SQL"
)
async def validate_sample(
    payload: SampleQaCreate, auth: _ManageAuth, service: _Service
) -> SampleValidation:
    return await service.validate_sample(payload)


@router.post(
    "/samples",
    response_model=SampleQaOut,
    status_code=status.HTTP_201_CREATED,
    summary="导入样例（先校验，失败不入库）",
)
async def create_sample(
    payload: SampleQaCreate, auth: _ManageAuth, service: _Service
) -> SampleQaOut:
    row = await service.add_sample(payload, operator=auth.sub)
    return SampleQaOut.model_validate(row)