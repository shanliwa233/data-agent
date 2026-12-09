"""数据源与元数据快照的仓储：只在本层写 SQL（AGENTS.md §2 依赖方向）。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.mysql_meta import ColumnMeta, TableMeta
from app.schemas.datasource import DatasourceCreate

_DATASOURCE_COLUMNS = """
    id, code, name, db_type, host, port, db_name, account_mode, secret_ref,
    max_rows, query_timeout_s, status, last_sync_at, created_by, created_at, updated_at
"""


@dataclass(frozen=True)
class DatasourceRow:
    """数据源行：口令不在库里，只有 `secret_ref`。"""

    id: int
    code: str
    name: str
    db_type: str
    host: str
    port: int
    db_name: str
    account_mode: str
    secret_ref: str
    max_rows: int
    query_timeout_s: int
    status: int
    last_sync_at: datetime | None
    created_by: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class SnapshotTable:
    """已落库的快照表，用于与本次拉取结果做 diff。"""

    table_name: str
    table_comment: str | None
    table_type: str
    columns: dict[str, ColumnMeta] = field(default_factory=dict)


def _to_datasource(row: Any) -> DatasourceRow:
    mapping = cast(dict[str, Any], dict(row._mapping))
    return DatasourceRow(**mapping)


async def list_datasources(session: AsyncSession) -> list[DatasourceRow]:
    result = await session.execute(
        text(f"SELECT {_DATASOURCE_COLUMNS} FROM t2sql.datasource ORDER BY id")
    )
    return [_to_datasource(row) for row in result.fetchall()]


async def get_datasource(session: AsyncSession, datasource_id: int) -> DatasourceRow | None:
    result = await session.execute(
        text(f"SELECT {_DATASOURCE_COLUMNS} FROM t2sql.datasource WHERE id = :id"),
        {"id": datasource_id},
    )
    row = result.first()
    return _to_datasource(row) if row is not None else None


async def get_by_code(session: AsyncSession, code: str) -> DatasourceRow | None:
    result = await session.execute(
        text(f"SELECT {_DATASOURCE_COLUMNS} FROM t2sql.datasource WHERE code = :code"),
        {"code": code},
    )
    row = result.first()
    return _to_datasource(row) if row is not None else None


async def create_datasource(
    session: AsyncSession, payload: DatasourceCreate, created_by: str
) -> DatasourceRow:
    result = await session.execute(
        text(
            f"""
            INSERT INTO t2sql.datasource (
                code, name, db_type, host, port, db_name, account_mode, secret_ref,
                max_rows, query_timeout_s, status, created_by
            ) VALUES (
                :code, :name, :db_type, :host, :port, :db_name, :account_mode, :secret_ref,
                :max_rows, :query_timeout_s, 1, :created_by
            )
            RETURNING {_DATASOURCE_COLUMNS}
            """
        ),
        {
            "code": payload.code,
            "name": payload.name,
            "db_type": payload.db_type,
            "host": payload.host,
            "port": payload.port,
            "db_name": payload.db_name,
            "account_mode": payload.account_mode,
            "secret_ref": payload.secret_ref,
            "max_rows": payload.max_rows,
            "query_timeout_s": payload.query_timeout_s,
            "created_by": created_by,
        },
    )
    row = result.first()
    if row is None:
        raise RuntimeError("数据源写入未返回结果")
    return _to_datasource(row)


async def delete_datasource(session: AsyncSession, datasource_id: int) -> None:
    """按外键逆序删：列 → 表快照 → 数据源；审计事件在删除前同事务写入 outbox。"""
    await session.execute(
        text(
            """
            DELETE FROM t2sql.ds_column
            WHERE table_id IN (SELECT id FROM t2sql.ds_table WHERE datasource_id = :id)
            """
        ),
        {"id": datasource_id},
    )
    await session.execute(
        text("DELETE FROM t2sql.ds_table WHERE datasource_id = :id"), {"id": datasource_id}
    )
    await session.execute(
        text("DELETE FROM t2sql.datasource WHERE id = :id"), {"id": datasource_id}
    )


async def load_snapshot(session: AsyncSession, datasource_id: int) -> dict[str, SnapshotTable]:
    """把当前快照读成内存结构，供 diff 使用（一次查询，避免按表 N+1）。"""
    result = await session.execute(
        text(
            """
            SELECT t.table_name, t.table_comment, t.table_type,
                   c.column_name, c.data_type, c.column_comment, c.is_nullable,
                   c.is_partition, c.distinct_est, c.is_sensitive, c.mask_rule
            FROM t2sql.ds_table t
            LEFT JOIN t2sql.ds_column c ON c.table_id = t.id
            WHERE t.datasource_id = :id
            ORDER BY t.table_name, c.column_name
            """
        ),
        {"id": datasource_id},
    )
    snapshot: dict[str, SnapshotTable] = {}
    for row in result.fetchall():
        mapping = cast(dict[str, Any], dict(row._mapping))
        table_name = str(mapping["table_name"])
        table = snapshot.get(table_name)
        if table is None:
            table = SnapshotTable(
                table_name=table_name,
                table_comment=cast(str | None, mapping["table_comment"]),
                table_type=str(mapping["table_type"]),
            )
            snapshot[table_name] = table
        column_name = mapping["column_name"]
        if column_name is None:
            continue
        table.columns[str(column_name)] = ColumnMeta(
            column_name=str(column_name),
            data_type=str(mapping["data_type"]),
            column_comment=cast(str | None, mapping["column_comment"]),
            is_nullable=bool(mapping["is_nullable"]),
            is_partition=bool(mapping["is_partition"]),
            distinct_est=cast(int | None, mapping["distinct_est"]),
            is_sensitive=bool(mapping["is_sensitive"]),
            mask_rule=cast(str | None, mapping["mask_rule"]),
        )
    return snapshot


async def replace_snapshot(
    session: AsyncSession, datasource_id: int, tables: list[TableMeta]
) -> None:
    """覆盖写：先删旧快照再整批插入，只保留当前版本（docs/02 §4.2）。"""
    await session.execute(
        text(
            """
            DELETE FROM t2sql.ds_column
            WHERE table_id IN (SELECT id FROM t2sql.ds_table WHERE datasource_id = :id)
            """
        ),
        {"id": datasource_id},
    )
    await session.execute(
        text("DELETE FROM t2sql.ds_table WHERE datasource_id = :id"), {"id": datasource_id}
    )

    for table in tables:
        inserted = await session.execute(
            text(
                """
                INSERT INTO t2sql.ds_table (
                    datasource_id, table_name, table_comment, table_type,
                    row_count_est, sensitive_level
                ) VALUES (
                    :datasource_id, :table_name, :table_comment, :table_type,
                    :row_count_est, :sensitive_level
                )
                RETURNING id
                """
            ),
            {
                "datasource_id": datasource_id,
                "table_name": table.table_name,
                "table_comment": table.table_comment,
                "table_type": table.table_type,
                "row_count_est": table.row_count_est,
                "sensitive_level": table.sensitive_level,
            },
        )
        table_id = int(inserted.scalar_one())
        if not table.columns:
            continue
        await session.execute(
            text(
                """
                INSERT INTO t2sql.ds_column (
                    table_id, column_name, data_type, column_comment, is_nullable,
                    is_partition, distinct_est, is_sensitive, mask_rule
                ) VALUES (
                    :table_id, :column_name, :data_type, :column_comment, :is_nullable,
                    :is_partition, :distinct_est, :is_sensitive, :mask_rule
                )
                """
            ),
            [
                {
                    "table_id": table_id,
                    "column_name": column.column_name,
                    "data_type": column.data_type,
                    "column_comment": column.column_comment,
                    "is_nullable": column.is_nullable,
                    "is_partition": column.is_partition,
                    "distinct_est": column.distinct_est,
                    "is_sensitive": column.is_sensitive,
                    "mask_rule": column.mask_rule,
                }
                for column in table.columns
            ],
        )


async def touch_sync_time(session: AsyncSession, datasource_id: int) -> datetime:
    result = await session.execute(
        text(
            """
            UPDATE t2sql.datasource
            SET last_sync_at = now(), updated_at = now()
            WHERE id = :id
            RETURNING last_sync_at
            """
        ),
        {"id": datasource_id},
    )
    return cast(datetime, result.scalar_one())


async def count_snapshot(session: AsyncSession, datasource_id: int) -> tuple[int, int]:
    result = await session.execute(
        text(
            """
            SELECT COUNT(DISTINCT t.id) AS table_count, COUNT(c.id) AS column_count
            FROM t2sql.ds_table t
            LEFT JOIN t2sql.ds_column c ON c.table_id = t.id
            WHERE t.datasource_id = :id
            """
        ),
        {"id": datasource_id},
    )
    row = result.one()
    return int(row[0]), int(row[1])


async def insert_audit_event(session: AsyncSession, event_id: str, payload: dict[str, Any]) -> None:
    """审计与业务同事务写入 outbox（红线 8）：调用方负责事务边界。"""
    await session.execute(
        text(
            """
            INSERT INTO t2sql.audit_outbox (event_id, payload, status)
            VALUES (:event_id, CAST(:payload AS jsonb), 'pending')
            """
        ),
        {"event_id": event_id, "payload": json.dumps(payload, ensure_ascii=False)},
    )
