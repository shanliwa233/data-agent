"""审计对账（P2-18）：业务侧应产生条数 vs outbox 实际入库条数。

口径按「能精确对上」的三类事件做逐日对账，其余事件只统计 outbox 条数：

| 事件 | 业务侧来源 | 说明 |
| --- | --- | --- |
| `data.query` | `t2sql.query_log` | 一次提问必写一条审计，不论成功/失败/拒绝 |
| `eval.run.start` | `t2sql.eval_run` | 每批次一条，含手工重跑 |
| `data.export` | `t2sql.export_job`（succeeded） | 失败任务不写审计，故只对成功 |

差异非 0 即说明有事件没落 outbox（业务提交成功但审计漏写），按 P1 处理。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

SHANGHAI = "Asia/Shanghai"


@dataclass(frozen=True)
class ReconcilePair:
    event: str
    expected: int
    actual: int

    @property
    def diff(self) -> int:
        return self.expected - self.actual


@dataclass
class ReconcileResult:
    day: date
    pairs: list[ReconcilePair] = field(default_factory=list)

    @property
    def total_diff(self) -> int:
        return sum(pair.diff for pair in self.pairs)

    @property
    def ok(self) -> bool:
        return self.total_diff == 0

    def to_dict(self) -> dict[str, object]:
        return {
            "day": self.day.isoformat(),
            "ok": self.ok,
            "total_diff": self.total_diff,
            "pairs": [
                {
                    "event": pair.event,
                    "expected": pair.expected,
                    "actual": pair.actual,
                    "diff": pair.diff,
                }
                for pair in self.pairs
            ],
        }


def day_window(day: date) -> tuple[datetime, datetime]:
    """按 Asia/Shanghai 自然日切窗，存库仍是 UTC（红线：存储一律 UTC）。"""
    start = datetime.combine(day, time.min, tzinfo=UTC) - timedelta(hours=8)
    return start, start + timedelta(days=1)


async def _count(session: AsyncSession, sql: str, params: dict[str, object]) -> int:
    value = await session.scalar(text(sql), params)
    return int(value or 0)


async def reconcile_day(session: AsyncSession, day: date) -> ReconcileResult:
    start, end = day_window(day)
    window = {"start": start, "end": end}
    result = ReconcileResult(day=day)

    expected_query = await _count(
        session,
        "SELECT count(*) FROM t2sql.query_log WHERE created_at >= :start AND created_at < :end",
        window,
    )
    actual_query = await _count(
        session,
        """
        SELECT count(*) FROM t2sql.audit_outbox
        WHERE payload->>'event' = 'data.query'
          AND created_at >= :start AND created_at < :end
        """,
        window,
    )
    result.pairs.append(ReconcilePair("data.query", expected_query, actual_query))

    expected_eval = await _count(
        session,
        "SELECT count(*) FROM t2sql.eval_run WHERE started_at >= :start AND started_at < :end",
        window,
    )
    actual_eval = await _count(
        session,
        """
        SELECT count(*) FROM t2sql.audit_outbox
        WHERE payload->>'event' = 'eval.run.start'
          AND created_at >= :start AND created_at < :end
        """,
        window,
    )
    result.pairs.append(ReconcilePair("eval.run.start", expected_eval, actual_eval))

    expected_export = await _count(
        session,
        """
        SELECT count(*) FROM t2sql.export_job
        WHERE status = 'succeeded' AND finished_at >= :start AND finished_at < :end
        """,
        window,
    )
    actual_export = await _count(
        session,
        """
        SELECT count(*) FROM t2sql.audit_outbox
        WHERE payload->>'event' = 'data.export'
          AND created_at >= :start AND created_at < :end
        """,
        window,
    )
    result.pairs.append(ReconcilePair("data.export", expected_export, actual_export))
    return result


def yesterday_shanghai() -> date:
    """按上海时区取昨天：对账任务在凌晨跑，避免抓到未完结的当日。"""
    from zoneinfo import ZoneInfo

    now = datetime.now(ZoneInfo(SHANGHAI))
    return (now - timedelta(days=1)).date()
