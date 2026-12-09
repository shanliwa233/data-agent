"""数据源领域服务：接入、连通性测试、Schema 同步、审计留痕。

KMS 引用在这里才被解析成明文账号，且只交给连接层；异常与日志都不回显口令。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from anyio import to_thread
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients import mysql_meta
from app.core.errors import ApiError
from app.core.ids import new_event_id
from app.core.kms import Credential, LocalKms
from app.repositories import datasources as repo
from app.repositories.datasources import DatasourceRow
from app.schemas.datasource import (
    ColumnMetaOut,
    ConnectionTestResult,
    DatasourceCreate,
    SyncDiff,
    TableMetaOut,
)
from app.services.schema_sync import diff_snapshot


@dataclass(frozen=True)
class SyncOutcome:
    diff: SyncDiff


class DatasourceService:
    """数据源用例集合；事务边界在方法内部，异常直接抛出由路由层统一转错误体。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        kms: LocalKms,
    ) -> None:
        self._session_factory = session_factory
        self._kms = kms

    async def list_all(self) -> list[DatasourceRow]:
        async with self._session_factory() as session:
            return await repo.list_datasources(session)

    async def get(self, datasource_id: int) -> DatasourceRow:
        async with self._session_factory() as session:
            row = await repo.get_datasource(session, datasource_id)
        if row is None:
            raise ApiError(404, "INVALID_ARGUMENT", "数据源不存在")
        return row

    async def create(self, payload: DatasourceCreate, created_by: str) -> DatasourceRow:
        async with self._session_factory() as session:
            if await repo.get_by_code(session, payload.code) is not None:
                raise ApiError(422, "INVALID_ARGUMENT", "数据源编码已存在")
            try:
                row = await repo.create_datasource(session, payload, created_by)
            except IntegrityError as exc:
                raise ApiError(422, "INVALID_ARGUMENT", "数据源编码已存在") from exc
            await repo.insert_audit_event(
                session,
                new_event_id(),
                {
                    "event": "datasource.create",
                    "operator": created_by,
                    "datasource": row.code,
                    "host": f"{row.host}:{row.port}",
                    "db_type": row.db_type,
                    "account_mode": row.account_mode,
                    "occurred_at": datetime.now(UTC).isoformat(),
                },
            )
            await session.commit()
        return row

    async def delete(self, datasource_id: int, operator: str) -> None:
        async with self._session_factory() as session:
            row = await repo.get_datasource(session, datasource_id)
            if row is None:
                raise ApiError(404, "INVALID_ARGUMENT", "数据源不存在")
            await repo.insert_audit_event(
                session,
                new_event_id(),
                {
                    "event": "datasource.delete",
                    "operator": operator,
                    "datasource": row.code,
                    "host": f"{row.host}:{row.port}",
                    "occurred_at": datetime.now(UTC).isoformat(),
                },
            )
            await repo.delete_datasource(session, datasource_id)
            await session.commit()

    async def test_connection(self, datasource_id: int) -> ConnectionTestResult:
        row = await self.get(datasource_id)
        credential = self._kms.resolve(row.secret_ref)
        url = mysql_meta.build_url(row.host, row.port, row.db_name, credential)
        engine = await to_thread.run_sync(mysql_meta.build_engine, url)
        try:
            info = await to_thread.run_sync(mysql_meta.test_connection, engine, row.db_name)
        finally:
            await to_thread.run_sync(engine.dispose)
        if not info.ok:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", info.message)
        return ConnectionTestResult(
            ok=info.ok,
            latency_ms=info.latency_ms,
            server_version=info.server_version,
            database=info.database,
            visible_tables=info.visible_tables,
            message=info.message,
        )

    async def sync(self, datasource_id: int) -> SyncDiff:
        """全量同步：拉 information_schema → 算 diff → 覆盖写 → 更新 last_sync_at。"""
        row = await self.get(datasource_id)
        if row.status != 1:
            raise ApiError(422, "INVALID_ARGUMENT", "数据源已停用，无法同步")
        credential: Credential = self._kms.resolve(row.secret_ref)
        url = mysql_meta.build_url(row.host, row.port, row.db_name, credential)
        engine = await to_thread.run_sync(mysql_meta.build_engine, url)
        try:
            tables = await to_thread.run_sync(mysql_meta.introspect, engine, row.db_name)
        finally:
            await to_thread.run_sync(engine.dispose)
        if not tables:
            raise ApiError(
                422,
                "INVALID_ARGUMENT",
                "该账号看不到任何表，请检查只读账号授权范围",
            )

        async with self._session_factory() as session:
            previous = await repo.load_snapshot(session, datasource_id)
            diff = diff_snapshot(previous, tables)
            await repo.replace_snapshot(session, datasource_id, tables)
            synced_at = await repo.touch_sync_time(session, datasource_id)
            await session.commit()
        return SyncDiff(
            datasource_id=datasource_id,
            datasource_code=row.code,
            synced_at=synced_at,
            total_tables=diff.total_tables,
            total_columns=diff.total_columns,
            added_tables=diff.added_tables,
            removed_tables=diff.removed_tables,
            changed_tables=diff.changed_tables,
        )

    async def snapshot(self, datasource_id: int) -> list[TableMetaOut]:
        """字段只读视图：列表页展开某张表时用，列按名字排序保证稳定。"""
        await self.get(datasource_id)
        async with self._session_factory() as session:
            snapshot = await repo.load_snapshot(session, datasource_id)
        tables: list[TableMetaOut] = []
        for table in sorted(snapshot.values(), key=lambda item: item.table_name):
            columns: list[ColumnMetaOut] = [
                ColumnMetaOut(
                    column_name=column.column_name,
                    data_type=column.data_type,
                    column_comment=column.column_comment,
                    is_nullable=column.is_nullable,
                    is_partition=column.is_partition,
                    distinct_est=column.distinct_est,
                    is_sensitive=column.is_sensitive,
                    mask_rule=column.mask_rule,
                )
                for column in sorted(table.columns.values(), key=lambda item: item.column_name)
            ]
            tables.append(
                TableMetaOut(
                    table_name=table.table_name,
                    table_comment=table.table_comment,
                    table_type=table.table_type,
                    row_count_est=None,
                    sensitive_level=3 if any(c.is_sensitive for c in columns) else 2,
                    column_count=len(columns),
                    columns=columns,
                )
            )
        return tables
