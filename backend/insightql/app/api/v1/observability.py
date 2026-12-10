"""观测配置接口（P2-25）：页面嵌入地址与指标口径说明。

前端不写死端口：观测栈是独立 compose（Grafana 3010 / Langfuse 3011），而业务是
5173/8080；地址只能由后端下发，否则改端口就要重新构建前端。

同时把「口径」放在后端：指标名、含义、告警阈值与副作用都以这里为准，
页面只负责展示，避免看板上出现第二套定义。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session, require_permission
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.middleware import AuthContext
from app.core.permissions import PERMISSION_AUDIT_READ
from app.repositories.queries import find_trace_by_query_ref, looks_like_trace_id, list_recent_traces

router = APIRouter(prefix="/api/v1/observability", tags=["observability"])

_Auth = Annotated[AuthContext, Depends(require_permission(PERMISSION_AUDIT_READ))]
_Session = Annotated[AsyncSession, Depends(get_session)]


class MetricDoc(BaseModel):
    name: str
    type: str
    labels: str
    meaning: str


class ObservabilityConfigOut(BaseModel):
    grafana_url: str
    langfuse_url: str
    loki_url: str
    tempo_url: str
    dashboards: dict[str, str]
    audit_note: str
    metrics: list[MetricDoc]


_METRICS: tuple[MetricDoc, ...] = (
    MetricDoc(name="t2sql_ask_total", type="counter", labels="status, datasource", meaning="请求量与成功率"),
    MetricDoc(name="t2sql_ask_seconds", type="histogram", labels="status", meaning="端到端耗时，P95 SLO ≤ 4s 的唯一依据"),
    MetricDoc(name="t2sql_pipeline_step_seconds", type="histogram", labels="step", meaning="七步各自耗时，定位慢在哪一步"),
    MetricDoc(name="t2sql_sql_exec_seconds", type="histogram", labels="datasource", meaning="只读执行耗时，区分模型慢还是库慢"),
    MetricDoc(name="t2sql_llm_tokens_total", type="counter", labels="model, direction", meaning="token 用量，算成本用"),
    MetricDoc(name="t2sql_authz_deny_total", type="counter", labels="reason, app", meaning="越权拒绝次数，安全大盘核心"),
    MetricDoc(name="t2sql_eval_ex_ratio", type="gauge", labels="dataset", meaning="评测 EX，批次结束后回写"),
    MetricDoc(name="t2sql_audit_outbox_pending", type="gauge", labels="—", meaning="审计积压条数，最重要的健康指标"),
    MetricDoc(name="t2sql_audit_relay_lag_seconds", type="gauge", labels="—", meaning="最老待投递审计事件的等待秒数"),
    MetricDoc(name="t2sql_audit_reconcile_diff", type="gauge", labels="—", meaning="每日对账差异条数，非 0 即 P1"),
)

_AUDIT_NOTE = (
    "审计日志不在此列：审计写入 PostgreSQL（append-only + 哈希链 + 180 天 + WORM），"
    "观测栈只展示审计链路的健康度（积压、延迟、对账差异）。要查「谁看了什么」请走审计库与 /api/v1/audit/reconcile。"
)


@router.get("/config", response_model=ObservabilityConfigOut, summary="观测页配置与指标口径")
async def observability_config(request: Request, auth: _Auth) -> ObservabilityConfigOut:
    settings: Settings = request.app.state.settings
    base = settings.grafana_url.rstrip("/")
    return ObservabilityConfigOut(
        grafana_url=base,
        langfuse_url=settings.langfuse_url.rstrip("/"),
        loki_url=settings.loki_url.rstrip("/"),
        tempo_url=settings.tempo_url.rstrip("/"),
        dashboards={
            "business": f"{base}/d/t2sql-business?kiosk",
            "pipeline": f"{base}/d/t2sql-pipeline?kiosk",
            "security": f"{base}/d/t2sql-security?kiosk",
        },
        audit_note=_AUDIT_NOTE,
        metrics=list(_METRICS),
    )


class SpanOut(BaseModel):
    span_id: str
    parent_span_id: str | None
    name: str
    start_ms: float
    duration_ms: float
    status: str
    attributes: dict[str, Any]


class TraceOut(BaseModel):
    trace_id: str
    root_service: str
    span_count: int
    total_ms: float
    spans: list[SpanOut]


class TraceQueryOut(BaseModel):
    """链路页下拉项：一次问数 + 它对应的那条 trace，用户不用记任何 id。"""

    query_id: str
    trace_id: str
    subject_id: str
    question: str
    status: str
    duration_ms: int | None
    created_at: datetime


class RecentTraceOut(BaseModel):
    items: list[TraceQueryOut]


@router.get(
    "/queries",
    response_model=RecentTraceOut,
    summary="最近问数对应的链路（链路页默认列表）",
)
async def recent_trace_queries(
    auth: _Auth,
    session: _Session,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> RecentTraceOut:
    rows = await list_recent_traces(session, limit=limit)
    return RecentTraceOut(
        items=[
            TraceQueryOut(
                # 与 /ask 下发同形：uuid 去连字符，前端拿它当 query_id 用
                query_id=str(row["public_id"]).replace("-", ""),
                trace_id=row["trace_id"],
                subject_id=row["subject_id"],
                question=row["question"],
                status=row["status"],
                duration_ms=row["duration_ms"],
                created_at=row["created_at"],
            )
            for row in rows
        ]
    )


async def _fetch_tempo_trace(settings: Settings, trace_id: str) -> dict[str, Any]:
    """代理 Tempo；404 表示链路不存在或已过期，其它非 200 一律当上游不可用。"""
    url = f"{settings.tempo_url.rstrip('/')}/api/traces/{trace_id}"
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(url)
    if resp.status_code == 404:
        raise ApiError(404, "INVALID_ARGUMENT", "链路不存在或已过期（TTL 30 天）")
    if resp.status_code != 200:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "链路存储暂不可用")
    return resp.json()


def _attr_map(raw: list[dict[str, Any]]) -> dict[str, Any]:
    """OTLP 属性是 `[{key, value:{stringValue|intValue|boolValue}}]`，摊平成普通字典。"""
    flat: dict[str, Any] = {}
    for item in raw or []:
        key = item.get("key")
        value = item.get("value") or {}
        for token in ("stringValue", "intValue", "boolValue", "doubleValue"):
            if token in value:
                flat[key] = value[token]
                break
    return flat


@router.get(
    "/trace/{ref}",
    response_model=TraceOut,
    summary="按 trace_id 或 query_id 取链路（代理 Tempo，避免前端跨域）",
)
async def observability_trace(
    ref: str, request: Request, auth: _Auth, session: _Session
) -> TraceOut:
    """`ref` 三种形态都收：trace_id（32 hex）、query_id（uuid.hex）、query 主键（数字）。

    用户是从「查询历史」点进来的，手里只有 query_id；逼他去 Tempo 抄 trace_id
    就是把观测能力锁在工程师手里。数字与 uuid 形态都经 query_log 换成 trace_id，
    32 hex 先当 trace_id 直查，404 再当 query_id 兜一次。
    """
    settings: Settings = request.app.state.settings
    raw = ref.strip()
    if raw.isdigit():
        row = await find_trace_by_query_ref(session, raw)
        if row is None:
            raise ApiError(404, "INVALID_ARGUMENT", "找不到这条 query_id 对应的链路")
        trace_id = row["trace_id"]
        body = await _fetch_tempo_trace(settings, trace_id)
    elif looks_like_trace_id(raw):
        trace_id = raw.replace("-", "").lower()
        try:
            body = await _fetch_tempo_trace(settings, trace_id)
        except ApiError as exc:
            if exc.status_code != 404:
                raise
            row = await find_trace_by_query_ref(session, trace_id)
            if row is None or not row["trace_id"]:
                raise ApiError(404, "INVALID_ARGUMENT", "链路不存在或已过期（TTL 30 天）") from exc
            trace_id = row["trace_id"]
            body = await _fetch_tempo_trace(settings, trace_id)
    else:
        raise ApiError(
            422,
            "INVALID_ARGUMENT",
            "trace_id 是 32 位十六进制；query_id 是数字主键或 32 位十六进制",
        )

    raw_spans: list[dict[str, Any]] = []
    for batch in body.get("batches") or []:
        for scope in batch.get("scopeSpans") or []:
            raw_spans.extend(scope.get("spans") or [])
    if not raw_spans:
        raise ApiError(404, "INVALID_ARGUMENT", "链路不存在或已过期（TTL 30 天）")

    base_ns = min(int(span.get("startTimeUnixNano") or 0) for span in raw_spans)
    spans: list[SpanOut] = []
    for span in raw_spans:
        start_ns = int(span.get("startTimeUnixNano") or 0)
        end_ns = int(span.get("endTimeUnixNano") or start_ns)
        spans.append(
            SpanOut(
                span_id=span.get("spanId") or "",
                parent_span_id=span.get("parentSpanId") or None,
                name=span.get("name") or "",
                start_ms=round((start_ns - base_ns) / 1e6, 1),
                duration_ms=round((end_ns - start_ns) / 1e6, 1),
                status="error" if (span.get("status") or {}).get("code") == "STATUS_CODE_ERROR" else "ok",
                attributes=_attr_map(span.get("attributes") or []),
            )
        )
    spans.sort(key=lambda item: (item.start_ms, item.duration_ms))
    total_ms = round(
        (max(int(span.get("endTimeUnixNano") or 0) for span in raw_spans) - base_ns) / 1e6, 1
    )
    return TraceOut(
        trace_id=trace_id,
        root_service=(body.get("batches") or [{}])[0].get("resource", {}).get("attributes", [{}])[0].get("value", {}).get("stringValue", "insightql"),
        span_count=len(spans),
        total_ms=total_ms,
        spans=spans,
    )