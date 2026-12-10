"""审计对账接口（P2-18）：按日核对业务事件与 outbox 条数。

只读接口，权限点 `text2sql:audit:read`。对账结果同时写 `t2sql_audit_reconcile_diff`
指标，看板与告警都用同一个数，不允许两处各算一套。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import text

from app.api.deps import require_permission
from app.core.errors import ApiError
from app.core.metrics import set_audit_reconcile_diff
from app.core.middleware import AuthContext
from app.core.permissions import PERMISSION_AUDIT_READ
from app.services.reconcile import reconcile_day, yesterday_shanghai

router = APIRouter(prefix="/api/v1/audit", tags=["audit"])

_Auth = Annotated[AuthContext, Depends(require_permission(PERMISSION_AUDIT_READ))]


class ReconcilePairOut(BaseModel):
    event: str
    expected: int
    actual: int
    diff: int


class ReconcileOut(BaseModel):
    day: date
    ok: bool
    total_diff: int
    pairs: list[ReconcilePairOut]


def _sessionmaker(request: Request):
    factory = getattr(request.app.state, "sessionmaker", None)
    if factory is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "数据库会话未初始化")
    return factory


@router.get("/reconcile", response_model=ReconcileOut, summary="审计对账：默认昨天（Asia/Shanghai）")
async def reconcile(
    request: Request,
    auth: _Auth,
    day: Annotated[date | None, Query(description="对账自然日，缺省昨天")] = None,
) -> ReconcileOut:
    target = day or yesterday_shanghai()
    async with _sessionmaker(request)() as session:
        result = await reconcile_day(session, target)
    set_audit_reconcile_diff(result.total_diff)
    return ReconcileOut(**result.to_dict())


class ReconcileReportOut(BaseModel):
    day: date
    scope: str
    total_diff: int
    pending: int
    lag_seconds: float
    frozen: bool
    updated_at: datetime
    detail: dict[str, Any]


@router.get(
    "/reconcile/reports",
    response_model=list[ReconcileReportOut],
    summary="对账报表：每日全量与巡检快照（差异非 0 的行 frozen=true）",
)
async def reconcile_reports(
    request: Request,
    auth: _Auth,
    limit: Annotated[int, Query(ge=1, le=60, description="返回最近多少行")] = 14,
) -> list[ReconcileReportOut]:
    async with _sessionmaker(request)() as session:
        rows = await session.execute(
            text(
                """
                SELECT day, scope, total_diff, pending, lag_seconds, frozen, updated_at, detail
                FROM t2sql.audit_reconcile_report
                ORDER BY day DESC, scope
                LIMIT :limit
                """
            ),
            {"limit": limit},
        )
        return [
            ReconcileReportOut(
                day=row.day,
                scope=row.scope,
                total_diff=row.total_diff,
                pending=row.pending,
                lag_seconds=float(row.lag_seconds),
                frozen=row.frozen,
                updated_at=row.updated_at,
                detail=row.detail or {},
            )
            for row in rows
        ]
