"""只读执行（W3 保底）：独立只读连接、语句超时、行数上限、序列化层脱敏。

连接池与元数据库严格分开（AGENTS §3）；W4 再接 EXPLAIN 预检、扫描行数熔断、
row_filter AST 注入与强制 LIMIT 补全。单元格值不进日志、不进 trace（红线 11）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from time import perf_counter
from typing import Any, Final

from anyio import to_thread
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.clients import mysql_meta
from app.core.errors import ApiError
from app.core.kms import Credential, LocalKms
from app.repositories.datasources import DatasourceRow

_MASK_RULES: Final[dict[str, str]] = {
    "phone": "***",
    "idcard": "***",
    "email": "a***@***",
    "name": "**",
    "address": "***",
}


@dataclass(frozen=True)
class ExecResult:
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    duration_ms: int
    mask_columns: dict[str, str] = field(default_factory=dict)


def _mask(value: Any, rule: str) -> Any:
    if value is None:
        return None
    return _MASK_RULES.get(rule, "***")


def apply_mask(
    columns: list[str], rows: list[list[Any]], mask_columns: dict[str, str]
) -> list[list[Any]]:
    """按 `mask_columns` 在序列化层脱敏；缺规则的列不在这里臆造。"""
    if not mask_columns:
        return rows
    index = {name: i for i, name in enumerate(columns)}
    masked: list[list[Any]] = []
    for row in rows:
        current = list(row)
        for column, rule in mask_columns.items():
            position = index.get(column)
            if position is not None:
                current[position] = _mask(current[position], rule)
        masked.append(current)
    return masked


class ReadOnlyExecutor:
    """数据源只读执行器；凭据经 KMS 解析，只交连接层，不回显。"""

    def __init__(self, kms: LocalKms) -> None:
        self._kms = kms

    async def execute(
        self, datasource: DatasourceRow, sql: str, mask_columns: dict[str, str]
    ) -> ExecResult:
        credential: Credential = self._kms.resolve(datasource.secret_ref)
        url = mysql_meta.build_url(
            datasource.host, datasource.port, datasource.db_name, credential
        )
        engine = await to_thread.run_sync(mysql_meta.build_engine, url)
        started = perf_counter()
        try:
            result = await to_thread.run_sync(
                self._run, engine, sql, datasource.max_rows
            )
        finally:
            await to_thread.run_sync(engine.dispose)
        duration_ms = int((perf_counter() - started) * 1000)
        columns, raw_rows, truncated = result
        rows = apply_mask(columns, raw_rows, mask_columns)
        return ExecResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            duration_ms=duration_ms,
            mask_columns=mask_columns,
        )

    @staticmethod
    def _run(
        engine: Any, sql: str, max_rows: int
    ) -> tuple[list[str], list[list[Any]], bool]:
        """同步驱动调用，放线程池；多取一行判断是否截断。"""
        try:
            with engine.connect() as conn:
                cursor = conn.execute(text(sql))
                columns = list(cursor.keys())
                fetched = cursor.fetchmany(max_rows + 1)
                truncated = len(fetched) > max_rows
                rows = [list(row) for row in fetched[:max_rows]]
                return columns, rows, truncated
        except SQLAlchemyError as exc:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "数据源执行失败，请稍后重试") from exc
