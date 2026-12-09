"""工作台统计：只读聚合 `query_log` 与数据源快照，不写任何表。

口径固定为 Asia/Shanghai 的「今天」，且只统计当前登录人（`subject_id`），
避免工作台把别人的提问与失败原因暴露出来。
"""

from __future__ import annotations

from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# 「今天」按 Asia/Shanghai 切日：库里存 UTC，比较前先换算，避免跨零点算错。
_TODAY = """(
    (created_at AT TIME ZONE 'Asia/Shanghai')::date
    = (now() AT TIME ZONE 'Asia/Shanghai')::date
)"""


async def query_today_summary(session: AsyncSession, subject_id: str) -> dict[str, Any]:
    """今日提问数、成功/失败/拒绝数、平均与 P95 耗时。"""
    result = await session.execute(
        text(
            f"""
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE status = 'success') AS succeeded,
                COUNT(*) FILTER (WHERE status IN ('failed', 'timeout')) AS failed,
                COUNT(*) FILTER (WHERE status = 'denied') AS denied,
                AVG(duration_ms) FILTER (
                    WHERE status = 'success' AND duration_ms IS NOT NULL
                ) AS avg_ms,
                percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) FILTER (
                    WHERE status = 'success' AND duration_ms IS NOT NULL
                ) AS p95_ms
            FROM t2sql.query_log
            WHERE subject_id = :subject_id AND {_TODAY}
            """
        ),
        {"subject_id": subject_id},
    )
    row = cast(dict[str, Any], dict(result.one()._mapping))
    return row


async def recent_failures(
    session: AsyncSession, subject_id: str, limit: int = 5
) -> list[dict[str, Any]]:
    """最近失败：题目按 60 字截断，SQL 与结果集一律不出库。"""
    result = await session.execute(
        text(
            """
            SELECT id, left(question, 60) AS question, status, error_code, duration_ms, created_at
            FROM t2sql.query_log
            WHERE subject_id = :subject_id AND status IN ('failed', 'timeout', 'denied')
            ORDER BY created_at DESC
            LIMIT :limit
            """
        ),
        {"subject_id": subject_id, "limit": limit},
    )
    return [cast(dict[str, Any], dict(row._mapping)) for row in result.fetchall()]


async def datasource_health(session: AsyncSession) -> list[dict[str, Any]]:
    """数据源健康：同步时间与快照规模，用于工作台的「数据资产」区。"""
    result = await session.execute(
        text(
            """
            SELECT d.code, d.name, d.status, d.last_sync_at,
                   COUNT(DISTINCT t.id) AS table_count,
                   COUNT(c.id) AS column_count
            FROM t2sql.datasource d
            LEFT JOIN t2sql.ds_table t ON t.datasource_id = d.id
            LEFT JOIN t2sql.ds_column c ON c.table_id = t.id
            GROUP BY d.id, d.code, d.name, d.status, d.last_sync_at
            ORDER BY d.id
            """
        )
    )
    return [cast(dict[str, Any], dict(row._mapping)) for row in result.fetchall()]
