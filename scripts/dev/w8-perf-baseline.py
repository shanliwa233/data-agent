"""P1-31 性能基线：从 `query_log.step_ms` 定位 P95 卡在哪一段。

不依赖 OTel：现有 5 个 step 键已经逐段落库（recall / generate / guard / exec / insight），
先按真实样本算 P95 与占比，再决定要不要上 span 采样。

用法：
    cd backend/insightql
    uv run --python 3.12 python ../../scripts/dev/w8-perf-baseline.py --days 7
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from statistics import quantiles

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend" / "insightql"))

from app.core.config import get_settings
from app.core.db import build_engine

STEPS = ("decode", "recall", "generate", "guard", "execute")


def p95(values: list[int]) -> int:
    if not values:
        return 0
    if len(values) < 2:
        return values[0]
    return round(quantiles(values, n=20)[-1])


async def main(days: int) -> int:
    engine = build_engine(get_settings())
    async with engine.connect() as conn:
        rows = (
            (
                await conn.execute(
                    text(
                        """
                    SELECT duration_ms, step_ms, status
                    FROM t2sql.query_log
                    WHERE created_at >= now() - make_interval(days => :days)
                      AND status = 'success'
                      AND duration_ms IS NOT NULL
                    ORDER BY created_at DESC
                    LIMIT 2000
                    """
                    ),
                    {"days": days},
                )
            )
            .mappings()
            .all()
        )
    await engine.dispose()

    if not rows:
        print("窗口内没有 successful 样本，先跑一轮问数再来")
        return 1

    durations = [int(row["duration_ms"]) for row in rows]
    steps = {key: [int((row["step_ms"] or {}).get(key) or 0) for row in rows] for key in STEPS}
    total_p95 = p95(durations)
    step_p95 = {key: p95(values) for key, values in steps.items()}
    ranked = sorted(step_p95.items(), key=lambda item: item[1], reverse=True)

    report = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "window_days": days,
        "samples": len(rows),
        "p50_ms": sorted(durations)[len(durations) // 2],
        "p95_ms": total_p95,
        "p95_budget_ms": 6000,
        "budget_met": total_p95 <= 6000,
        "step_p95_ms": step_p95,
        "bottleneck": ranked[0][0] if ranked else None,
        "bottleneck_share": round(ranked[0][1] / total_p95, 3) if total_p95 and ranked else 0,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))

    out = Path(__file__).resolve().parents[2] / "docs" / "eval" / "w8-perf-baseline.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"报告：{out}")
    return 0 if report["budget_met"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=7)
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.days)))
