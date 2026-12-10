"""小程序仓储：微信绑定关系与结果卡快照。

两张表都不参与授权判定——`mp_binding.subject_id` 只是认证中心 `sub` 的引用，
真正的权限仍由 `authz.check` 与 `data-scope` 决定（红线 3、4）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

WECHAT = "wechat"


def normalize_query_id(value: str) -> str:
    """统一成 SSE 下发的 32 位小写 hex。

    SSE 用 `uuid.hex`，而 `query_log.public_id` 是 uuid 列（带连字符），
    历史列表与分享链接拿到的是带连字符的形式。两种写法都接受，落库与查询都收敛成 hex。
    """
    return value.replace("-", "").strip().lower()


@dataclass(frozen=True)
class SnapshotRow:
    query_id: str
    question: str
    headline: list[str]
    columns: list[str]
    rows: list[list[str]]
    chart: dict[str, Any] | None
    total_rows: int
    created_at: str


def _loads(value: object) -> Any:
    if isinstance(value, str):
        return json.loads(value)
    return value


async def find_subject_by_openid(
    session: AsyncSession, openid: str, provider: str = WECHAT
) -> str | None:
    """按 openid 查绑定；命中时顺手记一次登录时间（失败不影响登录）。"""
    result = await session.execute(
        text(
            """
            UPDATE t2sql.mp_binding
            SET last_login_at = now()
            WHERE provider = :provider AND openid = :openid
            RETURNING subject_id
            """
        ),
        {"provider": provider, "openid": openid},
    )
    row = result.first()
    return str(row.subject_id) if row else None


async def save_snapshot(
    session: AsyncSession,
    *,
    query_id: str,
    query_log_id: int | None,
    subject_id: str,
    question: str,
    headline: list[str],
    columns: list[str],
    rows: list[list[str]],
    chart: dict[str, Any] | None,
    total_rows: int,
) -> None:
    """写结果卡快照；同一 query 重复写按覆盖处理（澄清续跑会二次进终态）。"""
    await session.execute(
        text(
            """
            INSERT INTO t2sql.query_snapshot (
                query_id, query_log_id, subject_id, question, headline, columns, rows,
                chart, total_rows
            ) VALUES (
                :query_id, :query_log_id, :subject_id, :question, CAST(:headline AS jsonb),
                CAST(:columns AS jsonb), CAST(:rows AS jsonb), CAST(:chart AS jsonb), :total_rows
            )
            ON CONFLICT (query_id) DO UPDATE
            SET query_log_id = EXCLUDED.query_log_id,
                headline = EXCLUDED.headline,
                columns = EXCLUDED.columns,
                rows = EXCLUDED.rows,
                chart = EXCLUDED.chart,
                total_rows = EXCLUDED.total_rows,
                created_at = now()
            """
        ),
        {
            "query_id": normalize_query_id(query_id),
            "query_log_id": query_log_id,
            "subject_id": subject_id,
            "question": question,
            "headline": json.dumps(headline, ensure_ascii=False),
            "columns": json.dumps(columns, ensure_ascii=False),
            "rows": json.dumps(rows, ensure_ascii=False),
            "chart": json.dumps(chart, ensure_ascii=False) if chart else None,
            "total_rows": total_rows,
        },
    )


async def load_snapshot(
    session: AsyncSession, *, query_id: str, subject_id: str, ttl_days: int
) -> SnapshotRow | None:
    """按 query_id 回看；只能看自己的，且超过 TTL 视为不存在（不返回别人的快照）。"""
    result = await session.execute(
        text(
            """
            SELECT query_id, question, headline, columns, rows, chart, total_rows,
                   to_char(created_at AT TIME ZONE 'Asia/Shanghai',
                           'YYYY-MM-DD HH24:MI') AS created_at
            FROM t2sql.query_snapshot
            WHERE query_id = :query_id
              AND subject_id = :subject_id
              AND created_at >= now() - make_interval(days => :ttl_days)
            """
        ),
        {"query_id": normalize_query_id(query_id), "subject_id": subject_id, "ttl_days": ttl_days},
    )
    row = result.first()
    if row is None:
        return None
    chart = _loads(row.chart)
    return SnapshotRow(
        query_id=str(row.query_id),
        question=str(row.question),
        headline=[str(item) for item in cast(list[Any], _loads(row.headline) or [])],
        columns=[str(item) for item in cast(list[Any], _loads(row.columns) or [])],
        rows=[
            [str(cell) for cell in cast(list[Any], line)]
            for line in cast(list[Any], _loads(row.rows) or [])
        ],
        chart=cast(dict[str, Any] | None, chart),
        total_rows=int(row.total_rows),
        created_at=str(row.created_at),
    )