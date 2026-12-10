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

import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

SHANGHAI = "Asia/Shanghai"


@dataclass(frozen=True)
class PatrolSnapshot:
    """5 分钟巡检快照：只回答「有没有积压、最老的等了多久」。"""

    pending: int
    lag_seconds: float

    def to_dict(self) -> dict[str, object]:
        return {"pending": self.pending, "lag_seconds": round(self.lag_seconds, 1)}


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


@dataclass(frozen=True)
class DeliveryGap:
    """平台 outbox 条数 vs 认证中心审计库条数：投递链路的两端。"""

    event: str
    outbox: int
    audit: int

    @property
    def diff(self) -> int:
        return self.outbox - self.audit

    def to_dict(self) -> dict[str, object]:
        return {
            "event": self.event,
            "outbox": self.outbox,
            "audit": self.audit,
            "diff": self.diff,
        }


def delivery_gaps(outbox: dict[str, int], audit: dict[str, int]) -> list[DeliveryGap]:
    """全量事件逐一对齐（不只三类）：outbox 有、审计库没有就是丢事件。

    两边键取并集，只在一边出现的事件也会暴露出来（例如审计库多出别的应用的事件，
    或者平台写了但从未投递成功）。
    """
    gaps: list[DeliveryGap] = []
    for event in sorted(set(outbox) | set(audit)):
        gaps.append(DeliveryGap(event, int(outbox.get(event, 0)), int(audit.get(event, 0))))
    return gaps


async def patrol_outbox(session: AsyncSession) -> PatrolSnapshot:
    """积压与延迟巡检：独立于 `/metrics` 抓取节奏，15s 没被 Prometheus 抓也不会漏看。"""
    pending = await _count(
        session,
        "SELECT count(*) FROM t2sql.audit_outbox WHERE status = 'pending'",
        {},
    )
    lag = await session.scalar(
        text(
            "SELECT COALESCE(EXTRACT(EPOCH FROM now() - min(created_at)), 0) "
            "FROM t2sql.audit_outbox WHERE status = 'pending'"
        )
    )
    return PatrolSnapshot(pending=pending, lag_seconds=float(lag or 0.0))


async def outbox_event_counts(
    session: AsyncSession, start: datetime, end: datetime
) -> dict[str, int]:
    """按 event 统计 outbox 实有条数：对账报表的「全量」视角，不只三类可精确对齐的事件。"""
    rows = await session.execute(
        text(
            """
            SELECT payload->>'event' AS event, count(*) AS n
            FROM t2sql.audit_outbox
            WHERE created_at >= :start AND created_at < :end
            GROUP BY 1
            ORDER BY 1
            """
        ),
        {"start": start, "end": end},
    )
    return {str(row.event): int(row.n) for row in rows}


async def save_report(
    session: AsyncSession,
    *,
    day: date,
    scope: str,
    result: ReconcileResult | None = None,
    patrol: PatrolSnapshot | None = None,
    event_counts: dict[str, int] | None = None,
    delivery: list[DeliveryGap] | None = None,
    audit_unavailable: bool = False,
) -> bool:
    """落对账报表；返回是否有差异（差异非 0 即冻结，后续重跑不得把差异改小）。

    唯一键是（day, scope），巡检每 5 分钟更新同一行，不产生噪音数据。
    `delivery` 是投递侧差异（outbox vs 审计库）：审计库不可用时不上报差异，
    否则一次认证中心重启就会把报表冻结成假故障。
    """
    if scope not in {"daily", "patrol"}:
        raise ValueError(f"unknown reconcile scope: {scope}")
    delivery_diff = 0 if audit_unavailable else sum(gap.diff for gap in delivery or [])
    total_diff = (result.total_diff if result is not None else 0) + delivery_diff
    detail: dict[str, object] = result.to_dict() if result is not None else {"day": day.isoformat()}
    if event_counts is not None:
        detail["outbox_by_event"] = event_counts
    if delivery is not None:
        detail["delivery"] = [gap.to_dict() for gap in delivery]
        detail["delivery_diff"] = delivery_diff
        detail["audit_unavailable"] = audit_unavailable
    pending = patrol.pending if patrol is not None else 0
    lag = patrol.lag_seconds if patrol is not None else 0.0
    frozen = total_diff != 0

    await session.execute(
        text(
            """
            INSERT INTO t2sql.audit_reconcile_report
                (day, scope, total_diff, pending, lag_seconds, detail, frozen)
            VALUES
                (:day, :scope, :total_diff, :pending, :lag, CAST(:detail AS jsonb), :frozen)
            ON CONFLICT (day, scope) DO UPDATE SET
                total_diff = CASE
                    WHEN t2sql.audit_reconcile_report.frozen
                    THEN t2sql.audit_reconcile_report.total_diff
                    ELSE EXCLUDED.total_diff
                END,
                pending = EXCLUDED.pending,
                lag_seconds = EXCLUDED.lag_seconds,
                detail = CASE
                    WHEN t2sql.audit_reconcile_report.frozen
                    THEN t2sql.audit_reconcile_report.detail
                    ELSE EXCLUDED.detail
                END,
                frozen = t2sql.audit_reconcile_report.frozen OR EXCLUDED.frozen,
                updated_at = now()
            """
        ),
        {
            "day": day,
            "scope": scope,
            "total_diff": total_diff,
            "pending": pending,
            "lag": lag,
            "detail": json.dumps(detail, ensure_ascii=False),
            "frozen": frozen,
        },
    )
    await session.commit()
    return frozen


async def daily_report_exists(session: AsyncSession, day: date) -> bool:
    """当天是否已跑过全量对账：启动补跑与凌晨定时都靠它做幂等。"""
    value = await session.scalar(
        text(
            "SELECT 1 FROM t2sql.audit_reconcile_report "
            "WHERE day = :day AND scope = 'daily' LIMIT 1"
        ),
        {"day": day},
    )
    return value is not None
