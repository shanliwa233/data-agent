"""工作台用例：把 `query_log` 聚合与数据源快照合成一个只读视图。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories import stats as repo
from app.schemas.stats import DatasourceHealthOut, FailedQueryOut, StatsOverviewOut


def _int_or_none(value: Any) -> int | None:
    if value is None:
        return None
    return round(float(value))


class StatsService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def overview(self, subject_id: str) -> StatsOverviewOut:
        async with self._session_factory() as session:
            summary = await repo.query_today_summary(session, subject_id)
            failures = await repo.recent_failures(session, subject_id)
            health = await repo.datasource_health(session)

        total = int(summary["total"] or 0)
        succeeded = int(summary["succeeded"] or 0)
        failed = int(summary["failed"] or 0)
        denied = int(summary["denied"] or 0)
        # 成功率的分子只算 success，分母算全部提问：拒绝与超时也算「没给到答案」。
        success_rate = round(succeeded / total, 4) if total else 0.0

        datasources = [
            DatasourceHealthOut(
                code=str(row["code"]),
                name=str(row["name"]),
                status=int(row["status"]),
                table_count=int(row["table_count"] or 0),
                column_count=int(row["column_count"] or 0),
                last_sync_at=row["last_sync_at"],
            )
            for row in health
        ]

        return StatsOverviewOut(
            window="today",
            total_queries=total,
            succeeded=succeeded,
            failed=failed,
            denied=denied,
            success_rate=success_rate,
            avg_duration_ms=_int_or_none(summary["avg_ms"]),
            p95_duration_ms=_int_or_none(summary["p95_ms"]),
            datasource_count=len(datasources),
            table_count=sum(item.table_count for item in datasources),
            recent_failures=[
                FailedQueryOut(
                    id=int(row["id"]),
                    question=str(row["question"]),
                    status=str(row["status"]),
                    error_code=row["error_code"],
                    duration_ms=row["duration_ms"],
                    created_at=row["created_at"],
                )
                for row in failures
            ],
            datasources=datasources,
        )
