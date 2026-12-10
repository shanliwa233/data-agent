"""导出任务仓储（P2-13）。"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_COLUMNS = """
    id, query_id, subject_id, format, status, row_limit, rows_exported,
    object_key, masked_columns, error_code, error_message, expires_at,
    created_at, finished_at
"""


async def create(
    session: AsyncSession,
    *,
    query_id: int,
    subject_id: str,
    fmt: str,
    row_limit: int,
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                f"""
                INSERT INTO t2sql.export_job (
                    query_id, subject_id, format, status, row_limit, masked_columns
                ) VALUES (
                    :query_id, :subject_id, :format, 'queued', :row_limit, '[]'::jsonb
                )
                RETURNING {_COLUMNS}
                """
            ),
            {
                "query_id": query_id,
                "subject_id": subject_id,
                "format": fmt,
                "row_limit": row_limit,
            },
        )
    ).mappings().one()
    return dict(row)


async def get(session: AsyncSession, job_id: int) -> dict[str, Any] | None:
    row = (
        await session.execute(
            text(f"SELECT {_COLUMNS} FROM t2sql.export_job WHERE id = :id"),
            {"id": job_id},
        )
    ).mappings().one_or_none()
    return dict(row) if row else None


async def list_for(
    session: AsyncSession, subject_id: str, *, limit: int = 20
) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                f"""
                SELECT {_COLUMNS} FROM t2sql.export_job
                WHERE subject_id = :subject_id
                ORDER BY id DESC LIMIT :limit
                """
            ),
            {"subject_id": subject_id, "limit": limit},
        )
    ).mappings().all()
    return [dict(row) for row in rows]


async def mark_running(session: AsyncSession, job_id: int) -> None:
    await session.execute(
        text(
            "UPDATE t2sql.export_job SET status = 'running' WHERE id = :id AND status = 'queued'"
        ),
        {"id": job_id},
    )


async def mark_succeeded(
    session: AsyncSession,
    job_id: int,
    *,
    object_key: str,
    rows_exported: int,
    masked_columns: list[str],
    expires_at: datetime,
) -> None:
    await session.execute(
        text(
            """
            UPDATE t2sql.export_job SET
                status = 'succeeded', object_key = :object_key,
                rows_exported = :rows_exported,
                masked_columns = CAST(:masked AS jsonb),
                expires_at = :expires_at, finished_at = now(),
                error_code = NULL, error_message = NULL
            WHERE id = :id
            """
        ),
        {
            "id": job_id,
            "object_key": object_key,
            "rows_exported": rows_exported,
            "masked": json.dumps(masked_columns, ensure_ascii=False),
            "expires_at": expires_at,
        },
    )


async def mark_failed(
    session: AsyncSession, job_id: int, *, code: str, message: str
) -> None:
    await session.execute(
        text(
            """
            UPDATE t2sql.export_job SET
                status = 'failed', finished_at = now(),
                error_code = :code, error_message = :message
            WHERE id = :id
            """
        ),
        {"id": job_id, "code": code, "message": message[:255]},
    )


async def expire_sweep(session: AsyncSession, job_id: int) -> None:
    await session.execute(
        text(
            """
            UPDATE t2sql.export_job SET status = 'expired'
            WHERE id = :id AND status = 'succeeded'
            """
        ),
        {"id": job_id},
    )


def to_out(row: dict[str, Any], download_url: str | None = None) -> dict[str, Any]:
    masked = row.get("masked_columns") or []
    if isinstance(masked, str):
        masked = json.loads(masked)
    return {
        "id": int(row["id"]),
        "query_id": int(row["query_id"]),
        "format": row["format"],
        "status": row["status"],
        "row_limit": int(row["row_limit"]),
        "rows_exported": int(row.get("rows_exported") or 0),
        "download_url": download_url,
        "masked_columns": list(masked),
        "error_code": row.get("error_code"),
        "error_message": row.get("error_message"),
        "expires_at": row.get("expires_at"),
        "created_at": row["created_at"],
        "finished_at": row.get("finished_at"),
    }
