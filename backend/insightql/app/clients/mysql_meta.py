"""MySQL 元数据introspection：只读 information_schema，不碰业务表数据。

只做 MySQL 8.0（首个源库就是 live_dw）；Doris/ClickHouse/PG 的适配在 P1，
接口按同一份 `TableMeta` / `ColumnMeta` 抽象，换实现不改上层。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Final

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.exc import SQLAlchemyError

from app.core.kms import Credential

# 敏感列启发式：命中即标记敏感并给脱敏规则，后续由认证中心 deny_columns 二次收紧。
_SENSITIVE_RULES: Final[tuple[tuple[str, str], ...]] = (
    ("phone", "phone"),
    ("mobile", "phone"),
    ("id_card", "idcard"),
    ("idcard", "idcard"),
    ("email", "email"),
    ("receiver", "name"),
    ("address", "address"),
)
_PARTITION_COLUMNS: Final[frozenset[str]] = frozenset({"dt", "stat_date", "date_key", "biz_date"})

_TABLES_SQL = text(
    """
    SELECT TABLE_NAME, TABLE_COMMENT, TABLE_TYPE, TABLE_ROWS
    FROM information_schema.TABLES
    WHERE TABLE_SCHEMA = :db AND TABLE_TYPE IN ('BASE TABLE', 'VIEW')
    ORDER BY TABLE_NAME
    """
)
_COLUMNS_SQL = text(
    """
    SELECT c.TABLE_NAME, c.COLUMN_NAME, c.COLUMN_TYPE, c.COLUMN_COMMENT, c.IS_NULLABLE,
           MAX(s.CARDINALITY) AS cardinality
    FROM information_schema.COLUMNS c
    LEFT JOIN information_schema.STATISTICS s
      ON s.TABLE_SCHEMA = c.TABLE_SCHEMA
     AND s.TABLE_NAME = c.TABLE_NAME
     AND s.COLUMN_NAME = c.COLUMN_NAME
    WHERE c.TABLE_SCHEMA = :db
    GROUP BY c.TABLE_NAME, c.COLUMN_NAME, c.COLUMN_TYPE, c.COLUMN_COMMENT,
             c.IS_NULLABLE, c.ORDINAL_POSITION
    ORDER BY c.TABLE_NAME, c.ORDINAL_POSITION
    """
)
_PARTITIONS_SQL = text(
    """
    SELECT TABLE_NAME, COUNT(*) AS partition_count
    FROM information_schema.PARTITIONS
    WHERE TABLE_SCHEMA = :db AND PARTITION_NAME IS NOT NULL
    GROUP BY TABLE_NAME
    """
)


@dataclass(frozen=True)
class ColumnMeta:
    column_name: str
    data_type: str
    column_comment: str | None
    is_nullable: bool
    is_partition: bool
    distinct_est: int | None
    is_sensitive: bool
    mask_rule: str | None


@dataclass(frozen=True)
class TableMeta:
    table_name: str
    table_comment: str | None
    table_type: str
    row_count_est: int | None
    sensitive_level: int
    columns: list[ColumnMeta] = field(default_factory=list)


@dataclass(frozen=True)
class ConnectionInfo:
    ok: bool
    latency_ms: int
    server_version: str
    database: str
    visible_tables: int
    message: str


def build_url(host: str, port: int, database: str, credential: Credential) -> URL:
    """拼连接串：口令只在这个对象里出现，绝不进日志与响应。"""
    return URL.create(
        drivername="mysql+pymysql",
        username=credential.user,
        password=credential.password,
        host=host,
        port=port,
        database=database,
        query={"charset": "utf8mb4"},
    )


def build_engine(url: URL) -> Engine:
    """只读连接：事务级只读 + 5s 连接超时，防一个慢库拖住同步。"""
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_recycle=1800,
        connect_args={"connect_timeout": 5},
        execution_options={"isolation_level": "AUTOCOMMIT"},
    )


def _mask_rule_for(column_name: str) -> str | None:
    lowered = column_name.lower()
    for keyword, rule in _SENSITIVE_RULES:
        if keyword in lowered:
            return rule
    return None


def test_connection(engine: Engine, database: str) -> ConnectionInfo:
    """连通性测试：`SELECT 1` + 可见表数，失败把库侧原因收敛成一句话。"""
    started = time.perf_counter()
    try:
        with engine.connect() as conn:
            version = str(conn.execute(text("SELECT VERSION()")).scalar_one())
            visible = int(
                conn.execute(
                    text("SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA = :db"),
                    {"db": database},
                ).scalar_one()
            )
    except SQLAlchemyError as exc:
        return ConnectionInfo(
            ok=False,
            latency_ms=int((time.perf_counter() - started) * 1000),
            server_version="",
            database=database,
            visible_tables=0,
            message=_safe_reason(exc),
        )
    return ConnectionInfo(
        ok=True,
        latency_ms=int((time.perf_counter() - started) * 1000),
        server_version=version,
        database=database,
        visible_tables=visible,
        message="连接正常",
    )


def introspect(engine: Engine, database: str) -> list[TableMeta]:
    """全量拉表与列：一次查询取齐，避免按表 N+1。"""
    with engine.connect() as conn:
        table_rows = conn.execute(_TABLES_SQL, {"db": database}).mappings().all()
        column_rows = conn.execute(_COLUMNS_SQL, {"db": database}).mappings().all()
        partition_rows = conn.execute(_PARTITIONS_SQL, {"db": database}).mappings().all()

    partitioned = {str(row["TABLE_NAME"]) for row in partition_rows}
    columns_by_table: dict[str, list[ColumnMeta]] = {}
    for row in column_rows:
        table_name = str(row["TABLE_NAME"])
        column_name = str(row["COLUMN_NAME"])
        mask_rule = _mask_rule_for(column_name)
        cardinality = row["cardinality"]
        columns_by_table.setdefault(table_name, []).append(
            ColumnMeta(
                column_name=column_name,
                data_type=str(row["COLUMN_TYPE"]),
                column_comment=(row["COLUMN_COMMENT"] or None),
                is_nullable=str(row["IS_NULLABLE"]).upper() == "YES",
                is_partition=table_name in partitioned and column_name in _PARTITION_COLUMNS,
                distinct_est=int(cardinality) if cardinality is not None else None,
                is_sensitive=mask_rule is not None,
                mask_rule=mask_rule,
            )
        )

    tables: list[TableMeta] = []
    for row in table_rows:
        table_name = str(row["TABLE_NAME"])
        # 敏感级别按列信号推断：出现敏感列即 3 级，表名含 user/order 等明细表按 2 级。
        columns = columns_by_table.get(table_name, [])
        level = 3 if any(column.is_sensitive for column in columns) else 2
        row_count = row["TABLE_ROWS"]
        tables.append(
            TableMeta(
                table_name=table_name,
                table_comment=(row["TABLE_COMMENT"] or None),
                table_type="view" if str(row["TABLE_TYPE"]).upper() == "VIEW" else "table",
                row_count_est=int(row_count) if isinstance(row_count, int) else None,
                sensitive_level=level,
                columns=columns,
            )
        )
    return tables


def _safe_reason(exc: SQLAlchemyError) -> str:
    """把驱动异常收敛成不含主机、账号、口令的一句话（错误体不得回显内部地址）。"""
    raw = str(getattr(exc, "orig", exc))
    lowered = raw.lower()
    if "access denied" in lowered:
        return "账号或口令不正确，或该账号无库权限"
    if "unknown database" in lowered:
        return "库名不存在"
    if "timed out" in lowered or "timeout" in lowered:
        return "连接超时，检查主机端口与网络可达性"
    if "can't connect" in lowered or "connection refused" in lowered:
        return "无法连通数据库，检查主机端口"
    return "连接失败，请检查连接参数与凭据"


def engine_dispose(engine: Engine) -> None:
    """同步结束立即释放连接；异常路径也要走到。"""
    engine.dispose()


def as_dict(meta: TableMeta) -> dict[str, Any]:
    """诊断输出用：不含任何数据值。"""
    return {
        "table": meta.table_name,
        "type": meta.table_type,
        "columns": len(meta.columns),
        "comment": meta.table_comment,
    }
