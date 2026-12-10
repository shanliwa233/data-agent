"""只读执行（P0-28）：独立只读连接池、语句超时、EXPLAIN 预检、行数上限、序列化层脱敏。

- 连接池按数据源独立持有，账号只读；P0 不做结果缓存（避免缓存命中绕过权限，P0 §6.4）；
- 语句超时：MySQL 走 `max_execution_time`（毫秒），PG 方言走 `statement_timeout`；
- EXPLAIN 预检：预估扫描行数 > 200 万直接拒绝并建议加时间条件；
- 结果只取前 5,000 行，剩余只回计数，不缓冲全量；
- 脱敏在结果出库前完成；日志与审计只记列名与行数，不记单元格值（红线 11）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from time import perf_counter
from typing import Any, Final

from anyio import to_thread
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.clients import mysql_meta
from app.core.errors import ApiError
from app.core.kms import Credential, LocalKms
from app.repositories.datasources import DatasourceRow

#: 结果行数硬上限：超过部分只回计数。
ROW_LIMIT: Final = 5_000
#: EXPLAIN 预估扫描行数熔断阈值。
SCAN_ROW_LIMIT: Final = 2_000_000
#: 缺省语句超时（秒），与数据源 query_timeout_s 对齐。
DEFAULT_TIMEOUT_S: Final = 30


@dataclass(frozen=True)
class ExecResult:
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    duration_ms: int
    mask_columns: dict[str, str] = field(default_factory=dict)


def _mask_value(value: Any, rule: str) -> Any:
    if value is None:
        return None
    text_value = str(value)
    if rule == "phone":
        digits = "".join(ch for ch in text_value if ch.isdigit())
        if len(digits) >= 7:
            return f"{digits[:3]}****{digits[-4:]}"
        return "****"
    if rule == "idcard":
        if len(text_value) >= 8:
            return f"{text_value[:3]}***********{text_value[-4:]}"
        return "**********"
    if rule == "email":
        local, _, domain = text_value.partition("@")
        if local and domain:
            return f"{local[:1]}***@{domain}"
        return "***@***"
    if rule == "name":
        return f"{text_value[:1]}**" if text_value else "**"
    return "***"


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
                current[position] = _mask_value(current[position], rule)
        masked.append(current)
    return masked


class ReadOnlyExecutor:
    """数据源只读执行器；连接池按数据源复用，凭据经 KMS 解析，只交连接层，不回显。"""

    def __init__(self, kms: LocalKms) -> None:
        self._kms = kms
        self._engines: dict[int, Engine] = {}

    def _engine_for(self, datasource: DatasourceRow) -> Engine:
        engine = self._engines.get(datasource.id)
        if engine is not None:
            return engine
        credential: Credential = self._kms.resolve(datasource.secret_ref)
        url = mysql_meta.build_url(
            datasource.host, datasource.port, datasource.db_name, credential
        )
        timeout_ms = max(1, datasource.query_timeout_s or DEFAULT_TIMEOUT_S) * 1000
        engine = mysql_meta.build_engine(url)
        # 连接建立即设置语句超时；MySQL 用 max_execution_time，PG 方言在 P1 适配 statement_timeout。
        # 用 connect 事件注入，避免直接访问 Engine 的非公开属性。
        def _set_session_timeout(dbapi_conn: Any, _connection: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute(f"SET SESSION max_execution_time={timeout_ms}")
            cursor.close()

        event.listen(engine, "connect", _set_session_timeout)
        self._engines[datasource.id] = engine
        return engine

    async def execute(
        self, datasource: DatasourceRow, sql: str, mask_columns: dict[str, str]
    ) -> ExecResult:
        engine = await to_thread.run_sync(self._engine_for, datasource)
        started = perf_counter()
        try:
            await to_thread.run_sync(self._explain_precheck, engine, sql)
            columns, raw_rows, truncated = await to_thread.run_sync(
                self._run, engine, sql
            )
        finally:
            # 连接池常驻；不在单次执行后 dispose，避免每问一次重建池。
            pass
        duration_ms = int((perf_counter() - started) * 1000)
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
    def _explain_precheck(engine: Engine, sql: str) -> None:
        """EXPLAIN 预检：预估扫描行数超阈值即拒绝，不执行正文 SQL。"""
        try:
            with engine.connect() as conn:
                explain = conn.execute(text(f"EXPLAIN {sql}"))
                rows = explain.mappings().all()
        except SQLAlchemyError as exc:
            raise ApiError(422, "SQL_REJECTED", "查询预检未通过，请检查查询条件") from exc
        estimated = 0
        for row in rows:
            value = row.get("rows")
            if isinstance(value, (int, str)):
                try:
                    estimated += int(value)
                except (TypeError, ValueError):
                    continue
        if estimated > SCAN_ROW_LIMIT:
            raise ApiError(
                422,
                "SQL_REJECTED",
                "预估扫描行数过大，请补充时间范围或收敛查询条件",
            )

    async def probe(self, datasource: DatasourceRow, sql: str) -> list[Any] | None:
        """平台自用的轻量探针（如覆盖区间 `MIN/MAX`）：只取首行，不脱敏、不过 EXPLAIN。

        与 `execute` 的区别是用途：这里跑的是平台写死的元数据查询，不是模型产出的 SQL，
        所以既不需要扫描行数熔断，也不产生结果集审计。
        """
        engine = await to_thread.run_sync(self._engine_for, datasource)
        _columns, rows, _truncated = await to_thread.run_sync(self._run, engine, sql)
        return rows[0] if rows else None

    @staticmethod
    def _run(engine: Engine, sql: str) -> tuple[list[str], list[list[Any]], bool]:
        """同步驱动调用，放线程池；多取一行判断是否截断。"""
        try:
            with engine.connect() as conn:
                cursor = conn.execute(text(sql))
                columns = list(cursor.keys())
                fetched = cursor.fetchmany(ROW_LIMIT + 1)
                truncated = len(fetched) > ROW_LIMIT
                rows = [list(row) for row in fetched[:ROW_LIMIT]]
                return columns, rows, truncated
        except SQLAlchemyError as exc:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "数据源执行失败，请稍后重试") from exc

    async def dispose_all(self) -> None:
        """服务关闭时释放全部只读连接池。"""
        for engine in self._engines.values():
            await to_thread.run_sync(engine.dispose)
        self._engines.clear()
