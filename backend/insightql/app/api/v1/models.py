"""模型配置接口（P1-15）：列表、单价/权重/状态维护、连通性自检。

Key 只展示 KMS 引用（`kms://...`），接口不回显任何明文；修改走
`model.config.change` 审计事件（before/after 只带可展示字段）。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session, require_permission
from app.core.errors import ApiError
from app.core.middleware import AuthContext
from app.core.permissions import PERMISSION_ADMIN, PERMISSION_SEMANTIC_EDIT
from app.repositories import models as model_repo
from app.repositories import queries as query_repo

router = APIRouter(prefix="/api/v1/models", tags=["models"])

_ReadAuth = Annotated[AuthContext, Depends(require_permission(PERMISSION_SEMANTIC_EDIT))]
_WriteAuth = Annotated[AuthContext, Depends(require_permission(PERMISSION_ADMIN))]
_Session = Annotated[AsyncSession, Depends(get_session)]


class ModelUsageOut(BaseModel):
    calls_7d: int = 0
    tokens_in_7d: int = 0
    tokens_out_7d: int = 0
    cost_7d: float = 0.0
    cost_per_call: float = 0.0


class ModelOut(BaseModel):
    code: str
    provider: str
    model_name: str
    capability: str
    endpoint: str
    secret_ref: str | None
    params: dict[str, object]
    weight: int
    concurrency: int
    timeout_ms: int
    status: str
    price_in: float
    price_out: float
    fallback_code: str | None
    usage: ModelUsageOut


class ModelListOut(BaseModel):
    items: list[ModelOut]
    fallback_chain: list[str]


class ModelUpdateIn(BaseModel):
    weight: int = Field(ge=0, le=100)
    status: str = Field(pattern="^(active|canary|disabled)$")
    price_in: float = Field(ge=0, le=1000)
    price_out: float = Field(ge=0, le=1000)
    concurrency: int = Field(ge=1, le=64)
    timeout_ms: int = Field(ge=1000, le=120_000)


class ModelHealthOut(BaseModel):
    code: str
    status: str
    configured: bool
    provider: str
    model_name: str


def _fallback_code(code: str) -> str | None:
    return "sql-v3-lite" if code == "sql-v3" else None


@router.get("", response_model=ModelListOut, summary="模型清单与近 7 天成本")
async def list_models(auth: _ReadAuth, session: _Session) -> ModelListOut:
    rows = await model_repo.list_model_rows(session)
    usage = {item.model_code: item for item in await model_repo.model_usage(session)}
    items: list[ModelOut] = []
    for row in rows:
        stat = usage.get(row.code)
        cost = stat.cost if stat else 0.0
        calls = stat.calls if stat else 0
        items.append(
            ModelOut(
                code=row.code,
                provider=row.provider,
                model_name=row.model_name,
                capability=row.capability,
                endpoint=row.endpoint,
                secret_ref=row.secret_ref,
                params=dict(row.params),
                weight=row.weight,
                concurrency=row.concurrency,
                timeout_ms=row.timeout_ms,
                status=row.status,
                price_in=row.price_in,
                price_out=row.price_out,
                fallback_code=_fallback_code(row.code),
                usage=ModelUsageOut(
                    calls_7d=calls,
                    tokens_in_7d=stat.tokens_in if stat else 0,
                    tokens_out_7d=stat.tokens_out if stat else 0,
                    cost_7d=round(cost, 6),
                    cost_per_call=round(cost / calls, 6) if calls else 0.0,
                ),
            )
        )
    return ModelListOut(items=items, fallback_chain=["sql-v3", "sql-v3-lite"])


@router.patch("/{code}", response_model=ModelOut, summary="更新权重/状态/单价")
async def update_model(
    code: str,
    payload: ModelUpdateIn,
    auth: _WriteAuth,
    session: _Session,
    request: Request,
) -> ModelOut:
    before = await model_repo.get_model_row(session, code)
    if before is None:
        raise ApiError(404, "INVALID_ARGUMENT", "模型不存在")
    if payload.status == "disabled" and code == "sql-v3":
        raise ApiError(422, "INVALID_ARGUMENT", "主模型不允许直接禁用，请先切换降级链")
    try:
        row = await model_repo.update_model_row(
            session,
            code,
            weight=payload.weight,
            status=payload.status,
            price_in=payload.price_in,
            price_out=payload.price_out,
            concurrency=payload.concurrency,
            timeout_ms=payload.timeout_ms,
        )
    except ValueError as exc:
        raise ApiError(422, "INVALID_ARGUMENT", str(exc)) from exc
    assert row is not None
    await query_repo.insert_audit_event(
        session,
        event_id=f"model-{uuid.uuid4().hex}",
        payload={
            "event": "model.config.change",
            "ts": datetime.now(UTC).isoformat(timespec="seconds"),
            "actor": auth.sub,
            "trace_id": getattr(request.state, "trace_id", ""),
            "data": {
                "operator": auth.sub,
                "model": code,
                "before": {
                    "weight": before.weight,
                    "status": before.status,
                    "price_in": before.price_in,
                    "price_out": before.price_out,
                },
                "after": {
                    "weight": row.weight,
                    "status": row.status,
                    "price_in": row.price_in,
                    "price_out": row.price_out,
                },
            },
        },
    )
    await session.commit()
    return ModelOut(
        code=row.code,
        provider=row.provider,
        model_name=row.model_name,
        capability=row.capability,
        endpoint=row.endpoint,
        secret_ref=row.secret_ref,
        params=dict(row.params),
        weight=row.weight,
        concurrency=row.concurrency,
        timeout_ms=row.timeout_ms,
        status=row.status,
        price_in=row.price_in,
        price_out=row.price_out,
        fallback_code=_fallback_code(row.code),
        usage=ModelUsageOut(),
    )


@router.get("/{code}/health", response_model=ModelHealthOut, summary="配置自检")
async def model_health(code: str, auth: _ReadAuth, session: _Session) -> ModelHealthOut:
    row = await model_repo.get_model_row(session, code)
    if row is None:
        raise ApiError(404, "INVALID_ARGUMENT", "模型不存在")
    configured = bool(row.endpoint and row.secret_ref)
    return ModelHealthOut(
        code=row.code,
        status="configured" if configured else "unconfigured",
        configured=configured,
        provider=row.provider,
        model_name=row.model_name,
    )