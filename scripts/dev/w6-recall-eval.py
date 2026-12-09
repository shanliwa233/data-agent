#!/usr/bin/env python3
"""W6 召回评测：100 题上跑两阶段 Linking，统计选表 / 选列 / 值命中率与置信度分布。

口径：
- 表命中：期望表全部出现在召回结果（严格）；另报平均表召回率；
- 列命中：期望列全部出现在命中的表列集合（别名/派生列已在数据集里剔除）；
- 值命中：带 expected_value 的题，值出现在 `RecallContext.values`；
- 置信度：直接生成 ≥0.75、标注 0.5~0.75、澄清 <0.5，与 P1-12 一致。

当前默认 embedding 未配置 HTTP 端点，脚本会走本地哈希向量（mode=local-hash），
报告必须注明该降级口径，不能当作 bge-m3 的语义召回效果。

用法：
    python scripts/dev/w6-recall-eval.py                 # 全量 100 题
    python scripts/dev/w6-recall-eval.py --limit 10      # 冒烟
    python scripts/dev/w6-recall-eval.py --json docs/eval/w6-recall-baseline.json
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import statistics
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pymysql

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend" / "insightql"))

from app.clients.authz import DataScope  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.db import build_engine, build_sessionmaker  # noqa: E402
from app.core.kms import LocalKms  # noqa: E402
from app.retrieval.embedding import build_embedder  # noqa: E402
from app.retrieval.service import RecallEngine  # noqa: E402
from app.retrieval.vector_store import build_vector_store  # noqa: E402
from app.repositories.semantic import DbSemanticStore  # noqa: E402
from app.services.mdl_seed import ensure_semantic_seed  # noqa: E402
from app.services.semantic_service import SemanticService  # noqa: E402

DATASOURCE = "live_dw"
DW = {
    "host": "127.0.0.1",
    "port": 3307,
    "user": "t2sql_ro",
    "password": "dev_live_dw_ro_pwd",
    "database": "live_dw",
    "charset": "utf8mb4",
}


@dataclass
class Case:
    case_id: str
    question: str
    expected_tables: list[str]
    expected_columns: list[str]
    expected_value: str
    difficulty: str
    scene: str
    recalled_tables: list[str] = field(default_factory=list)
    missing_tables: list[str] = field(default_factory=list)
    missing_columns: list[str] = field(default_factory=list)
    value_hit: bool | None = None
    confidence: float = 0.0
    need_clarify: bool = False
    second_recall: bool = False
    elapsed_ms: int = 0
    table_hit: bool = False
    column_hit: bool = False


def load_cases(path: Path) -> list[Case]:
    cases: list[Case] = []
    with path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            cases.append(
                Case(
                    case_id=row["id"],
                    question=row["question"],
                    expected_tables=[x for x in row["expected_tables"].split(",") if x],
                    expected_columns=[x for x in row["expected_columns"].split(",") if x],
                    expected_value=row.get("expected_value", "").strip(),
                    difficulty=row.get("difficulty", ""),
                    scene=row.get("scene", ""),
                )
            )
    return cases


def visible_tables() -> list[str]:
    conn = pymysql.connect(**DW)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = %s",
                (DW["database"],),
            )
            return sorted(row[0] for row in cur.fetchall())
    finally:
        conn.close()


async def run(cases: list[Case], report_path: Path, markdown_path: Path | None) -> dict[str, Any]:
    settings = get_settings()
    engine = build_engine(settings)
    factory = build_sessionmaker(engine)
    embedder = build_embedder(
        settings.embedding_base_url,
        settings.embedding_model,
        settings.embedding_dim,
        None,
        settings.embedding_secret_ref,
    )
    store = build_vector_store(settings.vector_store, settings.milvus_uri, settings.embedding_dim)

    tables = visible_tables()
    scope = DataScope(
        datasource=DATASOURCE,
        tables=tables,
        row_filter=None,
        deny_columns=[],
        mask_columns={},
        policy_hash="eval0000",
        expires_in=3600,
    )

    try:
        semantic_store = DbSemanticStore(factory)
        await ensure_semantic_seed(factory, SemanticService(semantic_store), semantic_store)
        recall = RecallEngine(
            factory,
            embedder,
            store,
            LocalKms(),
            index_ttl_seconds=settings.recall_index_ttl_seconds,
            direct_threshold=settings.recall_direct_threshold,
            clarify_threshold=settings.recall_clarify_threshold,
        )
        started = time.perf_counter()
        stats = await recall.rebuild(DATASOURCE)
        index_ms = int((time.perf_counter() - started) * 1000)

        for case in cases:
            point = time.perf_counter()
            context = await recall.link(case.question, scope)
            case.elapsed_ms = int((time.perf_counter() - point) * 1000)
            case.recalled_tables = [table.name for table in context.tables]
            case.missing_tables = [
                table for table in case.expected_tables if table not in case.recalled_tables
            ]
            selected = {
                (table.name, column.name) for table in context.tables for column in table.columns
            }
            case.missing_columns = [
                column
                for column in case.expected_columns
                if not any(col == column for _, col in selected)
            ]
            if case.expected_value:
                flat = [value for values in context.values.values() for value in values]
                case.value_hit = any(case.expected_value in value for value in flat)
            case.confidence = context.confidence
            case.need_clarify = context.need_clarify
            case.second_recall = context.second_recall
            case.table_hit = not case.missing_tables
            case.column_hit = not case.missing_columns
    finally:
        await engine.dispose()

    total = len(cases)
    table_hits = sum(1 for c in cases if c.table_hit)
    column_hits = sum(1 for c in cases if c.column_hit)
    precisions = [
        len(set(c.expected_tables) & set(c.recalled_tables)) / max(1, len(c.recalled_tables))
        for c in cases
    ]
    value_cases = [c for c in cases if c.value_hit is not None]
    value_hits = sum(1 for c in value_cases if c.value_hit)
    latencies = sorted(c.elapsed_ms for c in cases)
    report: dict[str, Any] = {
        "mode": embedder.mode,
        "datasource": DATASOURCE,
        "index": {
            "tables": stats.tables,
            "columns": stats.columns,
            "terms": stats.terms,
            "examples": stats.examples,
            "values": stats.values,
            "rebuild_ms": index_ms,
        },
        "total": total,
        "table_hit": table_hits,
        "table_hit_rate": round(table_hits / total, 4) if total else 0.0,
        "column_hit": column_hits,
        "column_hit_rate": round(column_hits / total, 4) if total else 0.0,
        "table_precision_avg": round(statistics.fmean(precisions), 4) if precisions else 0.0,
        "avg_recalled_tables": round(
            statistics.fmean(len(c.recalled_tables) for c in cases), 2
        ) if cases else 0.0,
        "value_total": len(value_cases),
        "value_hit": value_hits,
        "value_hit_rate": round(value_hits / len(value_cases), 4) if value_cases else None,
        "avg_confidence": round(statistics.fmean(c.confidence for c in cases), 4) if cases else 0.0,
        "clarify": sum(1 for c in cases if c.need_clarify),
        "second_recall": sum(1 for c in cases if c.second_recall),
        "latency_ms": {
            "p50": latencies[len(latencies) // 2] if latencies else 0,
            "p95": latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))] if latencies else 0,
        },
        "note": (
            "embedding 为本地哈希向量（local-hash），结论仅代表降级链路；"
            "bge-m3 需配置 EMBEDDING_BASE_URL 后重跑"
            if embedder.mode != "http"
            else "embedding=http，语义向量口径"
        ),
        "failures": [
            {
                "id": c.case_id,
                "question": c.question,
                "missing_tables": c.missing_tables,
                "missing_columns": c.missing_columns,
                "recalled_tables": c.recalled_tables,
                "confidence": c.confidence,
            }
            for c in cases
            if not c.table_hit or not c.column_hit
        ],
        "cases": [asdict(c) for c in cases],
    }

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"mode={report['mode']} 表命中 {table_hits}/{total}={report['table_hit_rate']:.1%} "
        f"列命中 {column_hits}/{total}={report['column_hit_rate']:.1%} "
        f"值命中 {value_hits}/{len(value_cases)} p95={report['latency_ms']['p95']}ms"
    )
    print(f"报告：{report_path}")

    if markdown_path:
        rate = report["value_hit_rate"]
        value_rate_text = "N/A" if rate is None else f"{rate:.1%}"
        lines = [
            "# W6 召回基线报告",
            "",
            f"- 模式：`{report['mode']}`（{report['note']}）",
            f"- 题目：{total}；索引：{stats.tables} 表 / {stats.columns} 列 / "
            f"{stats.terms} 术语 / {stats.examples} 样例 / {stats.values} 值",
            f"- 选表命中率：**{report['table_hit_rate']:.1%}**（{table_hits}/{total}）；"
            f"平均表精确率 {report['table_precision_avg']:.1%}，"
            f"平均召回 {report['avg_recalled_tables']} 张表",
            f"- 选列命中率：**{report['column_hit_rate']:.1%}**（{column_hits}/{total}）",
            f"- 值命中率：{value_rate_text}"
            f"（{value_hits}/{len(value_cases)}）",
            f"- 平均置信度：{report['avg_confidence']:.3f}；澄清 {report['clarify']} 题；"
            f"二次召回 {report['second_recall']} 题",
            f"- 延迟：P50 {report['latency_ms']['p50']}ms / P95 {report['latency_ms']['p95']}ms",
            "",
            "## 未命中题",
            "",
        ]
        if report["failures"]:
            for item in report["failures"]:
                lines.append(
                    f"- `{item['id']}` {item['question']} → 缺表 {item['missing_tables'] or '无'}；"
                    f"缺列 {item['missing_columns'] or '无'}；召回 {item['recalled_tables']}"
                )
        else:
            lines.append("- 无")
        markdown_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"报告：{markdown_path}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", default="docs/eval/w6-recall-set.csv")
    parser.add_argument("--json", default="docs/eval/w6-recall-baseline.json")
    parser.add_argument("--md", default="docs/eval/w6-recall-baseline.md")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    cases = load_cases(REPO_ROOT / args.csv)
    if args.limit:
        cases = cases[: args.limit]
    asyncio.run(
        run(
            cases,
            REPO_ROOT / args.json,
            REPO_ROOT / args.md if args.md else None,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())