"""导出服务（P2-13）：CSV / XLSX 落对象存储，7 天预签名下载。

三条约束：
1. 只能导出**自己发起**的查询，行级口径按当时提问人重算，不复用别人的结果；
2. 仍然走 Guard 与只读执行器，单次最多 5,000 行（与结果集上限一致），超限即在文件里截断；
3. 下载走预签名 URL，不把对象存储凭据交给前端；过期后清理对象并标记 `expired`。
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from minio import Minio
from openpyxl import Workbook
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.authz import AuthzClient
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.ids import prefixed_event_id
from app.core.kms import LocalKms
from app.repositories import export as repo
from app.repositories.eval import insert_audit_event
from app.services.executor import ROW_LIMIT, ReadOnlyExecutor
from app.services.scope_runner import run_scoped

logger = logging.getLogger(__name__)

_CONTENT_TYPES = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


class ExportService:
    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        authz: AuthzClient,
        settings: Settings,
        kms: LocalKms,
    ) -> None:
        self._factory = factory
        self._authz = authz
        self._settings = settings
        self._executor = ReadOnlyExecutor(kms)
        self._client: Minio | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    # ---------------- 对外 ----------------

    async def create(
        self, *, query_id: int, subject_id: str, fmt: str, row_limit: int
    ) -> dict[str, Any]:
        async with self._factory() as session:
            query = (
                await session.execute(
                    text(
                        """
                        SELECT id, subject_id, sql_text, datasource_id
                        FROM t2sql.query_log WHERE id = :id
                        """
                    ),
                    {"id": query_id},
                )
            ).mappings().one_or_none()
            if query is None:
                raise ApiError(404, "QUERY_NOT_FOUND", "查询不存在")
            if query["subject_id"] != subject_id:
                raise ApiError(403, "AUTHZ_DENIED", "只能导出自己发起的查询")
            if not query["sql_text"]:
                raise ApiError(422, "INVALID_ARGUMENT", "该查询没有可导出的结果")
            job = await repo.create(
                session,
                query_id=query_id,
                subject_id=subject_id,
                fmt=fmt,
                row_limit=min(row_limit, ROW_LIMIT),
            )
            await session.commit()
        task = asyncio.create_task(self._run(job["id"]), name=f"export-{job['id']}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return repo.to_out(job)

    async def list_for(self, subject_id: str) -> list[dict[str, Any]]:
        async with self._factory() as session:
            rows = await repo.list_for(session, subject_id)
        return [repo.to_out(row) for row in rows]

    async def get(self, job_id: int, *, subject_id: str, is_admin: bool) -> dict[str, Any]:
        async with self._factory() as session:
            row = await repo.get(session, job_id)
        if row is None or (row["subject_id"] != subject_id and not is_admin):
            raise ApiError(404, "INVALID_ARGUMENT", "导出任务不存在")
        url = None
        if row["status"] == "succeeded" and row.get("object_key"):
            expires = row.get("expires_at")
            if expires is not None and expires <= datetime.now(UTC):
                async with self._factory() as session:
                    await repo.expire_sweep(session, job_id)
                    await session.commit()
                row = dict(row, status="expired")
            else:
                url = self._presign(str(row["object_key"]))
        return repo.to_out(row, url)

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        await self._executor.dispose_all()

    # ---------------- 执行 ----------------

    async def _run(self, job_id: int) -> None:
        try:
            async with self._factory() as session:
                job = await repo.get(session, job_id)
                if job is None:
                    return
                await repo.mark_running(session, job_id)
                await session.commit()
                query = (
                    await session.execute(
                        text(
                            """
                            SELECT id, sql_text, datasource_id
                            FROM t2sql.query_log WHERE id = :id
                            """
                        ),
                        {"id": job["query_id"]},
                    )
                ).mappings().one_or_none()
                if query is None:
                    await repo.mark_failed(
                        session, job_id, code="QUERY_NOT_FOUND", message="查询已被清理"
                    )
                    await session.commit()
                    return
                scoped = await run_scoped(
                    session,
                    self._authz,
                    self._executor,
                    datasource_id=int(query["datasource_id"]),
                    sql=str(query["sql_text"]),
                    subject_id=str(job["subject_id"]),
                    max_rows_cap=int(job["row_limit"]),
                )
            data = _render(str(job["format"]), scoped.columns, scoped.rows)
            key = f"exports/{job['subject_id']}/{job_id}.{job['format']}"
            await asyncio.to_thread(self._upload, key, data, str(job["format"]))
            expires_at = datetime.now(UTC) + timedelta(days=self._settings.export_ttl_days)
            async with self._factory() as session:
                await repo.mark_succeeded(
                    session,
                    job_id,
                    object_key=key,
                    rows_exported=scoped.row_count,
                    masked_columns=sorted(scoped.mask_columns),
                    expires_at=expires_at,
                )
                await insert_audit_event(
                    session,
                    prefixed_event_id("export"),
                    {
                        "event": "data.export",
                        "subject": str(job["subject_id"]),
                        "resource": f"query:{int(job['query_id'])}",
                        "export_id": job_id,
                        "format": job["format"],
                        "rows": scoped.row_count,
                        "policy_hash": scoped.policy_hash,
                        "occurred_at": datetime.now(UTC).isoformat(),
                    },
                )
                await session.commit()
        except ApiError as exc:
            await self._fail(job_id, exc.code, exc.message)
        except Exception as exc:  # noqa: BLE001 - 导出失败只影响本任务
            logger.warning("export failed", extra={"event": "export.error"})
            await self._fail(job_id, "UPSTREAM_UNAVAILABLE", exc.__class__.__name__)

    async def _fail(self, job_id: int, code: str, message: str) -> None:
        try:
            async with self._factory() as session:
                await repo.mark_failed(session, job_id, code=code, message=message)
                await session.commit()
        except Exception:  # noqa: BLE001
            logger.warning("export mark failed error", extra={"event": "export.mark_error"})

    # ---------------- 对象存储 ----------------

    def _minio(self) -> Minio:
        if self._client is None:
            self._client = Minio(
                self._settings.minio_endpoint,
                access_key=self._settings.minio_access_key,
                secret_key=self._settings.minio_secret_key.get_secret_value(),
                secure=self._settings.minio_secure,
            )
        return self._client

    def _upload(self, key: str, data: bytes, fmt: str) -> None:
        client = self._minio()
        bucket = self._settings.minio_bucket
        if not client.bucket_exists(bucket):
            client.make_bucket(bucket)
        client.put_object(
            bucket,
            key,
            io.BytesIO(data),
            length=len(data),
            content_type=_CONTENT_TYPES.get(fmt, "application/octet-stream"),
        )

    def _presign(self, key: str) -> str | None:
        try:
            return self._minio().presigned_get_object(
                self._settings.minio_bucket,
                key,
                expires=timedelta(days=self._settings.export_ttl_days),
            )
        except Exception:  # noqa: BLE001 - 对象存储不可用时不阻断查询查看
            logger.warning("presign failed", extra={"event": "export.presign_error"})
            return None


def _render(fmt: str, columns: list[str], rows: list[list[Any]]) -> bytes:
    if fmt == "xlsx":
        workbook = Workbook(write_only=True)
        sheet = workbook.create_sheet("result")
        sheet.append(columns)
        for row in rows:
            sheet.append([_cell(value) for value in row])
        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()
    buffer = io.StringIO()
    # UTF-8 BOM：Excel 直接双击打开不乱码。
    buffer.write("\ufeff")
    writer = csv.writer(buffer)
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_cell(value) for value in row])
    return buffer.getvalue().encode("utf-8")


def _cell(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)
