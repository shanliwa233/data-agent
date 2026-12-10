"""Badcase 待办池接口（P2-11）：入池、筛选、分派、阶段推进与概览。

权限复用 `text2sql:eval:run`：待办池是质量运营岗的第二工作面，与评测同一批人、
同一套闭环，新增权限点会牵动认证中心种子，收益不抵成本。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import require_permission
from app.core.errors import ApiError
from app.core.middleware import AuthContext
from app.core.permissions import PERMISSION_EVAL_RUN
from app.schemas.badcase import (
    BadcaseAssign,
    BadcaseCreate,
    BadcaseDetailOut,
    BadcaseListOut,
    BadcaseOut,
    BadcaseStatsOut,
    BadcaseStatus,
    BadcaseTransition,
)
from app.services.badcase import BadcaseService

router = APIRouter(prefix="/api/v1/badcases", tags=["badcase"])

_Auth = Annotated[AuthContext, Depends(require_permission(PERMISSION_EVAL_RUN))]


def get_badcase_service(request: Request) -> BadcaseService:
    service: BadcaseService | None = getattr(request.app.state, "badcase_service", None)
    if service is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "待办池服务未初始化")
    return service


_Service = Annotated[BadcaseService, Depends(get_badcase_service)]


@router.get("/stats", response_model=BadcaseStatsOut, summary="待办池概览：阶段分布、超期、未分派")
async def stats(auth: _Auth, service: _Service) -> BadcaseStatsOut:
    return await service.stats()


@router.post(
    "",
    response_model=BadcaseOut,
    status_code=201,
    summary="人工补录 Badcase：同题已存在时原样返回",
)
async def create(
    payload: BadcaseCreate, auth: _Auth, service: _Service
) -> BadcaseOut:
    return await service.create_manual(auth.sub, payload)


@router.get("", response_model=BadcaseListOut, summary="Badcase 列表：按阶段/责任人/超期筛选")
async def list_cases(
    auth: _Auth,
    service: _Service,
    status: BadcaseStatus | None = None,
    owner: Annotated[str | None, Query(max_length=64)] = None,
    overdue: bool = False,
    keyword: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BadcaseListOut:
    return await service.list_cases(
        status=status,
        owner=owner,
        overdue_only=overdue,
        keyword=keyword,
        limit=limit,
        offset=offset,
    )


@router.get("/{badcase_id}", response_model=BadcaseDetailOut, summary="Badcase 详情：含 SQL 与链路")
async def detail(badcase_id: int, auth: _Auth, service: _Service) -> BadcaseDetailOut:
    return await service.detail(badcase_id)


@router.post("/{badcase_id}/assign", response_model=BadcaseOut, summary="分派责任人")
async def assign(
    badcase_id: int, payload: BadcaseAssign, auth: _Auth, service: _Service
) -> BadcaseOut:
    return await service.assign(auth.sub, badcase_id, payload)


@router.post(
    "/{badcase_id}/transition",
    response_model=BadcaseOut,
    summary="推进阶段：D0→D1→D2→D3→closed，只允许前进一格",
)
async def transition(
    badcase_id: int, payload: BadcaseTransition, auth: _Auth, service: _Service
) -> BadcaseOut:
    return await service.transition(auth.sub, badcase_id, payload)
