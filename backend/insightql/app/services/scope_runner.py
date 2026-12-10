"""按主体数据范围执行只读 SQL 的公共入口。

看板重跑与导出都走这里：先取 `data_scope`（拿不到就拒绝），再用快照列白名单过 Guard，
最后由只读执行器跑。任何环节都不允许「跳过 Guard 直接执行」。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.authz import AuthzClient
from app.core.errors import ApiError
from app.repositories import datasources as ds_repo
from app.services.executor import ReadOnlyExecutor
from app.services.guard import GuardContext, check as guard_check


@dataclass(frozen=True)
class ScopedRun:
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    duration_ms: int
    policy_hash: str
    sql_text: str
    mask_columns: dict[str, str]


async def run_scoped(
    session: AsyncSession,
    authz: AuthzClient,
    executor: ReadOnlyExecutor,
    *,
    datasource_id: int,
    sql: str,
    subject_id: str,
    max_rows_cap: int | None = None,
    as_service: bool = True,
) -> ScopedRun:
    datasource = await ds_repo.get_datasource(session, datasource_id)
    if datasource is None or datasource.status != 1:
        raise ApiError(422, "INVALID_ARGUMENT", "数据源不可用")
    scope = await authz.data_scope(subject_id, datasource.code, as_service=as_service)
    snapshot = await ds_repo.load_snapshot(session, datasource.id)
    # `tables: ["*"]` 表示该数据源全部表可查（仍受 deny_tables 限制），不能当成空集。
    if "*" in scope.tables:
        allowed_tables = set(snapshot) - set(scope.deny_tables)
    else:
        allowed_tables = (set(snapshot) & set(scope.tables)) - set(scope.deny_tables)
    if not allowed_tables:
        raise ApiError(
            403,
            "AUTHZ_DENIED",
            "当前账号在该数据源没有可查询的表",
            details={"policy_hash": scope.policy_hash},
        )
    allowed_columns = [
        column for table in allowed_tables for column in snapshot[table].columns
    ]
    max_rows = datasource.max_rows or 5000
    if max_rows_cap:
        max_rows = min(max_rows, max_rows_cap)
    guard_ctx = GuardContext(
        allowed_tables=sorted(allowed_tables),
        allowed_columns=allowed_columns,
        deny_columns=list(scope.deny_columns),
        row_filter=scope.row_filter,
        max_rows=max_rows,
        dialect="mysql",
    )
    result = guard_check(sql, guard_ctx)
    if not result.passed:
        raise ApiError(
            422,
            "SQL_REJECTED",
            "SQL 未通过安全校验，请重新从查询保存",
            details={"rule": result.rule},
        )
    cleaned = result.cleaned_sql or sql
    executed = await executor.execute(datasource, cleaned, scope.mask_columns)
    return ScopedRun(
        columns=executed.columns,
        rows=executed.rows,
        row_count=executed.row_count,
        truncated=executed.truncated,
        duration_ms=executed.duration_ms,
        policy_hash=scope.policy_hash,
        sql_text=cleaned,
        mask_columns=dict(scope.mask_columns),
    )
