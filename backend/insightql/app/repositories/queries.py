"""问数记录与审计 outbox 仓储：只在本层写 SQL（AGENTS §2 依赖方向）。

`query_log` 与 `audit_outbox` 必须在**同一事务**写入（红线 8 / C-06）；
outbox 只允许 INSERT 与 relay 的状态推进，禁止 UPDATE/DELETE 审计原始事件。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApiError

#: SSE 下发的 `query_id` 是 `uuid.hex`，`query_log.public_id` 是 uuid 列，两种写法都认
_PUBLIC_ID_RE = re.compile(r"[0-9a-f]{32}")

_QUERY_DETAIL_COLUMNS = """
                SELECT id, public_id, trace_id, question, status, error_code, sql_text,
                       sql_fingerprint, rows_returned, duration_ms, step_ms, policy_hash,
                       prompt_version, mdl_version, model_code, tokens_in, tokens_out, cost,
                       created_at
"""


def resolve_query_ref(value: str) -> tuple[str, str]:
    """把路径上的 `query_id` 收敛成可查的主键：`("id", 数字)` 或 `("public_id", 32 位 hex)`。

    `/ask` 与 SSE 下发的是 `uuid.hex`（32 位无连字符），历史列表给的是数字主键。
    只认数字时，前端拿 SSE 的 id 回查详情必然 404 —— SQL 面板就是因为这个静默消失的。
    """
    raw = value.strip()
    if raw.isdigit():
        return ("id", raw)
    hex_id = raw.replace("-", "").lower()
    if _PUBLIC_ID_RE.fullmatch(hex_id):
        return ("public_id", hex_id)
    raise ApiError(404, "QUERY_NOT_FOUND", "记录不存在")


#: 链路页下拉用的列：只要「谁问的、问了什么、对应哪条 trace」，不取 SQL 与结果
_TRACE_SUMMARY_COLUMNS = """
                SELECT id, public_id, trace_id, subject_id, question, status, duration_ms,
                       created_at
"""


def looks_like_trace_id(value: str) -> bool:
    """32 位十六进制可能是 trace_id，也可能是 `uuid.hex` 形态的 query_id，两者要先都试。"""
    return bool(_PUBLIC_ID_RE.fullmatch(value.strip().replace("-", "").lower()))


async def list_recent_traces(
    session: AsyncSession, *, limit: int = 20
) -> list[dict[str, Any]]:
    """最近一次问数对应的链路：只取有 trace_id 的行，按主键倒序。

    链路页要「点一条就有数据」，所以这里绝不返回 trace_id 为空的历史行。
    """
    rows = (
        await session.execute(
            text(
                f"""
                {_TRACE_SUMMARY_COLUMNS}
                FROM t2sql.query_log
                WHERE trace_id IS NOT NULL AND trace_id <> ''
                ORDER BY id DESC
                LIMIT :limit
                """
            ),
            {"limit": max(1, min(limit, 100))},
        )
    ).mappings().all()
    return [dict(row) for row in rows]


async def find_trace_by_query_ref(
    session: AsyncSession, ref: str
) -> dict[str, Any] | None:
    """按 query_id（数字主键或 `uuid.hex`）找链路摘要；找不到返回 None。"""
    try:
        kind, value = resolve_query_ref(ref)
    except ApiError:
        return None
    column = "id = CAST(:value AS bigint)" if kind == "id" else "public_id = CAST(:value AS uuid)"
    # 数字主键要按 int 绑定：asyncpg 不接受把 str 塞进 bigint，即使外面套了 CAST
    value_param: Any = int(value) if kind == "id" else value
    row = (
        await session.execute(
            text(
                f"""
                {_TRACE_SUMMARY_COLUMNS}
                FROM t2sql.query_log
                WHERE {column}
                """
            ),
            {"value": value_param},
        )
    ).mappings().one_or_none()
    return dict(row) if row else None


@dataclass(frozen=True)
class OutboxRow:
    id: int
    event_id: str
    payload: dict[str, Any]
    retry: int
    created_at: datetime


async def insert_query_log(
    session: AsyncSession,
    *,
    trace_id: str,
    subject_id: str,
    datasource_id: int,
    question: str,
    status: str,
    policy_hash: str | None,
    public_id: str | None = None,
) -> int:
    """受理即落一行 `received`；终态再回填 SQL、耗时、行数与成本。

    `public_id` 是 SSE 下发的 `query_id`（uuid），历史与结果卡回看都靠它；
    自增 `id` 只在内部用，不对外暴露。
    """
    result = await session.execute(
        text(
            """
            INSERT INTO t2sql.query_log (
                trace_id, subject_id, datasource_id, question, status, policy_hash, public_id
            ) VALUES (
                :trace_id, :subject_id, :datasource_id, :question, :status, :policy_hash,
                COALESCE(CAST(:public_id AS uuid), gen_random_uuid())
            )
            RETURNING id
            """
        ),
        {
            "trace_id": trace_id,
            "subject_id": subject_id,
            "datasource_id": datasource_id,
            "question": question,
            "status": status,
            "policy_hash": policy_hash,
            "public_id": public_id,
        },
    )
    return int(result.scalar_one())


async def list_query_logs(
    session: AsyncSession,
    *,
    subject_id: str,
    limit: int = 20,
    before_id: int | None = None,
    statuses: list[str] | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
) -> list[dict[str, Any]]:
    """按主体倒序拉历史记录；`before_id` 用于上一页游标。

    过滤口径（P1-24）：`subject_id` 由路由层决定（本人，或具备 `audit:read` 后查他人）；
    `statuses` 命中状态白名单；日期按上海时区切日，`to_date` 含当天。
    """
    conditions = ["subject_id = :subject_id"]
    params: dict[str, Any] = {"subject_id": subject_id, "limit": limit}
    if before_id is not None:
        conditions.append("id < :before_id")
        params["before_id"] = before_id
    if statuses:
        # 逐值绑定：text() 不展开列表参数，asyncpg 下 `ANY(:list)` 会报类型错。
        placeholders = ", ".join(f":status_{index}" for index in range(len(statuses)))
        conditions.append(f"status IN ({placeholders})")
        for index, value in enumerate(statuses):
            params[f"status_{index}"] = value
    if from_date:
        conditions.append("created_at >= CAST(:from_date AS date AT TIME ZONE 'Asia/Shanghai')")
        params["from_date"] = from_date
    if to_date:
        conditions.append(
            "created_at < CAST(:to_date AS date AT TIME ZONE 'Asia/Shanghai') + interval '1 day'"
        )
        params["to_date"] = to_date
    rows = (
        await session.execute(
            text(
                f"""
                SELECT id, public_id, trace_id, question, status, error_code, sql_fingerprint,
                       rows_returned, duration_ms, policy_hash, model_code, mdl_version,
                       created_at
                FROM t2sql.query_log
                WHERE {' AND '.join(conditions)}
                ORDER BY id DESC
                LIMIT :limit
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(row) for row in rows]


async def get_query_log(
    session: AsyncSession, *, query_id: int, subject_id: str
) -> dict[str, Any] | None:
    """取单条历史详情；按主体隔离，跨人查不到即返回 None。"""
    row = (
        await session.execute(
            text(
                f"""
                {_QUERY_DETAIL_COLUMNS}
                FROM t2sql.query_log
                WHERE id = :query_id AND subject_id = :subject_id
                """
            ),
            {"query_id": query_id, "subject_id": subject_id},
        )
    ).mappings().one_or_none()
    return dict(row) if row else None


async def get_query_log_by_public_id(
    session: AsyncSession, *, public_id: str, subject_id: str
) -> dict[str, Any] | None:
    """按 `public_id`（SSE 下发的 32 位 hex）取详情，同样按主体隔离。

    `public_id` 是 uuid 列，32 位 hex 与带连字符的写法都能 CAST；
    调用方须先用 `resolve_query_ref` 校验形态，避免非法串把 CAST 打成 500。
    """
    row = (
        await session.execute(
            text(
                f"""
                {_QUERY_DETAIL_COLUMNS}
                FROM t2sql.query_log
                WHERE public_id = CAST(:public_id AS uuid) AND subject_id = :subject_id
                """
            ),
            {"public_id": public_id, "subject_id": subject_id},
        )
    ).mappings().one_or_none()
    return dict(row) if row else None


async def insert_audit_event(
    session: AsyncSession, event_id: str, payload: dict[str, Any]
) -> None:
    """与业务变更同事务写 outbox；event_id 唯一，认证中心按此幂等。"""
    await session.execute(
        text(
            """
            INSERT INTO t2sql.audit_outbox (event_id, payload, status)
            VALUES (:event_id, CAST(:payload AS jsonb), 'pending')
            ON CONFLICT (event_id) DO NOTHING
            """
        ),
        {"event_id": event_id, "payload": json.dumps(payload, ensure_ascii=False)},
    )


async def finalize_query_log(
    session: AsyncSession,
    query_id: int,
    *,
    status: str,
    error_code: str | None,
    sql_text: str | None,
    sql_fingerprint: str | None,
    rows_returned: int | None,
    duration_ms: int | None,
    step_ms: dict[str, int],
    prompt_version: str | None,
    model_code: str | None,
    policy_hash: str | None,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    cost: float | None = None,
    mdl_version: str | None = None,
) -> None:
    """终态回填；不覆盖受理行的主体与问题原文。"""
    await session.execute(
        text(
            """
            UPDATE t2sql.query_log
            SET status = :status,
                error_code = :error_code,
                sql_text = :sql_text,
                sql_fingerprint = :sql_fingerprint,
                rows_returned = :rows_returned,
                duration_ms = :duration_ms,
                step_ms = CAST(:step_ms AS jsonb),
                prompt_version = :prompt_version,
                mdl_version = :mdl_version,
                model_code = :model_code,
                policy_hash = :policy_hash,
                tokens_in = :tokens_in,
                tokens_out = :tokens_out,
                cost = :cost
            WHERE id = :query_id
            """
        ),
        {
            "query_id": query_id,
            "status": status,
            "error_code": error_code,
            "sql_text": sql_text,
            "sql_fingerprint": sql_fingerprint,
            "rows_returned": rows_returned,
            "duration_ms": duration_ms,
            "step_ms": json.dumps(step_ms, ensure_ascii=False),
            "prompt_version": prompt_version,
            "mdl_version": mdl_version,
            "model_code": model_code,
            "policy_hash": policy_hash,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cost": cost,
        },
    )


async def list_pending_outbox(
    session: AsyncSession, limit: int = 50
) -> list[OutboxRow]:
    """取待投递事件；按创建时间先到先投，dead 不回流。"""
    result = await session.execute(
        text(
            """
            SELECT id, event_id, payload, retry, created_at
            FROM t2sql.audit_outbox
            WHERE status = 'pending'
            ORDER BY created_at ASC
            LIMIT :limit
            """
        ),
        {"limit": limit},
    )
    rows: list[OutboxRow] = []
    for row in result.fetchall():
        mapping = cast(dict[str, Any], dict(row._mapping))
        payload = mapping["payload"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        rows.append(
            OutboxRow(
                id=int(mapping["id"]),
                event_id=str(mapping["event_id"]),
                payload=cast(dict[str, Any], payload),
                retry=int(mapping["retry"]),
                created_at=mapping["created_at"],
            )
        )
    return rows


async def mark_outbox_sent(session: AsyncSession, event_id: str) -> None:
    await session.execute(
        text(
            """
            UPDATE t2sql.audit_outbox
            SET status = 'sent', relayed_at = now()
            WHERE event_id = :event_id
            """
        ),
        {"event_id": event_id},
    )


async def mark_outbox_retry(
    session: AsyncSession, event_id: str, retry: int, dead: bool
) -> None:
    status = "dead" if dead else "pending"
    await session.execute(
        text(
            """
            UPDATE t2sql.audit_outbox
            SET status = :status, retry = :retry
            WHERE event_id = :event_id
            """
        ),
        {"event_id": event_id, "status": status, "retry": retry},
    )
