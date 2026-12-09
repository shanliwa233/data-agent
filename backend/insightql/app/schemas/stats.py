"""工作台与权限自助接口的响应模型。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class PermissionItem(BaseModel):
    """单个权限点的校验结果；`allowed=false` 用于前端展示「申请权限」。"""

    code: str
    allowed: bool


class MyPermissionsOut(BaseModel):
    """BFF 代取的权限点快照：前端只消费结果，不自己算角色。"""

    sub: str
    permissions: list[PermissionItem]
    allowed: list[str] = Field(default_factory=list)
    policy_hash: str
    ttl: int


class FailedQueryOut(BaseModel):
    """最近失败：只给归因必需字段，不回显 SQL 与结果集（红线 11）。"""

    id: int
    question: str
    status: str
    error_code: str | None
    duration_ms: int | None
    created_at: datetime


class DatasourceHealthOut(BaseModel):
    code: str
    name: str
    status: int
    table_count: int
    column_count: int
    last_sync_at: datetime | None


class StatsOverviewOut(BaseModel):
    """工作台真实计数：全部按「当前登录人」统计，避免跨用户泄露提问内容。"""

    window: str
    total_queries: int
    succeeded: int
    failed: int
    denied: int
    success_rate: float
    avg_duration_ms: int | None
    p95_duration_ms: int | None
    datasource_count: int
    table_count: int
    recent_failures: list[FailedQueryOut] = Field(default_factory=list)
    datasources: list[DatasourceHealthOut] = Field(default_factory=list)
