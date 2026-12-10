"""Badcase 待办池服务（P2-11）：D0→D3→closed 单向推进，超期按 3 天 SLA 判定。

状态机是硬约束，写在服务层而不是前端：列表可以按阶段筛，但没有任何路径能跳步或回退，
这样「D2 进回归、D3 才能关单」在并发与脚本调用下都成立。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ApiError
from app.repositories import badcase as repo
from app.schemas.badcase import (
    BadcaseAssign,
    BadcaseCreate,
    BadcaseDetailOut,
    BadcaseListOut,
    BadcaseOut,
    BadcaseStatsOut,
    BadcaseTransition,
)

STATUS_FLOW: tuple[str, ...] = ("d0", "d1", "d2", "d3", "closed")
SLA_DAYS = 3


def next_status(current: str) -> str | None:
    """返回唯一的下一阶段；已关闭没有下一步。"""
    index = STATUS_FLOW.index(current)
    return STATUS_FLOW[index + 1] if index + 1 < len(STATUS_FLOW) else None


def validate_transition(current: str, target: str) -> None:
    """只允许前进一格；跳步与回退都返回 422，并告诉调用方唯一合法目标。"""
    allowed = next_status(current)
    if target == allowed:
        return
    raise ApiError(
        422,
        "INVALID_ARGUMENT",
        "Badcase 只能按 D0→D1→D2→D3→已关闭 逐阶段推进",
        details={
            "from": current,
            "to": target,
            "allowed": allowed,
            "field": "to_status",
        },
    )


def is_overdue(status: str, due_at: datetime, now: datetime | None = None) -> bool:
    return status != "closed" and due_at < (now or datetime.now(UTC))


class BadcaseService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def create_manual(self, actor: str, payload: BadcaseCreate) -> BadcaseOut:
        async with self._session_factory() as session:
            query = await repo.fetch_query(session, payload.query_id)
            if query is None:
                raise ApiError(404, "QUERY_NOT_FOUND", "提问不存在")
            row = await repo.create_manual(
                session,
                query_id=payload.query_id,
                subject_id=str(query["subject_id"]),
                question=str(query["question"]),
                sql_fingerprint=query["sql_fingerprint"],
                error_code=query["error_code"],
                owner_sub=payload.owner_sub,
                note=payload.note,
                actor=actor,
            )
            await session.commit()
        return BadcaseOut(**repo.to_out(row))

    async def list_cases(
        self,
        *,
        status: str | None,
        owner: str | None,
        overdue_only: bool,
        keyword: str | None,
        limit: int,
        offset: int,
    ) -> BadcaseListOut:
        if status is not None and status not in STATUS_FLOW:
            raise ApiError(
                422,
                "INVALID_ARGUMENT",
                "未知的 Badcase 状态",
                details={"field": "status", "allowed": list(STATUS_FLOW)},
            )
        async with self._session_factory() as session:
            rows, total = await repo.list_cases(
                session,
                status=status,
                owner=owner,
                overdue_only=overdue_only,
                keyword=keyword,
                limit=limit,
                offset=offset,
            )
        return BadcaseListOut(
            items=[BadcaseOut(**repo.to_out(row)) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def detail(self, badcase_id: int) -> BadcaseDetailOut:
        async with self._session_factory() as session:
            row = await repo.get(session, badcase_id)
        if row is None:
            raise ApiError(404, "QUERY_NOT_FOUND", "Badcase 不存在")
        payload = repo.to_out(row)
        payload.update(
            {
                "sql_text": row.get("sql_text"),
                "trace_id": row.get("trace_id"),
                "query_status": row.get("query_status"),
                "duration_ms": row.get("duration_ms"),
            }
        )
        return BadcaseDetailOut(**payload)

    async def assign(
        self, actor: str, badcase_id: int, payload: BadcaseAssign
    ) -> BadcaseOut:
        async with self._session_factory() as session:
            row = await repo.assign(
                session,
                badcase_id=badcase_id,
                owner_sub=payload.owner_sub,
                actor=actor,
                note=payload.note,
            )
            await session.commit()
        if row is None:
            raise ApiError(404, "QUERY_NOT_FOUND", "Badcase 不存在")
        return BadcaseOut(**repo.to_out(row))

    async def transition(
        self, actor: str, badcase_id: int, payload: BadcaseTransition
    ) -> BadcaseOut:
        async with self._session_factory() as session:
            current = await repo.get(session, badcase_id)
            if current is None:
                raise ApiError(404, "QUERY_NOT_FOUND", "Badcase 不存在")
            validate_transition(str(current["status"]), payload.to_status)
            row = await repo.transition(
                session,
                badcase_id=badcase_id,
                from_status=str(current["status"]),
                to_status=payload.to_status,
                actor=actor,
                note=payload.note,
            )
            await session.commit()
        if row is None:
            # 读到旧状态后被其他请求推进：按当前状态重新给唯一合法目标。
            raise ApiError(
                409,
                "BADCASE_STATE_CONFLICT",
                "该 Badcase 已被他人推进，请刷新后再操作",
                details={"badcase_id": badcase_id},
            )
        return BadcaseOut(**repo.to_out(row))

    async def stats(self) -> BadcaseStatsOut:
        async with self._session_factory() as session:
            data = await repo.stats(session)
        by_status: dict[str, int] = {status: 0 for status in STATUS_FLOW}
        by_status.update(data["by_status"])
        return BadcaseStatsOut(
            by_status=by_status,
            total=sum(by_status.values()),
            overdue=data["overdue"],
            unassigned=data["unassigned"],
            avg_close_days=data["avg_close_days"],
        )


def to_payload(row: dict[str, Any]) -> dict[str, Any]:
    """脚本与测试复用：把仓储行转成接口模型字段。"""
    return repo.to_out(row)
