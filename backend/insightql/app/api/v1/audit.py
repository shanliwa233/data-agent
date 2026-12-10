"""审计对账接口（P2-18）：按日核对业务事件与 outbox 条数。

只读接口，权限点 `text2sql:audit:read`。对账结果同时写 `t2sql_audit_reconcile_diff`
指标，看板与告警都用同一个数，不允许两处各算一套。
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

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
