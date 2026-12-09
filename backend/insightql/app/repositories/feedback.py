"""反馈仓储：只在本层写 SQL；反馈是人工信号，不参与权限与审计表约束。"""

from __future__ import annotations

from typing import Any, cast

from sqlalchemy import CursorResult, text
from sqlalchemy.ext.asyncio import AsyncSession

_COLUMNS = """
    id, query_id, type, reason_code, comment, attributed_to,
    attribution_rule, created_at
"""


async def upsert_feedback(
    session: AsyncSession,
    *,
    query_id: int,
    type_: str,
    reason_code: str | None,
    comment: str | None,
    attributed_to: str | None,
    attribution_rule: str,
    created_by: str,
) -> dict[str, Any]:
    """同一提问同一人只保留一条：改判覆盖原记录，`created_at` 随之更新。"""
    row = (
        await session.execute(
            text(
                f"""
                INSERT INTO t2sql.feedback (
                    query_id, type, reason_code, comment,
                    attributed_to, attribution_rule, created_by
                ) VALUES (
                    :query_id, :type, :reason_code, :comment,
                    :attributed_to, :attribution_rule, :created_by
                )
                ON CONFLICT (query_id, created_by) DO UPDATE SET
                    type = EXCLUDED.type,
                    reason_code = EXCLUDED.reason_code,
                    comment = EXCLUDED.comment,
                    attributed_to = EXCLUDED.attributed_to,
                    attribution_rule = EXCLUDED.attribution_rule,
                    created_at = now()
                RETURNING {_COLUMNS}
                """
            ),
            {
                "query_id": query_id,
                "type": type_,
                "reason_code": reason_code,
                "comment": comment,
                "attributed_to": attributed_to,
                "attribution_rule": attribution_rule,
                "created_by": created_by,
            },
        )
    ).mappings().one()
    return dict(row)


async def list_by_query(
    session: AsyncSession, *, query_id: int, subject_id: str
) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                f"""
                SELECT {_COLUMNS}
                FROM t2sql.feedback
                WHERE query_id = :query_id AND created_by = :subject_id
                ORDER BY created_at DESC
                """
            ),
            {"query_id": query_id, "subject_id": subject_id},
        )
    ).mappings().all()
    return [dict(row) for row in rows]


async def delete_feedback(
    session: AsyncSession, *, feedback_id: int, subject_id: str
) -> bool:
    """只允许撤销自己的反馈；别人的记录返回 False，与不存在同语义。"""
    result = await session.execute(
        text(
            """
            DELETE FROM t2sql.feedback
            WHERE id = :feedback_id AND created_by = :subject_id
            """
        ),
        {"feedback_id": feedback_id, "subject_id": subject_id},
    )
    return bool(cast(CursorResult[Any], result).rowcount)


def to_out(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "query_id": int(row["query_id"]),
        "type": row["type"],
        "reason_code": row["reason_code"],
        "comment": row["comment"],
        "attributed_to": row["attributed_to"],
        "attribution_rule": row["attribution_rule"] or "",
        "created_at": row["created_at"],
    }