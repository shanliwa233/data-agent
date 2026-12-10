"""小程序端响应模型：只描述小程序真正会用到的字段。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class MpLoginOut(BaseModel):
    """登录结果。`refresh_token` 只在小程序侧存储（无 HttpOnly Cookie 可用）。"""

    channel: str
    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
    expires_in: int
    sub: str
    name: str
    org_path: str
    scope: str


class MpCardOut(BaseModel):
    """结果卡：结论 + 一张图 + 折叠表格；表格最多 20 行。"""

    query_id: str
    question: str
    headline: list[str]
    columns: list[str]
    rows: list[list[str]]
    chart: dict[str, Any] | None
    total_rows: int
    truncated: bool
    created_at: str