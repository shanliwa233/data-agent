"""P1-29 relay 积压恢复压测：灌 N 条 pending，再按生产批次大小排空。

只写 `t2sql.audit_outbox`，投递用内存桩，不触碰认证中心；结束后按前缀清理探针行。
审计中心侧 `audit_event` 不参与本次压测。

用法：
    cd backend/insightql
    uv run --python 3.12 python ../../scripts/dev/w8-audit-backlog.py --count 10000
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend" / "insightql"))

from app.core.config import get_settings
from app.core.db import build_engine, build_sessionmaker
from app.services.audit_relay import AuditRelay

PREFIX = "w8backlog-"


class StubAuditClient:
    """只计数不投递：压测目标是 outbox 排空速率，不是认证中心吞吐。"""

    def __init__(self) -> None:
        self.batches = 0
        self.events = 0

    async def report_batch(self, payloads: list[dict[str, Any]]) -> None:
        self.batches += 1
        self.events += len(payloads)


async def run(count: int, keep: bool) -> int:
    engine = build_engine(get_settings())
    factory = build_sessionmaker(engine)

    async with factory() as session:
        await session.execute(
            text("DELETE FROM t2sql.audit_outbox WHERE event_id LIKE :p"), {"p": f"{PREFIX}%"}
        )
        payloads = [
            {
                "event_id": f"{PREFIX}{i:06d}",
                "event": "data.query",
                "ts": datetime.now(UTC).isoformat(timespec="seconds"),
                "actor": "sub_probe",
                "trace_id": f"probe-{i}",
                "data": {"subject": "sub_probe", "datasource": "live_dw", "rows_returned": 0},
            }
            for i in range(count)
        ]
        started = time.perf_counter()
        await session.execute(
            text(
                """
                INSERT INTO t2sql.audit_outbox (event_id, payload, status, created_at)
                VALUES (:event_id, CAST(:payload AS jsonb), 'pending', now() - interval '1 hour')
                """
            ),
            [
                {"event_id": item["event_id"], "payload": json.dumps(item, ensure_ascii=False)}
                for item in payloads
            ],
        )
        await session.commit()
        seeded_s = time.perf_counter() - started

    client = StubAuditClient()
    relay = AuditRelay(factory, client)  # type: ignore[arg-type]
    started = time.perf_counter()
    rounds = 0
    sent = 0
    while True:
        stats = await relay.drain_once()
        rounds += 1
        sent += stats.sent
        if stats.pending == 0 and stats.sent == 0:
            break
        if stats.sent == 0 and stats.pending > 0:
            # 退避未到期：等一个 relay 周期再试，避免空转。
            await asyncio.sleep(0.2)
        if rounds > count * 2:  # 防御：批次卡住时不无限循环
            break
    elapsed = time.perf_counter() - started

    async with factory() as session:
        remaining = (
            await session.execute(
                text(
                    "SELECT count(*) FROM t2sql.audit_outbox "
                    "WHERE event_id LIKE :p AND status <> 'sent'"
                ),
                {"p": f"{PREFIX}%"},
            )
        ).scalar_one()
        sent_probe = (
            await session.execute(
                text(
                    "SELECT count(*) FROM t2sql.audit_outbox "
                    "WHERE event_id LIKE :p AND status = 'sent'"
                ),
                {"p": f"{PREFIX}%"},
            )
        ).scalar_one()
        if not keep:
            await session.execute(
                text("DELETE FROM t2sql.audit_outbox WHERE event_id LIKE :p"),
                {"p": f"{PREFIX}%"},
            )
        await session.commit()

    rate = sent_probe / elapsed if elapsed else 0
    report = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "seeded": count,
        "seed_seconds": round(seeded_s, 3),
        "drain_seconds": round(elapsed, 3),
        "rounds": rounds,
        "sent": sent,
        "sent_probe": int(sent_probe),
        "events_per_second": round(rate, 1),
        "remaining_not_sent": int(remaining),
        "batches": client.batches,
        "passed": remaining == 0 and sent_probe >= count,
    }
    out = Path(__file__).resolve().parents[2] / "docs" / "eval" / "w8-audit-backlog.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"报告：{out}")
    await engine.dispose()
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=10_000)
    parser.add_argument("--keep", action="store_true", help="保留探针行用于排查")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run(args.count, args.keep)))
