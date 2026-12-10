"""Badcase 待办池接口模型（P2-11）。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

BadcaseStatus = Literal["d0", "d1", "d2", "d3", "closed"]
BadcaseSource = Literal["feedback", "manual", "guard"]


class BadcaseCreate(BaseModel):
    """人工补录：Guard 重试超限、巡检发现的问题走这里。"""

    query_id: int = Field(gt=0)
    owner_sub: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=500)


class BadcaseAssign(BaseModel):
    owner_sub: str = Field(min_length=1, max_length=64)
    note: str | None = Field(default=None, max_length=500)


class BadcaseTransition(BaseModel):
    to_status: BadcaseStatus
    note: str | None = Field(default=None, max_length=500)


class BadcaseHistoryEntry(BaseModel):
    at: datetime
    by: str
    action: str
    from_status: str | None = None
    to_status: str | None = None
    from_owner: str | None = None
    to_owner: str | None = None
    note: str | None = None


class BadcaseOut(BaseModel):
    id: int
    query_id: int
    feedback_id: int | None = None
    source: BadcaseSource
    subject_id: str
    question: str
    sql_fingerprint: str | None = None
    error_code: str | None = None
    attributed_to: str | None = None
    attribution_rule: str | None = None
    owner_sub: str | None = None
    status: BadcaseStatus
    note: str | None = None
    due_at: datetime
    overdue: bool
    closed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    history: list[BadcaseHistoryEntry] = Field(default_factory=list)


class BadcaseDetailOut(BadcaseOut):
    """详情多带 SQL 与链路：D1 补语义时必须看到模型当时写了什么。"""

    sql_text: str | None = None
    trace_id: str | None = None
    query_status: str | None = None
    duration_ms: int | None = None


class BadcaseListOut(BaseModel):
    items: list[BadcaseOut]
    total: int
    limit: int
    offset: int


class BadcaseStatsOut(BaseModel):
    by_status: dict[str, int]
    total: int
    overdue: int
    unassigned: int
    avg_close_days: float | None = None
