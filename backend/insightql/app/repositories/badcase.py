"""Badcase 待办池仓储：状态轨迹只追加，唯一键 `query_id` 保证一题一单。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_BASE_COLUMNS = """
    b.id, b.query_id, b.feedback_id, b.source, b.subject_id, b.question,
    b.sql_fingerprint, b.error_code, b.attributed_to, b.attribution_rule,
    b.owner_sub, b.status, b.note, b.history, b.due_at, b.closed_at,
    b.created_at, b.updated_at
"""

DEFAULT_DUE_SQL = "now() + interval '3 days'"


async def insert_from_feedback(
    session: AsyncSession,
    *,
    query_id: int,
    feedback_id: int,
    subject_id: str,
    question: str,
    sql_fingerprint: str | None,
    error_code: str | None,
    attributed_to: str | None,
    attribution_rule: str,
) -> None:
    """点踩/纠错自动入池；同题已开单则只刷新归因，不重置已有进度。"""
    await session.execute(
        text(
            """
            INSERT INTO t2sql.badcase (
                query_id, feedback_id, source, subject_id, question,
                sql_fingerprint, error_code, attributed_to, attribution_rule,
                status, due_at, history
            ) VALUES (
                :query_id, :feedback_id, 'feedback', CAST(:subject_id AS text), :question,
                :sql_fingerprint, :error_code, :attributed_to, :attribution_rule,
                'd0', now() + interval '3 days',
                jsonb_build_array(jsonb_build_object(
                    'at', now(), 'by', CAST(:subject_id AS text), 'action', 'create',
                    'from_status', NULL, 'to_status', 'd0', 'note', '用户反馈自动入池'
                ))
            )
            ON CONFLICT (query_id) DO UPDATE SET
                feedback_id = EXCLUDED.feedback_id,
                attributed_to = EXCLUDED.attributed_to,
                attribution_rule = EXCLUDED.attribution_rule,
                updated_at = now()
            """
        ),
        {
            "query_id": query_id,
            "feedback_id": feedback_id,
            "subject_id": subject_id,
            "question": question,
            "sql_fingerprint": sql_fingerprint,
            "error_code": error_code,
            "attributed_to": attributed_to,
            "attribution_rule": attribution_rule,
        },
    )


async def detach_feedback(
    session: AsyncSession, *, feedback_id: int, actor: str
) -> int:
    """撤销反馈前断开待办引用：未接手的自动结单，已进 SOP 的只留痕不断案。

    `badcase.feedback_id` 是外键，不先处理就删反馈会 503；而待办里可能已有运营进度，
    所以不能跟着删。
    """
    rows = (
        await session.execute(
            text(
                """
                UPDATE t2sql.badcase b SET
                    status = CASE
                        WHEN b.status = 'd0' AND b.owner_sub IS NULL THEN 'closed'
                        ELSE b.status
                    END,
                    closed_at = CASE
                        WHEN b.status = 'd0' AND b.owner_sub IS NULL THEN now()
                        ELSE b.closed_at
                    END,
                    history = b.history || jsonb_build_array(jsonb_build_object(
                        'at', now(), 'by', CAST(:actor AS text), 'action', 'withdraw',
                        'from_status', b.status,
                        'to_status', CASE
                            WHEN b.status = 'd0' AND b.owner_sub IS NULL THEN 'closed'
                            ELSE b.status
                        END,
                        'note', '用户撤销反馈，待办随之断开引用'
                    )),
                    feedback_id = NULL,
                    updated_at = now()
                WHERE b.feedback_id = :feedback_id
                RETURNING b.id
                """
            ),
            {"feedback_id": feedback_id, "actor": actor},
        )
    ).all()
    return len(rows)


async def create_manual(
    session: AsyncSession,
    *,
    query_id: int,
    subject_id: str,
    question: str,
    sql_fingerprint: str | None,
    error_code: str | None,
    owner_sub: str | None,
    note: str | None,
    actor: str,
) -> dict[str, Any]:
    """人工补录：同题已存在时原样返回，避免重复开单。"""
    row = (
        await session.execute(
            text(
                f"""
                INSERT INTO t2sql.badcase (
                    query_id, source, subject_id, question, sql_fingerprint,
                    error_code, owner_sub, status, note, due_at, history
                ) VALUES (
                    :query_id, 'manual', :subject_id, :question, :sql_fingerprint,
                    :error_code, CAST(:owner_sub AS text), 'd0', CAST(:note AS text), {DEFAULT_DUE_SQL},
                    jsonb_build_array(jsonb_build_object(
                        'at', now(), 'by', CAST(:actor AS text), 'action', 'create',
                        'from_status', NULL, 'to_status', 'd0', 'note', CAST(:note AS text)
                    ))
                )
                ON CONFLICT (query_id) DO UPDATE SET
                    updated_at = badcase.updated_at
                RETURNING {_BASE_COLUMNS.replace("b.", "")}
                """
            ),
            {
                "query_id": query_id,
                "subject_id": subject_id,
                "question": question,
                "sql_fingerprint": sql_fingerprint,
                "error_code": error_code,
                "owner_sub": owner_sub,
                "note": note,
                "actor": actor,
            },
        )
    ).mappings().one()
    return dict(row)


async def fetch_query(session: AsyncSession, query_id: int) -> dict[str, Any] | None:
    """待办池是运营视角，按 query_id 跨人取提问快照；不返回结果集。"""
    row = (
        await session.execute(
            text(
                """
                SELECT id, trace_id, subject_id, question, sql_text, sql_fingerprint,
                       status, error_code, duration_ms, created_at
                FROM t2sql.query_log
                WHERE id = :query_id
                """
            ),
            {"query_id": query_id},
        )
    ).mappings().one_or_none()
    return dict(row) if row else None


async def get(session: AsyncSession, badcase_id: int) -> dict[str, Any] | None:
    row = (
        await session.execute(
            text(
                f"""
                SELECT {_BASE_COLUMNS},
                       q.sql_text, q.trace_id, q.status AS query_status, q.duration_ms
                FROM t2sql.badcase b
                JOIN t2sql.query_log q ON q.id = b.query_id
                WHERE b.id = :badcase_id
                """
            ),
            {"badcase_id": badcase_id},
        )
    ).mappings().one_or_none()
    return dict(row) if row else None


async def list_cases(
    session: AsyncSession,
    *,
    status: str | None,
    owner: str | None,
    overdue_only: bool,
    keyword: str | None,
    limit: int,
    offset: int,
) -> tuple[list[dict[str, Any]], int]:
    where = ["TRUE"]
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    if status:
        where.append("b.status = :status")
        params["status"] = status
    if owner:
        where.append("b.owner_sub = :owner")
        params["owner"] = owner
    if overdue_only:
        where.append("b.status <> 'closed' AND b.due_at < now()")
    if keyword:
        where.append("b.question ILIKE :keyword")
        params["keyword"] = f"%{keyword}%"
    clause = " AND ".join(where)

    rows = (
        await session.execute(
            text(
                f"""
                SELECT {_BASE_COLUMNS}
                FROM t2sql.badcase b
                WHERE {clause}
                ORDER BY (b.status <> 'closed') DESC, b.due_at ASC, b.id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            params,
        )
    ).mappings().all()
    total = (
        await session.execute(
            text(f"SELECT count(*) FROM t2sql.badcase b WHERE {clause}"),
            {k: v for k, v in params.items() if k not in {"limit", "offset"}},
        )
    ).scalar_one()
    return [dict(row) for row in rows], int(total)


async def assign(
    session: AsyncSession, *, badcase_id: int, owner_sub: str, actor: str, note: str | None
) -> dict[str, Any] | None:
    row = (
        await session.execute(
            text(
                f"""
                UPDATE t2sql.badcase b SET
                    owner_sub = CAST(:owner_sub AS text),
                    history = b.history || jsonb_build_array(jsonb_build_object(
                        'at', now(), 'by', CAST(:actor AS text), 'action', 'assign',
                        'from_owner', b.owner_sub, 'to_owner', CAST(:owner_sub AS text), 'note', CAST(:note AS text)
                    )),
                    updated_at = now()
                WHERE b.id = :badcase_id
                RETURNING {_BASE_COLUMNS.replace("b.", "")}
                """
            ),
            {
                "badcase_id": badcase_id,
                "owner_sub": owner_sub,
                "actor": actor,
                "note": note,
            },
        )
    ).mappings().one_or_none()
    return dict(row) if row else None


async def transition(
    session: AsyncSession,
    *,
    badcase_id: int,
    from_status: str,
    to_status: str,
    actor: str,
    note: str | None,
) -> dict[str, Any] | None:
    """带 `from_status` 条件更新：并发下只有一个请求能推进状态。"""
    row = (
        await session.execute(
            text(
                f"""
                UPDATE t2sql.badcase b SET
                    status = CAST(:to_status AS text),
                    note = COALESCE(:note, b.note),
                    closed_at = CASE WHEN :to_status = 'closed' THEN now() ELSE b.closed_at END,
                    history = b.history || jsonb_build_array(jsonb_build_object(
                        'at', now(), 'by', CAST(:actor AS text), 'action', 'transition',
                        'from_status', b.status, 'to_status', CAST(:to_status AS text), 'note', CAST(:note AS text)
                    )),
                    updated_at = now()
                WHERE b.id = :badcase_id AND b.status = :from_status
                RETURNING {_BASE_COLUMNS.replace("b.", "")}
                """
            ),
            {
                "badcase_id": badcase_id,
                "from_status": from_status,
                "to_status": to_status,
                "actor": actor,
                "note": note,
            },
        )
    ).mappings().one_or_none()
    return dict(row) if row else None


async def stats(session: AsyncSession) -> dict[str, Any]:
    by_status = (
        await session.execute(
            text("SELECT status, count(*) AS n FROM t2sql.badcase GROUP BY status")
        )
    ).mappings().all()
    overdue = (
        await session.execute(
            text(
                "SELECT count(*) FROM t2sql.badcase "
                "WHERE status <> 'closed' AND due_at < now()"
            )
        )
    ).scalar_one()
    unassigned = (
        await session.execute(
            text(
                "SELECT count(*) FROM t2sql.badcase "
                "WHERE status <> 'closed' AND owner_sub IS NULL"
            )
        )
    ).scalar_one()
    avg_days = (
        await session.execute(
            text(
                "SELECT avg(extract(epoch FROM (closed_at - created_at)) / 86400.0) "
                "FROM t2sql.badcase "
                "WHERE closed_at IS NOT NULL AND closed_at > now() - interval '30 days'"
            )
        )
    ).scalar_one()
    return {
        "by_status": {str(row["status"]): int(row["n"]) for row in by_status},
        "overdue": int(overdue),
        "unassigned": int(unassigned),
        "avg_close_days": round(float(avg_days), 2) if avg_days is not None else None,
    }


def history_of(row: dict[str, Any]) -> list[dict[str, Any]]:
    raw = row.get("history")
    if isinstance(raw, str):
        raw = json.loads(raw)
    return list(raw or [])


def to_out(row: dict[str, Any], *, now_overdue: bool | None = None) -> dict[str, Any]:
    due_at = row["due_at"]
    overdue = (
        now_overdue
        if now_overdue is not None
        else (row["status"] != "closed" and due_at < datetime.now(UTC))
    )
    return {
        "id": int(row["id"]),
        "query_id": int(row["query_id"]),
        "feedback_id": int(row["feedback_id"]) if row["feedback_id"] else None,
        "source": row["source"],
        "subject_id": row["subject_id"],
        "question": row["question"],
        "sql_fingerprint": row["sql_fingerprint"],
        "error_code": row["error_code"],
        "attributed_to": row["attributed_to"],
        "attribution_rule": row["attribution_rule"],
        "owner_sub": row["owner_sub"],
        "status": row["status"],
        "note": row["note"],
        "due_at": due_at,
        "overdue": overdue,
        "closed_at": row["closed_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "history": history_of(row),
    }
