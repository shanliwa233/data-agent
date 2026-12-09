"""反馈接口模型：点赞、点踩、纠错与归因结果（docs/02 §8.1）。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

FeedbackType = Literal["useful", "useless", "wrong"]
ReasonCode = Literal["WRONG_METRIC", "WRONG_TABLE", "EMPTY", "NO_PERM"]
Attribution = Literal["semantic", "prompt", "model", "knowledge"]


class FeedbackCreate(BaseModel):
    """一次反馈；`reason_code` 只在点踩/纠错时必填（前端四选一）。"""

    query_id: int = Field(gt=0)
    type: FeedbackType
    reason_code: ReasonCode | None = None
    comment: str | None = Field(default=None, max_length=500)


class FeedbackOut(BaseModel):
    """反馈落库结果；`attributed_to` 由规则版归因给出，可能为空（如权限类）。"""

    id: int
    query_id: int
    type: FeedbackType
    reason_code: str | None = None
    comment: str | None = None
    attributed_to: Attribution | None = None
    attribution_rule: str = ""
    created_at: datetime


class FeedbackListOut(BaseModel):
    items: list[FeedbackOut]