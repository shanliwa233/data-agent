"""召回索引运维接口（P1-10 / P1-11）：查看状态与全量重建。

建库是管理动作，要求 `text2sql:knowledge:manage`；重建只写向量库与缓存，
不动关系库，也不写单元格值。索引信息只回统计量，不回向量与文档正文。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import get_recall_engine, require_permission
from app.core.middleware import AuthContext
from app.core.permissions import PERMISSION_KNOWLEDGE_MANAGE
from app.retrieval.service import IndexStats, RecallEngine

router = APIRouter(prefix="/api/v1/recall", tags=["recall"])

_ManageAuth = Annotated[AuthContext, Depends(require_permission(PERMISSION_KNOWLEDGE_MANAGE))]
_Engine = Annotated[RecallEngine, Depends(get_recall_engine)]


class RecallIndexOut(BaseModel):
    datasource_code: str
    datasource_id: int
    tables: int
    columns: int
    examples: int
    values: int
    embedder: str
    vector_store: str
    mdl_version: int | None
    built_at: str
    duration_ms: int

    @classmethod
    def from_stats(cls, stats: IndexStats) -> RecallIndexOut:
        return cls(**stats.__dict__)


class RecallRebuildIn(BaseModel):
    datasource: str = Field(default="live_dw", min_length=1, max_length=64)


@router.get("/status", response_model=RecallIndexOut | None, summary="召回索引状态")
async def recall_status(
    auth: _ManageAuth,
    engine: _Engine,
    datasource: str = Query(default="live_dw", max_length=64),
) -> RecallIndexOut | None:
    stats = await engine.status(datasource)
    return RecallIndexOut.from_stats(stats) if stats else None


@router.post("/rebuild", response_model=RecallIndexOut, summary="全量重建召回索引")
async def recall_rebuild(
    payload: RecallRebuildIn, auth: _ManageAuth, engine: _Engine
) -> RecallIndexOut:
    stats = await engine.rebuild(payload.datasource)
    return RecallIndexOut.from_stats(stats)