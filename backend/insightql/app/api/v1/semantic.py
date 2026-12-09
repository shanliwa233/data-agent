"""语义模型接口（P1-02/P1-03）：版本、发布、回滚、指标与 Join 路径。

写操作要求 `text2sql:semantic:edit`，发布/回滚要求 `text2sql:semantic:publish`；
版本冲突统一 409 `SEMANTIC_VERSION_CONFLICT`，校验失败 422 `INVALID_ARGUMENT`。
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import get_semantic_service, require_permission
from app.core.middleware import AuthContext
from app.core.permissions import PERMISSION_SEMANTIC_EDIT, PERMISSION_SEMANTIC_PUBLISH
from app.schemas.semantic import (
    JoinPathCreate,
    JoinPathOut,
    MetricCreate,
    MetricOut,
    ModelCreate,
    ModelUpdate,
    ModelVersionDetail,
    ModelVersionOut,
    PublishRequest,
    PublishResult,
    RollbackRequest,
    SemanticDatasourceOut,
)
from app.services.mdl import changed_metric_codes
from app.services.semantic_service import SemanticService

router = APIRouter(prefix="/api/v1/semantic", tags=["semantic"])

_EditAuth = Annotated[AuthContext, Depends(require_permission(PERMISSION_SEMANTIC_EDIT))]
_PublishAuth = Annotated[
    AuthContext, Depends(require_permission(PERMISSION_SEMANTIC_PUBLISH))
]
_Service = Annotated[SemanticService, Depends(get_semantic_service)]


def _detail(row: Any, document: Any, diff: Any = None) -> ModelVersionDetail:
    """把仓储行 + MDL + diff 组装成详情；仓储行是 dataclass，由 pydantic 校验。"""
    payload = ModelVersionOut.model_validate(row).model_dump()
    payload["mdl"] = document
    payload["diff"] = diff
    return ModelVersionDetail.model_validate(payload)


@router.get(
    "/datasources",
    response_model=list[SemanticDatasourceOut],
    summary="语义页数据源下拉",
)
async def list_datasources(auth: _EditAuth, service: _Service) -> list[SemanticDatasourceOut]:
    rows = await service.list_datasources()
    return [SemanticDatasourceOut.model_validate(row) for row in rows]


@router.get("/models", response_model=list[ModelVersionOut], summary="语义模型版本列表")
async def list_models(
    datasource_id: int, auth: _EditAuth, service: _Service
) -> list[ModelVersionOut]:
    rows = await service.list_versions(datasource_id)
    return [ModelVersionOut.model_validate(row) for row in rows]


@router.post(
    "/models",
    response_model=ModelVersionDetail,
    status_code=status.HTTP_201_CREATED,
    summary="新建草稿（省略 mdl 时复制生效版本）",
)
async def create_model(
    payload: ModelCreate, auth: _EditAuth, service: _Service
) -> ModelVersionDetail:
    row, document = await service.create_draft(payload, operator=auth.sub)
    return _detail(row, document)


@router.get(
    "/models/{model_id}", response_model=ModelVersionDetail, summary="版本详情与 diff"
)
async def get_model(model_id: int, auth: _EditAuth, service: _Service) -> ModelVersionDetail:
    row, document, diff = await service.version_with_diff(model_id)
    return _detail(row, document, diff)


@router.put("/models/{model_id}", response_model=ModelVersionDetail, summary="替换草稿 MDL")
async def update_model(
    model_id: int, payload: ModelUpdate, auth: _EditAuth, service: _Service
) -> ModelVersionDetail:
    row, document = await service.update_draft(model_id, payload)
    return _detail(row, document)


@router.delete(
    "/models/{model_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除草稿"
)
async def delete_model(model_id: int, auth: _EditAuth, service: _Service) -> Response:
    await service.delete_draft(model_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/models/{model_id}/publish", response_model=PublishResult, summary="发布语义模型版本"
)
async def publish_model(
    model_id: int, payload: PublishRequest, auth: _PublishAuth, service: _Service
) -> PublishResult:
    row, _document, diff = await service.publish(
        model_id,
        changelog=payload.changelog,
        operator=auth.sub,
        expected_version=payload.expected_version,
    )
    return PublishResult(
        version=ModelVersionOut.model_validate(row),
        diff=diff,
        changed_metrics=changed_metric_codes(diff),
    )


@router.post(
    "/models/{model_id}/rollback",
    response_model=PublishResult,
    summary="回滚到指定版本（旧版本 re-publish）",
)
async def rollback_model(
    model_id: int, payload: RollbackRequest, auth: _PublishAuth, service: _Service
) -> PublishResult:
    row, _document, diff, rolled = await service.rollback(
        model_id, changelog=payload.changelog, operator=auth.sub
    )
    return PublishResult(
        version=ModelVersionOut.model_validate(row),
        diff=diff,
        changed_metrics=changed_metric_codes(diff),
        rolled_back=rolled,
    )


@router.get("/metrics", response_model=list[MetricOut], summary="指标列表")
async def list_metrics(
    datasource_id: int,
    auth: _EditAuth,
    service: _Service,
    model_id: int | None = Query(default=None),
) -> list[MetricOut]:
    rows = await service.list_metrics(datasource_id, model_id)
    return [MetricOut.model_validate(row) for row in rows]


@router.post(
    "/metrics",
    response_model=MetricOut,
    status_code=status.HTTP_201_CREATED,
    summary="新增指标（写入草稿，发布后生效）",
)
async def create_metric(
    payload: MetricCreate, auth: _EditAuth, service: _Service
) -> MetricOut:
    row = await service.add_metric(payload)
    return MetricOut.model_validate(row)


@router.put("/metrics/{code}", response_model=MetricOut, summary="修改指标（仅草稿）")
async def update_metric(
    code: str,
    datasource_id: int,
    payload: MetricCreate,
    auth: _EditAuth,
    service: _Service,
) -> MetricOut:
    row = await service.update_metric(datasource_id, code, payload)
    return MetricOut.model_validate(row)


@router.delete(
    "/metrics/{code}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除指标（仅草稿）",
)
async def delete_metric(
    code: str, datasource_id: int, auth: _EditAuth, service: _Service
) -> Response:
    await service.delete_metric(datasource_id, code)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/join-paths", response_model=list[JoinPathOut], summary="Join 路径列表")
async def list_join_paths(
    datasource_id: int,
    auth: _EditAuth,
    service: _Service,
    model_id: int | None = Query(default=None),
) -> list[JoinPathOut]:
    rows = await service.list_join_paths(datasource_id, model_id)
    return [JoinPathOut.model_validate(row) for row in rows]


@router.post(
    "/join-paths",
    response_model=JoinPathOut,
    status_code=status.HTTP_201_CREATED,
    summary="新增 Join 路径（两端必须是已声明实体表）",
)
async def create_join_path(
    payload: JoinPathCreate, auth: _EditAuth, service: _Service
) -> JoinPathOut:
    row = await service.add_join_path(payload)
    return JoinPathOut.model_validate(row)


@router.delete(
    "/join-paths/{path_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除 Join 路径（仅草稿）",
)
async def delete_join_path(
    path_id: int, datasource_id: int, auth: _EditAuth, service: _Service
) -> Response:
    await service.delete_join_path(datasource_id, path_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)