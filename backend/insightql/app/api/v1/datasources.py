"""数据源接口（P0-13 / P0-14）：CRUD、连通性测试、立即同步、字段只读视图、范围预览。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import get_auth, get_authz_client, get_datasource_service, require_permission
from app.clients.authz import AuthzClient
from app.core.middleware import AuthContext
from app.core.permissions import PERMISSION_DATASOURCE_MANAGE
from app.schemas.datasource import (
    ConnectionTestResult,
    DataScopeOut,
    DatasourceCreate,
    DatasourceOut,
    SyncDiff,
    TableMetaOut,
)
from app.services.datasources import DatasourceService

router = APIRouter(prefix="/api/v1/datasources", tags=["datasources"])

_ManageAuth = Annotated[AuthContext, Depends(require_permission(PERMISSION_DATASOURCE_MANAGE))]
_Service = Annotated[DatasourceService, Depends(get_datasource_service)]
_Authz = Annotated[AuthzClient, Depends(get_authz_client)]


@router.get("", response_model=list[DatasourceOut], summary="数据源列表")
async def list_datasources(auth: _ManageAuth, service: _Service) -> list[DatasourceOut]:
    rows = await service.list_all()
    return [DatasourceOut.model_validate(row) for row in rows]


@router.post(
    "",
    response_model=DatasourceOut,
    status_code=status.HTTP_201_CREATED,
    summary="新建数据源",
)
async def create_datasource(
    payload: DatasourceCreate, auth: _ManageAuth, service: _Service
) -> DatasourceOut:
    row = await service.create(payload, created_by=auth.sub)
    return DatasourceOut.model_validate(row)


@router.get("/{datasource_id}", response_model=DatasourceOut, summary="数据源详情")
async def get_datasource(datasource_id: int, auth: _ManageAuth, service: _Service) -> DatasourceOut:
    row = await service.get(datasource_id)
    return DatasourceOut.model_validate(row)


@router.post("/{datasource_id}/test", response_model=ConnectionTestResult, summary="只读连通性测试")
async def test_datasource(
    datasource_id: int, auth: _ManageAuth, service: _Service
) -> ConnectionTestResult:
    return await service.test_connection(datasource_id)


@router.post("/{datasource_id}/sync", response_model=SyncDiff, summary="立即同步 Schema")
async def sync_datasource(datasource_id: int, auth: _ManageAuth, service: _Service) -> SyncDiff:
    return await service.sync(datasource_id)


@router.get(
    "/{datasource_id}/tables",
    response_model=list[TableMetaOut],
    summary="已同步的表与字段（只读）",
)
async def list_tables(
    datasource_id: int, auth: _ManageAuth, service: _Service
) -> list[TableMetaOut]:
    return await service.snapshot(datasource_id)


@router.get(
    "/{datasource_id}/scope",
    response_model=DataScopeOut,
    summary="当前账号在该数据源上的数据范围（来自认证中心，60s 缓存）",
)
async def preview_scope(
    datasource_id: int,
    auth: Annotated[AuthContext, Depends(get_auth)],
    service: _Service,
    authz: _Authz,
) -> DataScopeOut:
    row = await service.get(datasource_id)
    scope = await authz.data_scope(auth.sub, row.code, auth.token)
    return DataScopeOut(
        datasource=scope.datasource,
        tables=scope.tables,
        deny_tables=scope.deny_tables,
        row_filter=scope.row_filter,
        deny_columns=scope.deny_columns,
        mask_columns=scope.mask_columns,
        policy_hash=scope.policy_hash,
        expires_in=scope.expires_in,
    )


@router.delete(
    "/{datasource_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="停用并删除数据源（保留审计事件）",
)
async def delete_datasource(datasource_id: int, auth: _ManageAuth, service: _Service) -> Response:
    await service.delete(datasource_id, operator=auth.sub)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
