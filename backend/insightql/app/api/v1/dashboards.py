"""看板与订阅接口（P2-12 / P2-14）。

看板属于「能问数的人」：创建、重跑、订阅统一复用 `text2sql:chat:ask`，
不新增权限点（新增会牵动认证中心种子与 11 点基线）。导出单独走 `query:export`。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.api.deps import is_admin, require_permission
from app.core.errors import ApiError
from app.core.middleware import AuthContext
from app.core.permissions import PERMISSION_CHAT_ASK
from app.schemas.dashboard import (
    DashboardCreateFromQuery,
    DashboardOut,
    DashboardRunOut,
    DashboardUpdate,
    SubscriptionCreate,
    SubscriptionDispatchOut,
    SubscriptionOut,
    SubscriptionUpdate,
)
from app.services.dashboard import DashboardService

router = APIRouter(prefix="/api/v1/dashboards", tags=["dashboard"])
subs_router = APIRouter(prefix="/api/v1/subscriptions", tags=["dashboard"])

_Auth = Annotated[AuthContext, Depends(require_permission(PERMISSION_CHAT_ASK))]


def get_dashboard_service(request: Request) -> DashboardService:
    service: DashboardService | None = getattr(request.app.state, "dashboard_service", None)
    if service is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "看板服务未初始化")
    return service


_Service = Annotated[DashboardService, Depends(get_dashboard_service)]


@router.get("", response_model=list[DashboardOut], summary="看板列表：本人 + 非私有")
async def list_dashboards(auth: _Auth, service: _Service) -> list[DashboardOut]:
    return [DashboardOut(**item) for item in await service.list_for(auth.sub)]


@router.post(
    "",
    response_model=DashboardOut,
    status_code=201,
    summary="从历史查询固化看板：SQL 取查询记录，不接受前端回传",
)
async def create_dashboard(
    payload: DashboardCreateFromQuery, auth: _Auth, service: _Service
) -> DashboardOut:
    row = await service.create_from_query(
        subject_id=auth.sub,
        query_id=payload.query_id,
        name=payload.name,
        visibility=payload.visibility,
        chart_type=payload.chart_type,
        chart_config=payload.chart_config,
    )
    return DashboardOut(**row)


@router.get("/{dashboard_id}", response_model=DashboardOut, summary="看板详情")
async def get_dashboard(
    dashboard_id: int, auth: _Auth, service: _Service
) -> DashboardOut:
    return DashboardOut(**await service.get_for(dashboard_id, auth.sub))


@router.patch("/{dashboard_id}", response_model=DashboardOut, summary="改看板：创建人或管理员")
async def update_dashboard(
    dashboard_id: int, payload: DashboardUpdate, request: Request, auth: _Auth, service: _Service
) -> DashboardOut:
    admin = await is_admin(request, auth)
    row = await service.update(
        dashboard_id,
        subject_id=auth.sub,
        is_admin=admin,
        name=payload.name,
        chart_type=payload.chart_type,
        chart_config=payload.chart_config,
        visibility=payload.visibility,
    )
    return DashboardOut(**row)


@router.delete("/{dashboard_id}", status_code=204, summary="删除看板")
async def delete_dashboard(
    dashboard_id: int, request: Request, auth: _Auth, service: _Service
) -> Response:
    admin = await is_admin(request, auth)
    await service.delete(dashboard_id, subject_id=auth.sub, is_admin=admin)
    return Response(status_code=204)


@router.post("/{dashboard_id}/run", response_model=DashboardRunOut, summary="重跑看板：按当前人数据范围")
async def run_dashboard(
    dashboard_id: int, auth: _Auth, service: _Service
) -> DashboardRunOut:
    run = await service.run(dashboard_id, subject_id=auth.sub)
    return DashboardRunOut(
        dashboard_id=run.dashboard_id,
        name=run.name,
        columns=run.columns,
        rows=run.rows,
        row_count=run.row_count,
        truncated=run.truncated,
        duration_ms=run.duration_ms,
        policy_hash=run.policy_hash,
        sql_text=run.sql_text,
        executed_at=run.executed_at,
    )


@router.get(
    "/{dashboard_id}/subscriptions",
    response_model=list[SubscriptionOut],
    summary="订阅列表：创建人或管理员",
)
async def list_subscriptions(
    dashboard_id: int, request: Request, auth: _Auth, service: _Service
) -> list[SubscriptionOut]:
    admin = await is_admin(request, auth)
    rows = await service.list_subscriptions(
        dashboard_id, subject_id=auth.sub, is_admin=admin
    )
    return [SubscriptionOut(**row) for row in rows]


@router.post(
    "/{dashboard_id}/subscriptions",
    response_model=SubscriptionOut,
    status_code=201,
    summary="新建订阅：cron 五段式，Asia/Shanghai 语义",
)
async def create_subscription(
    dashboard_id: int,
    payload: SubscriptionCreate,
    request: Request,
    auth: _Auth,
    service: _Service,
) -> SubscriptionOut:
    admin = await is_admin(request, auth)
    row = await service.add_subscription(
        dashboard_id,
        subject_id=auth.sub,
        is_admin=admin,
        channel=payload.channel,
        target=payload.target,
        cron=payload.cron,
        enabled=payload.enabled,
    )
    return SubscriptionOut(**row)


@subs_router.patch("/{subscription_id}", response_model=SubscriptionOut, summary="改订阅：创建人或管理员")
async def update_subscription(
    subscription_id: int,
    payload: SubscriptionUpdate,
    request: Request,
    auth: _Auth,
    service: _Service,
) -> SubscriptionOut:
    admin = await is_admin(request, auth)
    row = await service.update_subscription(
        subscription_id,
        subject_id=auth.sub,
        is_admin=admin,
        target=payload.target,
        cron=payload.cron,
        enabled=payload.enabled,
    )
    return SubscriptionOut(**row)


@subs_router.delete("/{subscription_id}", status_code=204, summary="删除订阅")
async def delete_subscription(
    subscription_id: int, request: Request, auth: _Auth, service: _Service
) -> Response:
    admin = await is_admin(request, auth)
    await service.delete_subscription(
        subscription_id, subject_id=auth.sub, is_admin=admin
    )
    return Response(status_code=204)


@subs_router.post(
    "/{subscription_id}/send",
    response_model=SubscriptionDispatchOut,
    summary="立即发送一次：验证目标可达与数据口径",
)
async def send_subscription(
    subscription_id: int, request: Request, auth: _Auth, service: _Service
) -> SubscriptionDispatchOut:
    admin = await is_admin(request, auth)
    result = await service.send_now(
        subscription_id, subject_id=auth.sub, is_admin=admin
    )
    return SubscriptionDispatchOut(**result)
