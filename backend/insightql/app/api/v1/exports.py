"""导出接口（P2-13）：创建任务、查列表、取预签名下载地址。

权限点 `text2sql:query:export`：能看数字不等于能带走数字，导出单独授权。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.deps import is_admin, require_permission
from app.core.errors import ApiError
from app.core.middleware import AuthContext
from app.core.permissions import PERMISSION_QUERY_EXPORT
from app.schemas.dashboard import ExportCreate, ExportOut
from app.services.export import ExportService

router = APIRouter(prefix="/api/v1/exports", tags=["export"])

_Auth = Annotated[AuthContext, Depends(require_permission(PERMISSION_QUERY_EXPORT))]


def get_export_service(request: Request) -> ExportService:
    service: ExportService | None = getattr(request.app.state, "export_service", None)
    if service is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "导出服务未初始化")
    return service


_Service = Annotated[ExportService, Depends(get_export_service)]


@router.post(
    "",
    response_model=ExportOut,
    status_code=202,
    summary="创建导出任务：只允许导出自己的查询，上限 5,000 行",
)
async def create_export(
    payload: ExportCreate, auth: _Auth, service: _Service
) -> ExportOut:
    job = await service.create(
        query_id=payload.query_id,
        subject_id=auth.sub,
        fmt=payload.format,
        row_limit=payload.row_limit,
    )
    return ExportOut(**job)


@router.get("", response_model=list[ExportOut], summary="我的导出任务：最近 20 条")
async def list_exports(auth: _Auth, service: _Service) -> list[ExportOut]:
    return [ExportOut(**row) for row in await service.list_for(auth.sub)]


@router.get("/{job_id}", response_model=ExportOut, summary="导出详情：成功时带预签名地址")
async def get_export(
    job_id: int, request: Request, auth: _Auth, service: _Service
) -> ExportOut:
    admin = await is_admin(request, auth)
    row = await service.get(job_id, subject_id=auth.sub, is_admin=admin)
    return ExportOut(**row)
