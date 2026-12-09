"""工作台接口：真实计数，只统计当前登录人。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.deps import get_auth
from app.core.errors import ApiError
from app.core.middleware import AuthContext
from app.schemas.stats import StatsOverviewOut
from app.services.stats import StatsService

router = APIRouter(prefix="/api/v1/stats", tags=["stats"])

_Auth = Annotated[AuthContext, Depends(get_auth)]


def get_stats_service(request: Request) -> StatsService:
    service: StatsService | None = getattr(request.app.state, "stats_service", None)
    if service is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "统计服务未初始化")
    return service


_Service = Annotated[StatsService, Depends(get_stats_service)]


@router.get(
    "/overview",
    response_model=StatsOverviewOut,
    summary="工作台概览：今日提问、成功率、耗时、最近失败与数据资产",
)
async def overview(auth: _Auth, service: _Service) -> StatsOverviewOut:
    return await service.overview(auth.sub)
