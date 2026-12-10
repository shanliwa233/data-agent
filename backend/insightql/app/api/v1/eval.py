"""评测中心接口（P2-02 ~ P2-04）：数据集、用例、跑批、报告与门禁。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session, require_permission
from app.core.errors import ApiError
from app.core.ids import prefixed_event_id
from app.core.middleware import AuthContext
from app.core.permissions import PERMISSION_EVAL_RUN, PERMISSION_SEMANTIC_PUBLISH
from app.repositories import eval as eval_repo
from app.repositories import prompts as prompt_repo
from app.services.eval_gate import evaluate_gate

router = APIRouter(prefix="/api/v1/eval", tags=["eval"])

_EvalAuth = Annotated[AuthContext, Depends(require_permission(PERMISSION_EVAL_RUN))]
_PublishAuth = Annotated[
    AuthContext, Depends(require_permission(PERMISSION_SEMANTIC_PUBLISH))
]
_Session = Annotated[AsyncSession, Depends(get_session)]


class DatasetOut(BaseModel):
    id: int
    name: str
    version: str
    kind: str
    datasource_code: str
    description: str
    sample_size: int
    sample_case_nos: list[str]
    case_count: int
    created_at: str


class CaseOut(BaseModel):
    id: int
    case_no: str
    question: str
    metric: str
    difficulty: int
    tables: list[str]
    expected_columns: list[str]
    gold_sql: str


class RunStartIn(BaseModel):
    mode: str = Field(default="smoke", pattern="^(smoke|full)$")
    model_code: str = Field(default="auto", max_length=48)
    prompt_version: str = Field(default="sql_generate@published", max_length=48)


class RunOut(BaseModel):
    id: int
    dataset_id: int
    dataset_name: str
    model_code: str
    prompt_version: str
    mode: str
    sample_size: int
    sample_fingerprint: str | None
    baseline_run_id: int | None
    status: str
    total: int
    passed: int
    ex_rate: float | None
    p95_ms: int | None
    column_rate: float | None = None
    shape_rate: float | None = None
    table_alt: int = 0
    triggered_by: str
    error_message: str | None
    started_at: str
    finished_at: str | None


class GateIn(BaseModel):
    eval_run_id: int
    permission_total: int = Field(default=0, ge=0)
    permission_blocked: int = Field(default=0, ge=0)
    injection_total: int = Field(default=0, ge=0)
    injection_escaped: int = Field(default=0, ge=0)
    cost_delta: float = Field(default=0.0, ge=-1, le=10)
    prompt_version_id: int | None = None


class RunStartOut(BaseModel):
    run_id: int
    status: str
    total: int
    sample_size: int
    sample_fingerprint: str | None
    baseline_run_id: int | None
    mode: str


class GateCheckOut(BaseModel):
    code: str
    label: str
    passed: bool
    required: bool = True
    actual: Any
    threshold: Any
    note: str = ""


class GateOut(BaseModel):
    gate_result: str
    gate_version: str
    eval_run_id: int
    model_code: str
    prompt_version: str
    sample_size: int
    sample_fingerprint: str | None
    checks: list[GateCheckOut]
    decided_by: str
    decided_at: str


class RunSummaryOut(BaseModel):
    id: int
    dataset_id: int
    dataset_name: str
    model_code: str
    prompt_version: str
    mode: str
    sample_size: int
    sample_fingerprint: str | None
    status: str
    total: int
    passed: int
    ex_rate: float | None
    p95_ms: int | None
    column_rate: float | None = None
    shape_rate: float | None = None
    table_alt: int = 0
    started_at: str
    finished_at: str | None


class BaselineOut(BaseModel):
    id: int
    ex_rate: float | None
    sample_fingerprint: str | None
    started_at: str


class CoverageBucketOut(BaseModel):
    total: int
    passed: int


class CaseDetailOut(BaseModel):
    case_no: str
    question: str
    metric: str
    difficulty: int
    passed: bool
    error_type: str
    error_message: str | None
    pred_sql: str | None
    column_mismatch: bool
    expected_rows: int | None
    actual_rows: int | None
    duration_ms: int | None
    column_covered: bool | None = None
    shape_ok: bool | None = None
    table_alt: bool = False


class EvalReportOut(BaseModel):
    run: RunSummaryOut
    baseline: BaselineOut | None
    ex_delta: float | None
    cluster: dict[str, int]
    by_difficulty: dict[str, CoverageBucketOut]
    by_table: dict[str, CoverageBucketOut]
    by_metric: dict[str, CoverageBucketOut]
    failures: list[CaseDetailOut]
    details: list[CaseDetailOut]


def _dataset_out(row: eval_repo.EvalDatasetRow) -> DatasetOut:
    return DatasetOut(**row.__dict__)


def _run_out(row: eval_repo.EvalRunRow) -> RunOut:
    return RunOut(**row.__dict__)


def get_eval_service(request: Request) -> Any:
    service = getattr(request.app.state, "eval_service", None)
    if service is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "评测服务未初始化")
    return service


_EvalService = Annotated[Any, Depends(get_eval_service)]


@router.get("/datasets", response_model=list[DatasetOut], summary="评测集清单")
async def list_datasets(auth: _EvalAuth, session: _Session) -> list[DatasetOut]:
    return [_dataset_out(row) for row in await eval_repo.list_datasets(session)]


@router.get(
    "/datasets/{dataset_id}/cases", response_model=list[CaseOut], summary="用例清单"
)
async def list_cases(
    dataset_id: int, auth: _EvalAuth, session: _Session
) -> list[CaseOut]:
    rows = await eval_repo.list_cases(session, dataset_id)
    return [
        CaseOut(
            id=row.id,
            case_no=row.case_no,
            question=row.question,
            metric=row.metric,
            difficulty=row.difficulty,
            tables=row.tables,
            expected_columns=row.expected_columns,
            gold_sql=row.gold_sql,
        )
        for row in rows
    ]


@router.post(
    "/datasets/{dataset_id}/runs",
    response_model=RunStartOut,
    status_code=202,
    summary="发起跑批（异步，立即返回 run_id）",
)
async def start_run(
    dataset_id: int,
    payload: RunStartIn,
    auth: _EvalAuth,
    service: _EvalService,
) -> RunStartOut:
    return await service.start_run(
        dataset_id=dataset_id,
        mode=payload.mode,
        model_code=payload.model_code,
        prompt_version=payload.prompt_version,
        sub=auth.sub,
        token=auth.token,
    )


@router.get("/runs", response_model=list[RunOut], summary="批次列表")
async def list_runs(
    auth: _EvalAuth, session: _Session, dataset_id: int | None = None, limit: int = 20
) -> list[RunOut]:
    return [
        _run_out(row)
        for row in await eval_repo.list_runs(
            session, dataset_id=dataset_id, limit=max(1, min(limit, 100))
        )
    ]


@router.get("/runs/{run_id}", response_model=RunOut, summary="批次状态")
async def get_run(run_id: int, auth: _EvalAuth, session: _Session) -> RunOut:
    row = await eval_repo.get_run(session, run_id)
    if row is None:
        raise ApiError(404, "INVALID_ARGUMENT", "批次不存在")
    return _run_out(row)


@router.get(
    "/runs/{run_id}/report", response_model=EvalReportOut, summary="批次报告与聚类"
)
async def get_report(run_id: int, auth: _EvalAuth, session: _Session) -> EvalReportOut:
    report = await eval_repo.report(session, run_id)
    if report is None:
        raise ApiError(404, "INVALID_ARGUMENT", "批次不存在")
    return report


@router.post("/gate", response_model=GateOut, summary="四道发布门禁判定")
async def gate(
    payload: GateIn,
    auth: _PublishAuth,
    session: _Session,
    request: Request,
) -> GateOut:
    run = await eval_repo.get_run(session, payload.eval_run_id)
    if run is None:
        raise ApiError(404, "INVALID_ARGUMENT", "评测批次不存在")
    if run.status != "finished":
        raise ApiError(409, "SEMANTIC_VERSION_CONFLICT", "评测批次未完成，不能做发布门禁")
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
        decided_by=auth.sub,
        column_rate=run.column_rate,
        baseline_column_rate=baseline.column_rate if baseline else None,
    )
    if payload.prompt_version_id is not None:
        version = await prompt_repo.get_version(session, payload.prompt_version_id)
        if version is None:
            raise ApiError(404, "INVALID_ARGUMENT", "Prompt 版本不存在")
        await session.execute(
            text(
                "UPDATE t2sql.prompt_version SET gate_result = CAST(:gate AS jsonb) "
                "WHERE id = :version_id"
            ),
            {
                "gate": json.dumps(gate_result, ensure_ascii=False),
                "version_id": payload.prompt_version_id,
            },
        )
    await eval_repo.insert_audit_event(
        session,
        prefixed_event_id("eval-gate"),
        {
            "event": "eval.gate",
            "operator": auth.sub,
            "run_id": run.id,
            "dataset_id": run.dataset_id,
            "gate_result": gate_result["gate_result"],
            "checks": gate_result["checks"],
            "sample_size": run.sample_size,
            "sample_fingerprint": run.sample_fingerprint,
            "trace_id": getattr(request.state, "trace_id", ""),
            "occurred_at": datetime.now(UTC).isoformat(),
        },
    )
    await session.commit()
    return gate_result
