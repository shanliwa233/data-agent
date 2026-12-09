"""问数接口的请求/响应模型（docs/02 §2.2、OpenAPI `AskRequest` / `AskAccepted`）。

对外只暴露契约字段；内部 DTO（召回上下文、执行结果）放在 pipeline / services 层。
"""

from __future__ import annotations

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
