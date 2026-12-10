"""看板与订阅仓储（P2-12）。

`dashboard` 存固化 SQL 与图表配置；`dashboard_subscription` 存推送计划。
订阅执行按 `created_by` 取数据范围，所以这里只负责存取，不做权限判断。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_DASH_COLUMNS = """
    id, name, question, sql_text, chart_type, chart_config, owner_id,
    visibility, datasource_id, created_at, updated_at
"""


async def list_visible(
    session: AsyncSession, *, subject_id: str
) -> list[dict[str, Any]]:
    """私有看板只给本人；org / public 对所有登录人可见（部门过滤待认证中心下发 org_path）。"""
    rows = (
        await session.execute(
            text(
                f"""
                SELECT {_DASH_COLUMNS}
                FROM t2sql.dashboard
                WHERE owner_id = :subject_id OR visibility IN ('org', 'public')
                ORDER BY updated_at DESC, id DESC
                """
            ),
            {"subject_id": subject_id},
        )
    ).mappings().all()
    return [dict(row) for row in rows]


async def get(session: AsyncSession, dashboard_id: int) -> dict[str, Any] | None:
    row = (
        await session.execute(
            text(f"SELECT {_DASH_COLUMNS} FROM t2sql.dashboard WHERE id = :id"),
            {"id": dashboard_id},
        )
    ).mappings().one_or_none()
    return dict(row) if row else None


async def create(
    session: AsyncSession,
    *,
    name: str,
    question: str | None,
    sql_text: str,
    chart_type: str,
    chart_config: dict[str, Any] | None,
    owner_id: str,
    visibility: str,
    datasource_id: int,
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                f"""
                INSERT INTO t2sql.dashboard (
                    name, question, sql_text, chart_type, chart_config,
                    owner_id, visibility, datasource_id
                ) VALUES (
                    :name, :question, :sql_text, :chart_type, CAST(:chart_config AS jsonb),
                    :owner_id, :visibility, :datasource_id
                )
                RETURNING {_DASH_COLUMNS}
                """
            ),
            {
                "name": name,
                "question": question,
                "sql_text": sql_text,
                "chart_type": chart_type,
                "chart_config": json.dumps(chart_config or {}, ensure_ascii=False),
                "owner_id": owner_id,
                "visibility": visibility,
                "datasource_id": datasource_id,
            },
        )
    ).mappings().one()
    return dict(row)


async def update(
    session: AsyncSession,
    *,
    dashboard_id: int,
    name: str | None,
    chart_type: str | None,
    chart_config: dict[str, Any] | None,
    visibility: str | None,
) -> dict[str, Any] | None:
    row = (
        await session.execute(
            text(
                f"""
                UPDATE t2sql.dashboard SET
                    name = COALESCE(:name, name),
                    chart_type = COALESCE(:chart_type, chart_type),
                    chart_config = COALESCE(CAST(:chart_config AS jsonb), chart_config),
                    visibility = COALESCE(:visibility, visibility),
                    updated_at = now()
                WHERE id = :id
                RETURNING {_DASH_COLUMNS}
                """
            ),
            {
                "id": dashboard_id,
                "name": name,
                "chart_type": chart_type,
                "chart_config": json.dumps(chart_config, ensure_ascii=False)
                if chart_config is not None
                else None,
                "visibility": visibility,
            },
        )
    ).mappings().one_or_none()
    return dict(row) if row else None


async def delete(session: AsyncSession, dashboard_id: int) -> bool:
    """先清订阅再删看板：订阅外键没有级联，删父表会直接违反约束。"""
    await session.execute(
        text("DELETE FROM t2sql.dashboard_subscription WHERE dashboard_id = :id"),
        {"id": dashboard_id},
    )
    result = await session.execute(
        text("DELETE FROM t2sql.dashboard WHERE id = :id"), {"id": dashboard_id}
    )
    return bool(result.rowcount)


_SUB_COLUMNS = """
    s.id, s.dashboard_id, s.channel, s.target, s.cron, s.enabled,
    s.last_run_at, s.next_run_at, s.created_by, s.fail_count,
    s.last_status, s.last_error
"""


async def list_subscriptions(
    session: AsyncSession, dashboard_id: int
) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                f"""
                SELECT {_SUB_COLUMNS} FROM t2sql.dashboard_subscription s
                WHERE s.dashboard_id = :dashboard_id
                ORDER BY s.id
                """
            ),
            {"dashboard_id": dashboard_id},
        )
    ).mappings().all()
    return [dict(row) for row in rows]


async def get_subscription(
    session: AsyncSession, subscription_id: int
) -> dict[str, Any] | None:
    row = (
        await session.execute(
            text(
                f"""
                SELECT {_SUB_COLUMNS}, d.name AS dashboard_name, d.sql_text,
                       d.datasource_id, d.owner_id
                FROM t2sql.dashboard_subscription s
                JOIN t2sql.dashboard d ON d.id = s.dashboard_id
                WHERE s.id = :id
                """
            ),
            {"id": subscription_id},
        )
    ).mappings().one_or_none()
    return dict(row) if row else None


async def create_subscription(
    session: AsyncSession,
    *,
    dashboard_id: int,
    channel: str,
    target: str,
    cron: str,
    enabled: bool,
    next_run_at: datetime,
    created_by: str,
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                f"""
                INSERT INTO t2sql.dashboard_subscription (
                    dashboard_id, channel, target, cron, enabled, next_run_at, created_by
                ) VALUES (
                    :dashboard_id, :channel, :target, :cron, :enabled, :next_run_at, :created_by
                )
                RETURNING {_SUB_COLUMNS.replace("s.", "")}
                """
            ),
            {
                "dashboard_id": dashboard_id,
                "channel": channel,
                "target": target,
                "cron": cron,
                "enabled": enabled,
                "next_run_at": next_run_at,
                "created_by": created_by,
            },
        )
    ).mappings().one()
    return dict(row)


async def update_subscription(
    session: AsyncSession,
    *,
    subscription_id: int,
    target: str | None,
    cron: str | None,
    enabled: bool | None,
    next_run_at: datetime | None,
) -> dict[str, Any] | None:
    row = (
        await session.execute(
            text(
                f"""
                UPDATE t2sql.dashboard_subscription s SET
                    target = COALESCE(:target, s.target),
                    cron = COALESCE(:cron, s.cron),
                    enabled = COALESCE(:enabled, s.enabled),
                    next_run_at = COALESCE(:next_run_at, s.next_run_at)
                WHERE s.id = :id
                RETURNING {_SUB_COLUMNS.replace("s.", "")}
                """
            ),
            {
                "id": subscription_id,
                "target": target,
                "cron": cron,
                "enabled": enabled,
                "next_run_at": next_run_at,
            },
        )
    ).mappings().one_or_none()
    return dict(row) if row else None


async def delete_subscription(session: AsyncSession, subscription_id: int) -> bool:
    result = await session.execute(
        text("DELETE FROM t2sql.dashboard_subscription WHERE id = :id"),
        {"id": subscription_id},
    )
    return bool(result.rowcount)


async def due_subscriptions(
    session: AsyncSession, *, limit: int = 20
) -> list[dict[str, Any]]:
    """调度扫描：只取启用且到点的；`SKIP LOCKED` 让多实例不会同时发同一张卡片。"""
    rows = (
        await session.execute(
            text(
                f"""
                SELECT {_SUB_COLUMNS}, d.name AS dashboard_name, d.sql_text,
                       d.datasource_id
                FROM t2sql.dashboard_subscription s
                JOIN t2sql.dashboard d ON d.id = s.dashboard_id
                WHERE s.enabled AND s.next_run_at IS NOT NULL AND s.next_run_at <= now()
                ORDER BY s.next_run_at
                LIMIT :limit
                FOR UPDATE OF s SKIP LOCKED
                """
            ),
            {"limit": limit},
        )
    ).mappings().all()
    return [dict(row) for row in rows]


async def claim_subscription(
    session: AsyncSession, *, subscription_id: int, next_run_at: datetime
) -> None:
    """只推进下次时间，不动状态：先占位，避免同分钟被另一实例重复抓取。"""
    await session.execute(
        text(
            """
            UPDATE t2sql.dashboard_subscription SET next_run_at = :next_run_at
            WHERE id = :id
            """
        ),
        {"id": subscription_id, "next_run_at": next_run_at},
    )


async def finish_subscription(
    session: AsyncSession,
    *,
    subscription_id: int,
    success: bool,
    next_run_at: datetime | None,
    error: str | None = None,
) -> None:
    """成功清零失败计数并推进下次时间；连续 3 次失败自动停用（dead）。"""
    await session.execute(
        text(
            """
            UPDATE t2sql.dashboard_subscription SET
                last_run_at = now(),
                next_run_at = :next_run_at,
                last_status = CASE
                    WHEN :success THEN 'success'
                    WHEN fail_count + 1 >= 3 THEN 'dead'
                    ELSE 'failed'
                END,
                fail_count = CASE WHEN :success THEN 0 ELSE fail_count + 1 END,
                enabled = CASE
                    WHEN :success THEN enabled
                    WHEN fail_count + 1 >= 3 THEN false
                    ELSE enabled
                END,
                last_error = :error
            WHERE id = :id
            """
        ),
        {
            "id": subscription_id,
            "success": success,
            "next_run_at": next_run_at,
            "error": error,
        },
    )


def to_dashboard_out(row: dict[str, Any]) -> dict[str, Any]:
    config = row.get("chart_config")
    if isinstance(config, str):
        config = json.loads(config)
    return {
        "id": int(row["id"]),
        "name": row["name"],
        "question": row.get("question"),
        "sql_text": row["sql_text"],
        "chart_type": row["chart_type"],
        "chart_config": config or {},
        "owner_id": row["owner_id"],
        "visibility": row["visibility"],
        "datasource_id": int(row["datasource_id"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def to_subscription_out(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "dashboard_id": int(row["dashboard_id"]),
        "channel": row["channel"],
        "target": row["target"],
        "cron": row["cron"],
        "enabled": bool(row["enabled"]),
        "last_run_at": row.get("last_run_at"),
        "next_run_at": row.get("next_run_at"),
        "created_by": row["created_by"],
        "fail_count": int(row.get("fail_count") or 0),
        "last_status": row.get("last_status"),
        "last_error": row.get("last_error"),
    }
