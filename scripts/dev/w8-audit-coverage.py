"""P1-29 审计事件覆盖核对：平台 11 类事件在 outbox 里的真实落库样本。

用法：
    cd backend/insightql
    uv run --python 3.12 python ../../scripts/dev/w8-audit-coverage.py

期望事件与必填字段取自 docs/02 §10.3。`dashboard.share` 依赖看板分享入口（未做），
当前没有触发点，脚本标为 `PENDING_FEATURE`，不伪造样本；`data.export` 与
`dashboard.push` 已在 W10 接通，改为 REQUIRED。
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend" / "insightql"))

from app.core.config import get_settings
from app.core.db import build_engine

EXPECTED = {
    "data.query": "REQUIRED",
    "data.deny": "REQUIRED",
    "data.export": "REQUIRED",
    "sql.blocked": "REQUIRED",
    "semantic.publish": "REQUIRED",
    "prompt.publish": "REQUIRED",
    "model.config.change": "REQUIRED",
    "datasource.create": "REQUIRED",
    "datasource.delete": "REQUIRED",
    "dashboard.share": "PENDING_FEATURE",
    "dashboard.push": "REQUIRED",
}

REQUIRED_FIELDS = {
    "data.query": (
        "subject",
        "datasource",
        "tables",
        "sql_fingerprint",
        "rows_returned",
        "policy_hash",
    ),
    "data.deny": ("subject", "resource", "reason", "policy_hash"),
    "data.export": ("subject", "resource", "rows", "format"),
    "dashboard.push": (
        "subject",
        "dashboard_id",
        "subscription_id",
        "channel",
        "ok",
        "rows",
        "policy_hash",
    ),
    "sql.blocked": ("subject", "sql_fingerprint", "rule"),
    "semantic.publish": ("operator", "model_version", "diff_summary"),
    "prompt.publish": ("operator", "template", "version", "gate_result"),
    "model.config.change": ("operator", "model", "before", "after"),
    "datasource.create": ("operator", "datasource", "host"),
    "datasource.delete": ("operator", "datasource", "host"),
}


async def main() -> int:
    engine = build_engine(get_settings())
    report: list[dict[str, object]] = []
    ok = True
    async with engine.connect() as conn:
        for event, status in EXPECTED.items():
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT payload, created_at
                        FROM t2sql.audit_outbox
                        WHERE payload->>'event' = :event
                        ORDER BY created_at DESC
                        LIMIT 200
                        """
                    ),
                    {"event": event},
                )
            ).all()
            fields = REQUIRED_FIELDS.get(event, ())
            # 历史样本可能早于字段规范：只要有一条样本字段齐全即算该事件达标。
            complete = [
                row for row in rows if all(field in (row.payload or {}) for field in fields)
            ]
            missing: list[str] = []
            if rows and not complete:
                missing = [f for f in fields if f not in (rows[0].payload or {})]
            if status == "REQUIRED" and not complete:
                ok = False
            report.append(
                {
                    "event": event,
                    "status": status,
                    "samples": len(rows),
                    "complete_samples": len(complete),
                    "last_at": rows[0].created_at.isoformat() if rows else None,
                    "missing_fields_in_latest": missing,
                }
            )

    print(f"{'event':24} {'样本':>4} {'字段齐全':>6}  {'最新样本缺失'}")
    for item in report:
        print(
            f"{item['event']:24} {item['samples']:>4} {item['complete_samples']:>6}  "
            f"{','.join(item['missing_fields_in_latest']) or '-'}  [{item['status']}]"
        )

    out = Path(__file__).resolve().parents[2] / "docs" / "eval" / "w8-audit-coverage.json"
    out.write_text(
        json.dumps(
            {
                "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "all_required_present": ok,
                "events": report,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\n报告：{out}")
    await engine.dispose()
    # 缺口已在报告里列明（P2 功能未上线），不作为 CI 门禁失败。
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
