"""看板与订阅服务（P2-12 / P2-14）。

执行口径与问数完全一致：按**执行主体**取数据范围 → Guard 注入行级条件并补 LIMIT →
只读执行 → 序列化层脱敏。订阅由创建人身份执行（谁的订阅看谁的范围），
管理员也不能替别人放大范围；因此订阅推送里出现的是创建人能看的数据。

重新执行会重跑固化 SQL，而不是复用历史结果：看板必须跟随数据变化。
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.authz import AuthzClient
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.ids import prefixed_event_id
from app.core.kms import LocalKms
from app.repositories import dashboard as repo
from app.repositories import datasources as ds_repo
from app.repositories.eval import insert_audit_event
from app.repositories.queries import resolve_query_ref
from app.services import channels
from app.services.cron import next_run, validate as validate_cron
from app.services.executor import ReadOnlyExecutor
from app.services.scope_runner import run_scoped

logger = logging.getLogger(__name__)

#: 订阅连续失败多少次自动停用；与 `finish_subscription` 的判定保持一致。
MAX_FAILURES = 3


@dataclass
class DashboardRun:
    dashboard_id: int
    name: str
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    duration_ms: int
    policy_hash: str
    sql_text: str
    ran_by: str
    executed_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class DashboardService:
    """看板 CRUD + 执行 + 订阅调度；所有执行都经过 Guard，无旁路。"""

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
        self._loop_task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()

    # ---------------- 查询与变更 ----------------

    async def list_for(self, subject_id: str) -> list[dict[str, Any]]:
        async with self._factory() as session:
            rows = await repo.list_visible(session, subject_id=subject_id)
        return [repo.to_dashboard_out(row) for row in rows]

    async def get_for(self, dashboard_id: int, subject_id: str) -> dict[str, Any]:
        async with self._factory() as session:
            row = await repo.get(session, dashboard_id)
        if row is None:
            raise ApiError(404, "INVALID_ARGUMENT", "看板不存在")
        if not _can_read(row, subject_id):
            raise ApiError(403, "AUTHZ_DENIED", "没有该看板的访问权限")
        return repo.to_dashboard_out(row)

    async def create_from_query(
        self,
        *,
        subject_id: str,
        query_id: str,
        name: str,
        visibility: str,
        chart_type: str | None = None,
        chart_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """从历史查询固化：SQL 与数据源都取查询记录，避免前端回传被改写的 SQL。"""
        # 前端传的是问数页手里的 uuid，历史页传的是数字主键，统一收敛后再查
        ref_kind, ref_key = resolve_query_ref(str(query_id))
        params: dict[str, Any] = {
            "query_id": int(ref_key) if ref_kind == "id" else ref_key
        }
        async with self._factory() as session:
            query = (
                await session.execute(
                    _query_sql(ref_kind), params
                )
            ).mappings().one_or_none()
            if query is None:
                raise ApiError(404, "QUERY_NOT_FOUND", "查询不存在")
            if query["subject_id"] != subject_id:
                raise ApiError(403, "AUTHZ_DENIED", "只能把自己发起的查询保存为看板")
            if not query["sql_text"]:
                raise ApiError(422, "INVALID_ARGUMENT", "该查询没有可固化的 SQL")
            datasource = await ds_repo.get_by_code(session, query["datasource_code"])
            if datasource is None:
                raise ApiError(422, "INVALID_ARGUMENT", "查询所属数据源已不存在")
            row = await repo.create(
                session,
                name=name,
                question=query["question"],
                sql_text=query["sql_text"],
                chart_type=chart_type or "table",
                chart_config=chart_config,
                owner_id=subject_id,
                visibility=visibility,
                datasource_id=datasource.id,
            )
            await insert_audit_event(
                session,
                prefixed_event_id("dashboard-create"),
                {
                    "event": "dashboard.create",
                    "operator": subject_id,
                    "dashboard_id": row["id"],
                    "query_id": query["query_id"],
                    "visibility": visibility,
                    "occurred_at": datetime.now(UTC).isoformat(),
                },
            )
            await session.commit()
        return repo.to_dashboard_out(row)

    async def update(
        self,
        dashboard_id: int,
        *,
        subject_id: str,
        is_admin: bool,
        name: str | None,
        chart_type: str | None,
        chart_config: dict[str, Any] | None,
        visibility: str | None,
    ) -> dict[str, Any]:
        async with self._factory() as session:
            row = await repo.get(session, dashboard_id)
            if row is None:
                raise ApiError(404, "INVALID_ARGUMENT", "看板不存在")
            _require_owner(row, subject_id, is_admin)
            updated = await repo.update(
                session,
                dashboard_id=dashboard_id,
                name=name,
                chart_type=chart_type,
                chart_config=chart_config,
                visibility=visibility,
            )
            await session.commit()
        if updated is None:
            raise ApiError(404, "INVALID_ARGUMENT", "看板不存在")
        return repo.to_dashboard_out(updated)

    async def delete(
        self, dashboard_id: int, *, subject_id: str, is_admin: bool
    ) -> None:
        async with self._factory() as session:
            row = await repo.get(session, dashboard_id)
            if row is None:
                raise ApiError(404, "INVALID_ARGUMENT", "看板不存在")
            _require_owner(row, subject_id, is_admin)
            await repo.delete(session, dashboard_id)
            await insert_audit_event(
                session,
                prefixed_event_id("dashboard-delete"),
                {
                    "event": "dashboard.delete",
                    "operator": subject_id,
                    "dashboard_id": dashboard_id,
                    "occurred_at": datetime.now(UTC).isoformat(),
                },
            )
            await session.commit()

    # ---------------- 执行 ----------------

    async def run(
        self, dashboard_id: int, *, subject_id: str, session: AsyncSession | None = None
    ) -> DashboardRun:
        if session is not None:
            return await self._run_in(session, dashboard_id, subject_id)
        async with self._factory() as own:
            return await self._run_in(own, dashboard_id, subject_id)

    async def _run_in(
        self, session: AsyncSession, dashboard_id: int, subject_id: str
    ) -> DashboardRun:
        row = await repo.get(session, dashboard_id)
        if row is None:
            raise ApiError(404, "INVALID_ARGUMENT", "看板不存在")
        if not _can_read(row, subject_id):
            raise ApiError(403, "AUTHZ_DENIED", "没有该看板的访问权限")
        return await self._execute_sql(
            session,
            datasource_id=int(row["datasource_id"]),
            sql=str(row["sql_text"]),
            name=str(row["name"]),
            subject_id=subject_id,
            dashboard_id=dashboard_id,
        )

    async def _execute_sql(
        self,
        session: AsyncSession,
        *,
        datasource_id: int,
        sql: str,
        name: str,
        subject_id: str,
        dashboard_id: int,
    ) -> DashboardRun:
        scoped = await run_scoped(
            session,
            self._authz,
            self._executor,
            datasource_id=datasource_id,
            sql=sql,
            subject_id=subject_id,
        )
        return DashboardRun(
            dashboard_id=dashboard_id,
            name=name,
            columns=scoped.columns,
            rows=scoped.rows,
            row_count=scoped.row_count,
            truncated=scoped.truncated,
            duration_ms=scoped.duration_ms,
            policy_hash=scoped.policy_hash,
            sql_text=scoped.sql_text,
            ran_by=subject_id,
        )

    # ---------------- 订阅 ----------------

    async def list_subscriptions(
        self, dashboard_id: int, *, subject_id: str, is_admin: bool
    ) -> list[dict[str, Any]]:
        async with self._factory() as session:
            row = await repo.get(session, dashboard_id)
            if row is None:
                raise ApiError(404, "INVALID_ARGUMENT", "看板不存在")
            _require_owner(row, subject_id, is_admin)
            subs = await repo.list_subscriptions(session, dashboard_id)
        return [repo.to_subscription_out(item) for item in subs]

    async def add_subscription(
        self,
        dashboard_id: int,
        *,
        subject_id: str,
        is_admin: bool,
        channel: str,
        target: str,
        cron: str,
        enabled: bool = True,
    ) -> dict[str, Any]:
        error = validate_cron(cron)
        if error:
            raise ApiError(422, "INVALID_ARGUMENT", f"cron 表达式不合法：{error}")
        if channel == "miniapp":
            raise ApiError(
                422,
                "INVALID_ARGUMENT",
                "小程序订阅消息未接入，请改用飞书 / 企微 / 邮件",
            )
        async with self._factory() as session:
            row = await repo.get(session, dashboard_id)
            if row is None:
                raise ApiError(404, "INVALID_ARGUMENT", "看板不存在")
            _require_owner(row, subject_id, is_admin)
            created = await repo.create_subscription(
                session,
                dashboard_id=dashboard_id,
                channel=channel,
                target=target,
                cron=cron,
                enabled=enabled,
                next_run_at=next_run(cron),
                created_by=subject_id,
            )
            await session.commit()
        return repo.to_subscription_out(created)

    async def update_subscription(
        self,
        subscription_id: int,
        *,
        subject_id: str,
        is_admin: bool,
        target: str | None,
        cron: str | None,
        enabled: bool | None,
    ) -> dict[str, Any]:
        next_at = None
        if cron is not None:
            error = validate_cron(cron)
            if error:
                raise ApiError(422, "INVALID_ARGUMENT", f"cron 表达式不合法：{error}")
            next_at = next_run(cron)
        async with self._factory() as session:
            row = await repo.get_subscription(session, subscription_id)
            if row is None:
                raise ApiError(404, "INVALID_ARGUMENT", "订阅不存在")
            if row["created_by"] != subject_id and not is_admin:
                raise ApiError(403, "AUTHZ_DENIED", "只能修改自己的订阅")
            if enabled is True and next_at is None:
                next_at = next_run(str(row["cron"]))
            updated = await repo.update_subscription(
                session,
                subscription_id=subscription_id,
                target=target,
                cron=cron,
                enabled=enabled,
                next_run_at=next_at,
            )
            await session.commit()
        if updated is None:
            raise ApiError(404, "INVALID_ARGUMENT", "订阅不存在")
        return repo.to_subscription_out(updated)

    async def delete_subscription(
        self, subscription_id: int, *, subject_id: str, is_admin: bool
    ) -> None:
        async with self._factory() as session:
            row = await repo.get_subscription(session, subscription_id)
            if row is None:
                raise ApiError(404, "INVALID_ARGUMENT", "订阅不存在")
            if row["created_by"] != subject_id and not is_admin:
                raise ApiError(403, "AUTHZ_DENIED", "只能删除自己的订阅")
            await repo.delete_subscription(session, subscription_id)
            await session.commit()

    async def send_now(
        self, subscription_id: int, *, subject_id: str, is_admin: bool
    ) -> dict[str, Any]:
        """立即发送一次，用于配置验证：真实走执行 + 通道，返回发送结果。"""
        async with self._factory() as session:
            sub = await repo.get_subscription(session, subscription_id)
            if sub is None:
                raise ApiError(404, "INVALID_ARGUMENT", "订阅不存在")
            if sub["created_by"] != subject_id and not is_admin:
                raise ApiError(403, "AUTHZ_DENIED", "只能操作自己的订阅")
        return await self.dispatch(sub)

    async def dispatch(self, sub: dict[str, Any]) -> dict[str, Any]:
        """执行一次并推送；成功推进下次时间，失败计数 +1，连续 3 次自动停用。"""
        creator = str(sub["created_by"])
        run: DashboardRun | None = None
        error_text: str | None = None
        try:
            async with self._factory() as session:
                run = await self._execute_sql(
                    session,
                    datasource_id=int(sub["datasource_id"]),
                    sql=str(sub["sql_text"]),
                    name=str(sub["dashboard_name"]),
                    subject_id=creator,
                    dashboard_id=int(sub["dashboard_id"]),
                )
        except ApiError as exc:
            error_text = exc.message
        except Exception as exc:  # noqa: BLE001 - 通道/DB 异常都记失败，不打断调度
            logger.warning("dashboard run failed", extra={"event": "dashboard.run.error"})
            error_text = exc.__class__.__name__

        result = {"subscription_id": sub["id"], "channel": sub["channel"], "ok": False}
        if run is not None:
            push = await channels.push(
                self._settings,
                channel=str(sub["channel"]),
                target=str(sub["target"]),
                title=f"看板 · {run.name}",
                columns=run.columns,
                rows=run.rows,
                note=f"执行人：{creator}；行级口径：{run.policy_hash}",
            )
            result.update(
                {
                    "ok": push.ok,
                    "dry_run": push.dry_run,
                    "detail": push.detail,
                    "row_count": run.row_count,
                    "policy_hash": run.policy_hash,
                }
            )
            if not push.ok:
                error_text = push.detail
        else:
            result["detail"] = error_text or "执行失败"

        async with self._factory() as session:
            cron = str(sub["cron"])
            succeed = bool(result["ok"])
            await repo.finish_subscription(
                session,
                subscription_id=int(sub["id"]),
                success=succeed,
                next_run_at=next_run(cron),
                error=None if succeed else (error_text or "")[:255],
            )
            await insert_audit_event(
                session,
                prefixed_event_id("dashboard-push"),
                {
                    "event": "dashboard.push",
                    "subject": creator,
                    "dashboard_id": int(sub["dashboard_id"]),
                    "subscription_id": int(sub["id"]),
                    "channel": sub["channel"],
                    "ok": succeed,
                    "rows": (run.row_count if run else 0),
                    "policy_hash": (run.policy_hash if run else None),
                    "occurred_at": datetime.now(UTC).isoformat(),
                },
            )
            await session.commit()
        return result

    async def dispatch_due(self, limit: int | None = None) -> list[dict[str, Any]]:
        batch = limit or self._settings.dashboard_scheduler_batch
        async with self._factory() as session:
            due = await repo.due_subscriptions(session, limit=batch)
            # 行锁在本事务结束即释放：先只推进 next_run_at 占位，状态留给 dispatch 写。
            for item in due:
                await repo.claim_subscription(
                    session,
                    subscription_id=int(item["id"]),
                    next_run_at=next_run(str(item["cron"])),
                )
            await session.commit()
        results = []
        for item in due:
            try:
                results.append(await self.dispatch(item))
            except Exception:  # noqa: BLE001 - 单条失败不阻塞同批其他订阅
                logger.warning("dispatch failed", extra={"event": "dashboard.dispatch.error"})
        return results

    # ---------------- 后台循环 ----------------

    def start(self) -> None:
        if self._loop_task is not None and not self._loop_task.done():
            return
        self._stopping.clear()
        self._loop_task = asyncio.create_task(self._loop(), name="dashboard-scheduler")

    async def stop(self) -> None:
        self._stopping.set()
        task = self._loop_task
        self._loop_task = None
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        await self._executor.dispose_all()

    async def _loop(self) -> None:
        interval = self._settings.dashboard_scheduler_interval
        while not self._stopping.is_set():
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=interval)
                return
            except TimeoutError:
                pass
            try:
                await self.dispatch_due()
            except Exception:  # noqa: BLE001 - 调度循环永不因单轮异常退出
                logger.warning("dashboard scheduler tick failed", extra={"event": "dashboard.tick.error"})


def _can_read(row: dict[str, Any], subject_id: str) -> bool:
    return row["owner_id"] == subject_id or row["visibility"] in ("org", "public")


def _require_owner(row: dict[str, Any], subject_id: str, is_admin: bool) -> None:
    if row["owner_id"] != subject_id and not is_admin:
        raise ApiError(403, "AUTHZ_DENIED", "只有创建人或管理员可以修改该看板")


def _query_sql(ref_kind: str) -> Any:
    """按主键形态取查询记录：`id` 走数字主键，`public_id` 走 uuid 列。"""
    from sqlalchemy import text

    where = (
        "q.id = :query_id"
        if ref_kind == "id"
        else "q.public_id = CAST(:query_id AS uuid)"
    )
    return text(
        f"""
        SELECT q.id AS query_id, q.subject_id, q.question, q.sql_text, d.code AS datasource_code
        FROM t2sql.query_log q
        JOIN t2sql.datasource d ON d.id = q.datasource_id
        WHERE {where}
        """
    )
