"""发布灰度与回滚接口（P2-05 / P2-08）：按 sub 稳定分桶，回档留审计。

- 灰度只调比例，不替换线上版本；比例为 0 即退出灰度；
- 回滚只允许回到历史版本，不接受「临时改正文」；
- 每次灰度调整与回滚都写 `prompt.canary` / `prompt.rollback` 审计事件。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session, require_permission
from app.core.errors import ApiError
from app.core.ids import prefixed_event_id
from app.core.middleware import AuthContext
from app.core.permissions import PERMISSION_SEMANTIC_PUBLISH
from app.repositories import eval as eval_repo
from app.repositories import prompts as prompt_repo
from app.services.rollout import CANARY_STEPS, bucket_of, in_canary

router = APIRouter(prefix="/api/v1/admin/releases", tags=["releases"])

_PublishAuth = Annotated[
    AuthContext, Depends(require_permission(PERMISSION_SEMANTIC_PUBLISH))
]
_Session = Annotated[AsyncSession, Depends(get_session)]


class ReleaseVersionOut(BaseModel):
    id: int
    code: str
    version: int
    status: str
    canary_percent: int
    gate_result: dict[str, Any] | None
    published_at: str | None


class CanaryIn(BaseModel):
    version_id: int
    percent: int = Field(ge=0, le=100)


class RollbackIn(BaseModel):
    reason: str = Field(min_length=2, max_length=200)


class BucketOut(BaseModel):
    sub: str
    bucket: int
    percent: int
    hit: bool
    steps: list[int]


def _version_out(row: prompt_repo.PromptVersionRow) -> ReleaseVersionOut:
    return ReleaseVersionOut(
        id=row.id,
        code=row.code,
        version=row.version,
        status=row.status,
        canary_percent=row.canary_percent,
        gate_result=row.gate_result,
        published_at=row.published_at,
    )


@router.get("", response_model=list[ReleaseVersionOut], summary="模板版本与灰度状态")
async def list_releases(
    auth: _PublishAuth, session: _Session, code: str = "sql_generate"
) -> list[ReleaseVersionOut]:
    return [_version_out(row) for row in await prompt_repo.list_versions(session, code)]


@router.get("/{code}/bucket", response_model=BucketOut, summary="当前用户灰度桶位")
async def my_bucket(
    code: str,
    auth: _PublishAuth,
    sub: str | None = None,
    percent: int = 0,
) -> BucketOut:
    """`sub`/`percent` 可显式传，用于解释某用户为何命中；不传则看调用者自己。"""
    target = sub or auth.sub
    if percent not in (0, *CANARY_STEPS):
        raise ApiError(422, "INVALID_ARGUMENT", f"灰度比例只支持 {CANARY_STEPS} 与 0")
    return BucketOut(
        sub=target,
        bucket=bucket_of(target, salt=code),
        percent=percent,
        hit=in_canary(target, percent, salt=code),
        steps=list(CANARY_STEPS),
    )


@router.put(
    "/{code}/canary", response_model=ReleaseVersionOut, summary="调整灰度比例"
)
async def set_canary(
    code: str,
    payload: CanaryIn,
    auth: _PublishAuth,
    session: _Session,
    request: Request,
) -> ReleaseVersionOut:
    if payload.percent not in (0, *CANARY_STEPS):
        raise ApiError(422, "INVALID_ARGUMENT", f"灰度比例只支持 {CANARY_STEPS} 与 0")
    try:
        row = await prompt_repo.set_canary(session, code, payload.version_id, payload.percent)
    except prompt_repo.CanaryRejected as exc:
        raise ApiError(409, "SEMANTIC_VERSION_CONFLICT", str(exc)) from exc
    except ValueError as exc:
        raise ApiError(404, "INVALID_ARGUMENT", str(exc)) from exc
    await eval_repo.insert_audit_event(
        session,
        prefixed_event_id("canary"),
        {
            "event": "prompt.canary",
            "operator": auth.sub,
            "template": code,
            "version": row.version,
            "percent": payload.percent,
            "trace_id": getattr(request.state, "trace_id", ""),
            "occurred_at": datetime.now(UTC).isoformat(),
        },
    )
    await session.commit()
    return _version_out(row)


@router.post(
    "/{code}/rollback", response_model=ReleaseVersionOut, summary="回滚到上一版本"
)
async def rollback(
    code: str,
    payload: RollbackIn,
    auth: _PublishAuth,
    session: _Session,
    request: Request,
) -> ReleaseVersionOut:
    try:
        row = await prompt_repo.rollback_previous(session, code)
    except ValueError as exc:
        raise ApiError(409, "SEMANTIC_VERSION_CONFLICT", str(exc)) from exc
    await eval_repo.insert_audit_event(
        session,
        prefixed_event_id("rollback"),
        {
            "event": "prompt.rollback",
            "operator": auth.sub,
            "template": code,
            "restored_version": row.version,
            "reason": payload.reason,
            "gate_result": row.gate_result,
            "trace_id": getattr(request.state, "trace_id", ""),
            "occurred_at": datetime.now(UTC).isoformat(),
        },
    )
    await session.commit()
    return _version_out(row)


@router.get(
    "/{code}/hit", response_model=dict[str, Any], summary="按 sub 判定灰度命中"
)
async def hit(
    code: str, sub: str, percent: int, auth: _PublishAuth
) -> dict[str, Any]:
    """给演练用：不传真实令牌也能验证同一 sub 始终命中同一侧。"""
    return {
        "sub": sub,
        "bucket": bucket_of(sub, salt=code),
        "percent": percent,
        "hit": in_canary(sub, percent, salt=code),
    }
