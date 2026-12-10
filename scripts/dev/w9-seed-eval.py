#!/usr/bin/env python3
"""把 `docs/eval/questions-v1.1-120.csv` 灌成评测集 v1.1（P2-02）。

- 评测集按 `name + version` 幂等：已存在则只补缺失题号，不覆写已有题目；
- 首次灌入即固化 30 题冒烟样本，后续批次直接读 `sample_case_nos`，不随机重抽；
- 只写平台库，不碰数仓与业务数据。

用法（在 backend/insightql 下）：
    .venv\\Scripts\\python.exe ../../scripts/dev/w9-seed-eval.py
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "insightql"))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.db import build_engine  # noqa: E402
from app.services.eval_compare import CaseMeta, select_smoke_cases  # noqa: E402


async def seed(csv_path: Path, name: str, version: str, datasource: str) -> None:
    settings = get_settings()
    engine = build_engine(settings)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            ds = await session.execute(
                text("SELECT id FROM t2sql.datasource WHERE code = :code"),
                {"code": datasource},
            )
            datasource_id = ds.scalar_one_or_none()
            if datasource_id is None:
                raise SystemExit(f"数据源 {datasource} 不存在，先执行 w2-sync-datasource")

            existing = await session.execute(
                text(
                    "SELECT id FROM t2sql.eval_dataset WHERE name = :name AND version = :version"
                ),
                {"name": name, "version": version},
            )
            dataset_id = existing.scalar_one_or_none()
            if dataset_id is None:
                inserted = await session.execute(
                    text(
                        """
                        INSERT INTO t2sql.eval_dataset
                            (name, version, datasource_id, kind, description, sample_size, created_by)
                        VALUES
                            (:name, :version, :datasource_id, 'private',
                             '直播电商私有评测集；金标 SQL 与口径见 docs/eval', 30, 'system')
                        RETURNING id
                        """
                    ),
                    {"name": name, "version": version, "datasource_id": datasource_id},
                )
                dataset_id = int(inserted.scalar_one())
                print(f"新建评测集 {name} {version} → id={dataset_id}")
            else:
                print(f"评测集已存在 id={dataset_id}，只补缺失题号")

            rows = list(csv.DictReader(csv_path.open(encoding="utf-8")))
            enabled_rows = [r for r in rows if r.get("enabled", "true").lower() == "true"]
            added = 0
            for row in enabled_rows:
                result = await session.execute(
                    text(
                        """
                        INSERT INTO t2sql.eval_case (
                            dataset_id, case_no, question, gold_sql, tables, metric,
                            difficulty, expected_columns, enabled
                        ) VALUES (
                            :dataset_id, :case_no, :question, :gold_sql, :tables, :metric,
                            :difficulty, :expected_columns, true
                        )
                        ON CONFLICT (dataset_id, case_no) DO NOTHING
                        """
                    ),
                    {
                        "dataset_id": dataset_id,
                        "case_no": row["id"],
                        "question": row["question"],
                        "gold_sql": row["gold_sql"].strip(),
                        "tables": [t.strip() for t in row["tables"].split(",") if t.strip()],
                        "metric": row.get("metric") or None,
                        "difficulty": int(row.get("difficulty") or 1),
                        "expected_columns": [
                            c.strip() for c in row.get("expected_columns", "").split(",") if c.strip()
                        ],
                    },
                )
                added += max(result.rowcount or 0, 0)
            await session.flush()

            frozen = await session.execute(
                text("SELECT sample_case_nos FROM t2sql.eval_dataset WHERE id = :id"),
                {"id": dataset_id},
            )
            current = list(frozen.scalar_one() or [])
            if not current:
                metas = [
                    CaseMeta(
                        case_no=row["id"],
                        difficulty=int(row.get("difficulty") or 1),
                        metric=row.get("metric") or "",
                        tables=tuple(t.strip() for t in row["tables"].split(",") if t.strip()),
                    )
                    for row in enabled_rows
                ]
                sample = select_smoke_cases(metas, 30)
                await session.execute(
                    text(
                        "UPDATE t2sql.eval_dataset SET sample_case_nos = :nos WHERE id = :id"
                    ),
                    {"nos": sample, "id": dataset_id},
                )
                print(f"固化 {len(sample)} 题冒烟样本：{','.join(sample)}")

            await session.commit()
            count = await session.execute(
                text("SELECT count(*) FROM t2sql.eval_case WHERE dataset_id = :id"),
                {"id": dataset_id},
            )
            print(f"完成：新增 {added} 题，当前共 {count.scalar_one()} 题")
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", default="docs/eval/questions-v1.1-120.csv")
    parser.add_argument("--name", default="电商私有集")
    parser.add_argument("--version", default="v1.1")
    parser.add_argument("--datasource", default="live_dw")
    args = parser.parse_args()
    asyncio.run(seed(ROOT / args.csv, args.name, args.version, args.datasource))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
