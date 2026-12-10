"""看板与订阅接口模型（P2-12 / P2-13）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ChartType = Literal["table", "line", "bar", "pie", "number", "funnel"]
Visibility = Literal["private", "org", "public"]
Channel = Literal["feishu", "wecom", "email", "miniapp"]


class DashboardCreateFromQuery(BaseModel):
    """只能从历史查询固化：不接受前端回传 SQL，避免绕过生成与守卫审计。"""

    # 问数页手里只有 SSE 下发的 `query_id`（uuid hex），历史列表给的是数字主键；
    # 两种都收，否则前端只能把 uuid 硬转成数字（NaN）再发过来，必然 422。
    query_id: int | str = Field(
        description="查询主键（数字）或 SSE 下发的 query_id（32 位 hex / 带连字符 uuid）"
    )
    name: str = Field(min_length=1, max_length=80)
    visibility: Visibility = "private"
    chart_type: ChartType = "table"
    chart_config: dict[str, Any] = Field(default_factory=dict)


class DashboardUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    visibility: Visibility | None = None
    chart_type: ChartType | None = None
    chart_config: dict[str, Any] | None = None


class DashboardOut(BaseModel):
    id: int
    name: str
    question: str | None = None
    sql_text: str
    chart_type: str
    chart_config: dict[str, Any]
    owner_id: str
    visibility: str
    datasource_id: int
    created_at: datetime
    updated_at: datetime


class DashboardRunOut(BaseModel):
    dashboard_id: int
    name: str
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    duration_ms: int
    policy_hash: str
    sql_text: str
    executed_at: datetime


class SubscriptionCreate(BaseModel):
    channel: Channel
    target: str = Field(min_length=1, max_length=255)
    cron: str = Field(min_length=9, max_length=64)
    enabled: bool = True


class SubscriptionUpdate(BaseModel):
    target: str | None = Field(default=None, min_length=1, max_length=255)
    cron: str | None = Field(default=None, min_length=9, max_length=64)
    enabled: bool | None = None


class SubscriptionOut(BaseModel):
    id: int
    dashboard_id: int
    channel: str
    target: str
    cron: str
    enabled: bool
    last_run_at: datetime | None = None
    next_run_at: datetime | None = None
    created_by: str
    fail_count: int
    last_status: str | None = None
    last_error: str | None = None


class SubscriptionDispatchOut(BaseModel):
    subscription_id: int
    channel: str
    ok: bool
    dry_run: bool | None = None
    detail: str | None = None
    row_count: int | None = None
    policy_hash: str | None = None


class ExportCreate(BaseModel):
    """导出必须指定来源查询：行级口径与当时提问人一致，不能拿别人的结果导出。"""

    query_id: int = Field(gt=0)
    format: Literal["csv", "xlsx"] = "csv"
    row_limit: int = Field(default=10_000, ge=1, le=100_000)


class ExportOut(BaseModel):
    id: int
    query_id: int
    format: str
    status: str
    row_limit: int
    rows_exported: int
    download_url: str | None = None
    masked_columns: list[str] = Field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    expires_at: datetime | None = None
    created_at: datetime
    finished_at: datetime | None = None
