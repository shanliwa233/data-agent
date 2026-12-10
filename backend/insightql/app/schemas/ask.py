"""问数接口的请求/响应模型（docs/02 §2.2、OpenAPI `AskRequest` / `AskAccepted`）。

对外只暴露契约字段；内部 DTO（召回上下文、执行结果）放在 pipeline / services 层。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class AskRequest(BaseModel):
    """发起一次问数。`datasource_id` 可空：P0 默认取当前用户唯一只读数据源。"""

    question: str = Field(min_length=1, max_length=2000, description="用户原始问题")
    conversation_id: str | None = Field(default=None, description="P1 多轮上下文，P0 可空")
    datasource_id: str | None = Field(default=None, description="数据源编码，可空")


class AskAccepted(BaseModel):
    """已受理：只返回 `query_id` 与流式地址，结果走 SSE 推送。"""

    query_id: str
    stream_url: str


class ClarifyAnswer(BaseModel):
    """澄清答案续跑同一轮：自由文本 `answer` 或点选 `option_id`。"""

    answer: str = Field(default="", max_length=2000)
    option_id: str | None = Field(default=None, max_length=64)


class QueryResultOut(BaseModel):
    """`GET /queries/{id}` 的只读视图；单元格只在 done 后返回。"""

    query_id: str
    status: str
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    elapsed_ms: int = 0
    sql_text: str | None = None
    error: dict[str, Any] | None = None
    #: 结果来自 5 分钟缓存：前端必须显示「缓存结果」标记，不能当实时数据
    cache_hit: bool = False
    #: 0 行结果的可读解释；非 0 行为 None
    empty_hint: str | None = None


class QueryLogItem(BaseModel):
    """历史列表项：指纹、策略指纹、耗时、行数用于复盘，不回显单元格值。

    `public_id` 是对外的 query_id（uuid），小程序历史与分享都用它换结果卡；
    `query_id` 保留为内部自增 ID，兼容既有控制台。
    """

    query_id: int
    public_id: str | None = None
    question: str
    status: str
    error_code: str | None = None
    row_count: int | None = None
    elapsed_ms: int | None = None
    sql_fingerprint: str | None = None
    policy_hash: str | None = None
    model_code: str | None = None
    created_at: datetime


class QueryLogListOut(BaseModel):
    items: list[QueryLogItem]


class QueryCardOut(BaseModel):
    """历史结果卡：与刚执行完的结果卡同形，但只含裁剪后的快照。

    全量结果集从不落库（红线 11、docs/02 §12.2.12），所以只有前 20 行；
    `truncated` 与 `total_rows` 让前端明确提示「还有 N 行，重跑才能看全量」。
    """

    query_id: str
    question: str
    headline: list[str] = Field(default_factory=list)
    columns: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    chart: dict[str, Any] | None = None
    total_rows: int = 0
    truncated: bool = False
    created_at: str


class QueryLogDetailOut(QueryResultOut):
    """历史详情回放：在只读视图上补齐指纹、成本与阶段耗时。"""

    public_id: str | None = None
    question: str = ""
    sql_fingerprint: str | None = None
    policy_hash: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost: float | None = None
    model_code: str | None = None
    step_ms: dict[str, int] = Field(default_factory=dict)
