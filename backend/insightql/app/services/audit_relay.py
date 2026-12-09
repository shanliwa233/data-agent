"""审计 outbox relay：批量投递认证中心，按 `event_id` 幂等，指数退避。

- 与业务同事务落库（仓储层保证），relay 只负责把 pending 事件投出去；
- 投递成功标记 `sent`；失败 `retry+1`，未到退避时间不重投；超过上限转 `dead` 待告警；
- 不在这里补事件、不改载荷，审计 append-only。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.audit_events import AuditEventsClient
from app.core.errors import ApiError
from app.repositories.queries import (
    OutboxRow,
    list_pending_outbox,
    mark_outbox_retry,
    mark_outbox_sent,
)

_BATCH_SIZE: Final = 50
_MAX_RETRY: Final = 6
_BASE_DELAY_S: Final = 30
_MAX_DELAY_S: Final = 3_600


@dataclass(frozen=True)
class RelayStats:
    pending: int
    sent: int
    retried: int
    dead: int


class AuditRelay:
    """后台消费循环的单次执行体；`drain_once` 可被定时任务或测试直接调用。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        client: AuditEventsClient,
        max_retry: int = _MAX_RETRY,
        base_delay_s: int = _BASE_DELAY_S,
        max_delay_s: int = _MAX_DELAY_S,
    ) -> None:
        self._session_factory = session_factory
        self._client = client
        self._max_retry = max_retry
        self._base_delay_s = base_delay_s
        self._max_delay_s = max_delay_s

    def _delay_s(self, retry: int) -> int:
        factor = int(2 ** max(retry, 0))
        return min(self._base_delay_s * factor, self._max_delay_s)

    def _is_due(self, row: OutboxRow, now: datetime) -> bool:
        delay = self._delay_s(row.retry)
        created = row.created_at.astimezone(UTC)
        return (now - created).total_seconds() >= delay

    async def drain_once(self) -> RelayStats:
        """拉一批到期事件投递；整批失败逐条退避，不丢事件。"""
        async with self._session_factory() as session:
            pending = await list_pending_outbox(session, limit=_BATCH_SIZE)
            now = datetime.now(UTC)
            due = [row for row in pending if self._is_due(row, now)]
            if not due:
                return RelayStats(pending=len(pending), sent=0, retried=0, dead=0)

            payloads: list[dict[str, Any]] = [
                {"event_id": row.event_id, **row.payload} for row in due
            ]
            sent = 0
            retried = 0
            dead = 0
            try:
                await self._client.report_batch(payloads)
                for row in due:
                    await mark_outbox_sent(session, row.event_id)
                    sent += 1
            except ApiError:
                for row in due:
                    next_retry = row.retry + 1
                    is_dead = next_retry >= self._max_retry
                    await mark_outbox_retry(session, row.event_id, next_retry, is_dead)
                    if is_dead:
                        dead += 1
                    else:
                        retried += 1
            await session.commit()
            return RelayStats(
                pending=len(pending) - sent, sent=sent, retried=retried, dead=dead
            )
