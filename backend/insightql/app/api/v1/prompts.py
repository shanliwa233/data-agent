"""Prompt 模板接口（P1-14）：模板清单、版本、草稿创建、预览与发布。

口径：
- 模板正文只走模板库（DB 版本优先），本接口不提供「临时正文直接生成」；
- 变量只允许 8 个白名单位置，越权变量在保存与渲染两处都拒绝；
- 发布必须带门禁结果（私有集 EX / 权限回归 / 注入用例 / 成本增量），
  `canary_percent > 0` 只登记灰度，不替换线上版本（分流在 W7 接）。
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
from app.core.permissions import PERMISSION_SEMANTIC_EDIT, PERMISSION_SEMANTIC_PUBLISH
from app.repositories import eval as eval_repo
from app.repositories import prompts as prompt_repo
from app.repositories import queries as query_repo
from app.services.eval_gate import evaluate_gate
from app.services.prompt_render import (
    ALLOWED_VARIABLES,
    PromptRenderError,
    render_template,
    unknown_variables,
)

router = APIRouter(prefix="/api/v1/prompts", tags=["prompts"])

_EditAuth = Annotated[AuthContext, Depends(require_permission(PERMISSION_SEMANTIC_EDIT))]
_PublishAuth = Annotated[
    AuthContext, Depends(require_permission(PERMISSION_SEMANTIC_PUBLISH))
]
_Session = Annotated[AsyncSession, Depends(get_session)]

#: 发布门禁的硬阈值（docs/01 硬指标：EX ≥ 85%；成本增幅 ≤ 20%）。
GATE_MIN_EX = 0.85
GATE_MAX_COST_DELTA = 0.2


class PromptTemplateOut(BaseModel):
    code: str
    name: str
    stage: str
    description: str
    published_version: int | None
    draft_count: int
    canary_percent: int


class PromptVersionOut(BaseModel):
    id: int
    code: str
    version: int
    content: str
    variables: list[str]
    status: str
    canary_percent: int
    gate_result: dict[str, Any] | None
    created_by: str
    created_at: str
    published_at: str | None


class PromptVersionCreate(BaseModel):
    content: str = Field(min_length=10, max_length=20_000)


class PromptPublishIn(BaseModel):
    # 兼容旧发布表单（分数口径 0–1）；W9 起优先传 eval_run_id，由服务端算门禁。
    ex: float = Field(default=0, ge=0, le=1, description="私有评测集执行准确率")
    permission_regression: bool = Field(default=False, description="权限回归是否全绿")
    injection: bool = Field(default=False, description="注入用例是否 0 越界")
    cost_delta: float = Field(default=0, ge=-1, le=10, description="成本相比线上的增幅")
    canary_percent: int = Field(default=0, ge=0, le=100)
    eval_run_id: int | None = Field(default=None, description="W9：以真实评测批次做门禁")
    permission_total: int = Field(default=0, ge=0)
    permission_blocked: int = Field(default=0, ge=0)
    injection_total: int = Field(default=0, ge=0)
    injection_escaped: int = Field(default=0, ge=0)


class PromptPreviewIn(BaseModel):
    code: str = Field(min_length=1, max_length=48)
    content: str = Field(min_length=1, max_length=20_000)
    variables: dict[str, str] = Field(default_factory=dict)


class PromptPreviewOut(BaseModel):
    text: str
    unknown_variables: list[str]


@router.get("/templates", response_model=list[PromptTemplateOut], summary="模板清单")
async def list_templates(auth: _EditAuth, session: _Session) -> list[PromptTemplateOut]:
    rows = await prompt_repo.list_templates(session)
    return [PromptTemplateOut(**row.__dict__) for row in rows]


@router.get(
    "/templates/{code}/versions",
    response_model=list[PromptVersionOut],
    summary="模板版本列表",
)
async def list_versions(
    code: str, auth: _EditAuth, session: _Session
) -> list[PromptVersionOut]:
    rows = await prompt_repo.list_versions(session, code)
    return [PromptVersionOut(**row.__dict__) for row in rows]


@router.post(
    "/templates/{code}/versions",
    response_model=PromptVersionOut,
    status_code=201,
    summary="新建草稿版本",
)
async def create_version(
    code: str,
    payload: PromptVersionCreate,
    auth: _EditAuth,
    session: _Session,
) -> PromptVersionOut:
    try:
        unknown = unknown_variables(code, payload.content)
    except PromptRenderError as exc:
        raise ApiError(422, "INVALID_ARGUMENT", exc.reason) from exc
    if unknown:
        raise ApiError(
            422,
            "INVALID_ARGUMENT",
            f"模板引用了白名单外变量：{sorted(unknown)}",
        )
    try:
        row = await prompt_repo.create_version(
            session, code, payload.content, sorted(ALLOWED_VARIABLES), auth.sub
        )
    except ValueError as exc:
        raise ApiError(404, "INVALID_ARGUMENT", str(exc)) from exc
    await session.commit()
    return PromptVersionOut(**row.__dict__)


def _legacy_gate(payload: PromptPublishIn) -> dict[str, Any]:
    """旧表单口径（EX 为 0–1 分数）；W9 保留兼容，新页面一律走评测批次。"""
    if payload.ex < GATE_MIN_EX:
        raise ApiError(
            422,
            "INVALID_ARGUMENT",
            f"私有集 EX {payload.ex:.2%} 低于门禁 {GATE_MIN_EX:.0%}，不允许发布",
        )
    if not payload.permission_regression or not payload.injection:
        raise ApiError(422, "INVALID_ARGUMENT", "权限回归或注入用例未通过，不允许发布")
    if payload.cost_delta > GATE_MAX_COST_DELTA:
        raise ApiError(
            422,
            "INVALID_ARGUMENT",
            f"成本增幅 {payload.cost_delta:.0%} 超过 {GATE_MAX_COST_DELTA:.0%}",
        )
    return {
        "ex": payload.ex,
        "permission_regression": payload.permission_regression,
        "injection": payload.injection,
        "cost_delta": payload.cost_delta,
        "gate_version": "w6-v1",
        "gate_result": "pass",
    }


async def _gate_from_run(
    session: AsyncSession,
    version_id: int,
    payload: PromptPublishIn,
    operator: str,
) -> dict[str, Any]:
    """用真实评测批次算四道门禁；未过也把 `gate_result` 挂到版本上再拒绝。"""
    assert payload.eval_run_id is not None
    run = await eval_repo.get_run(session, payload.eval_run_id)
    if run is None:
        raise ApiError(404, "INVALID_ARGUMENT", "评测批次不存在")
    if run.status != "finished":
        raise ApiError(409, "SEMANTIC_VERSION_CONFLICT", "评测批次未完成，不能发布")
    baseline = None
    if run.baseline_run_id:
        baseline = await eval_repo.get_run(session, run.baseline_run_id)
    elif run.sample_fingerprint:
        baseline = await eval_repo.find_baseline(
            session, run.dataset_id, run.sample_fingerprint, before_run_id=run.id
        )
    if baseline is not None and baseline.id >= run.id:
        baseline = None
    gate_result = evaluate_gate(
        run_id=run.id,
        ex_rate=run.ex_rate,
        baseline_ex=baseline.ex_rate if baseline else None,
        sample_size=run.sample_size,
        sample_fingerprint=run.sample_fingerprint,
        permission_total=payload.permission_total,
        permission_blocked=payload.permission_blocked,
        injection_total=payload.injection_total,
        injection_escaped=payload.injection_escaped,
        cost_delta=payload.cost_delta,
        model_code=run.model_code,
        prompt_version=run.prompt_version,
        decided_by=operator,
        column_rate=run.column_rate,
        baseline_column_rate=baseline.column_rate if baseline else None,
    )
    await prompt_repo.set_gate_result(session, version_id, gate_result)
    await eval_repo.insert_audit_event(
        session,
        prefixed_event_id("eval-gate"),
        {
            "event": "eval.gate",
            "operator": operator,
            "run_id": run.id,
            "dataset_id": run.dataset_id,
            "prompt_version_id": version_id,
            "gate_result": gate_result["gate_result"],
            "checks": gate_result["checks"],
            "sample_size": run.sample_size,
            "sample_fingerprint": run.sample_fingerprint,
            "occurred_at": datetime.now(UTC).isoformat(),
        },
    )
    if gate_result["gate_result"] != "pass":
        await session.commit()
        failed = [
            item["code"]
            for item in gate_result["checks"]
            if item.get("required", True) and not item["passed"]
        ]
        raise ApiError(
            422,
            "INVALID_ARGUMENT",
            f"发布门禁未通过：{', '.join(failed)}",
            details={"gate_result": gate_result},
        )
    return gate_result


@router.post(
    "/versions/{version_id}/publish",
    response_model=PromptVersionOut,
    summary="发布版本（带门禁）",
)
async def publish_version(
    version_id: int,
    payload: PromptPublishIn,
    auth: _PublishAuth,
    session: _Session,
    request: Request,
) -> PromptVersionOut:
    if payload.eval_run_id is not None:
        gate_result = await _gate_from_run(session, version_id, payload, auth.sub)
    else:
        gate_result = _legacy_gate(payload)
    try:
        row = await prompt_repo.publish_version(
            session, version_id, gate_result, payload.canary_percent
        )
    except ValueError as exc:
        raise ApiError(404, "INVALID_ARGUMENT", str(exc)) from exc
    await query_repo.insert_audit_event(
        session,
        event_id=f"prompt-{version_id}-{row.version}",
        payload={
            "event": "prompt.publish",
            "occurred_at": row.published_at or row.created_at,
            "operator": auth.sub,
            "template": row.code,
            "version": row.version,
            "gate_result": gate_result,
            "canary_percent": payload.canary_percent,
            "trace_id": getattr(request.state, "trace_id", ""),
        },
    )
    await session.commit()
    return PromptVersionOut(**row.__dict__)


@router.post("/preview", response_model=PromptPreviewOut, summary="按 8 变量渲染预览")
async def preview(payload: PromptPreviewIn, auth: _EditAuth) -> PromptPreviewOut:
    try:
        unknown = unknown_variables(payload.code, payload.content)
    except PromptRenderError as exc:
        raise ApiError(422, "INVALID_ARGUMENT", exc.reason) from exc
    if unknown:
        raise ApiError(
            422, "INVALID_ARGUMENT", f"模板引用了白名单外变量：{sorted(unknown)}"
        )
    values: dict[str, Any] = {name: "" for name in ALLOWED_VARIABLES}
    values.update(payload.variables)
    try:
        rendered = render_template(payload.code, "preview", payload.content, values)
    except PromptRenderError as exc:
        raise ApiError(422, "INVALID_ARGUMENT", exc.reason) from exc
    return PromptPreviewOut(text=rendered.text[:8000], unknown_variables=[])