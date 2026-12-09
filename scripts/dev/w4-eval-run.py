#!/usr/bin/env python3
"""W4 评测跑批：questions-v0.1.csv 逐题过 Guard + 只读执行，统计 EX 并归因失败题。

两种口径：
- `baseline`（默认，不依赖 LLM）：对 gold_sql 做 Guard 校验后用只读账号执行，
  比对 expected_columns 是否全部返回、结果是否非空；用于验证 Guard / 执行 / 口径基线。
- `live`（需 LLM 与平台在线）：调平台 `/api/v1/ask` 走完整流水线，与 gold 比对；
  本脚本保留入口，LLM 未接入时 live_ex 记为 N/A，不臆造准确率。

EX 口径（docs/01 §3 / docs/02 §7）：列名集合与行数方向一致记通过；失败题必须给出归因类别。

用法：
    python scripts/dev/w4-eval-run.py
    python scripts/dev/w4-eval-run.py --csv docs/eval/questions-v0.1.csv \
        --json docs/eval/w4-eval-baseline.json
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pymysql

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend" / "insightql"))

from app.services.guard import GuardContext, check  # noqa: E402

DW_HOST = "127.0.0.1"
DW_PORT = 3307
DW_USER = "t2sql_ro"
DW_PASSWORD = "dev_live_dw_ro_pwd"
DW_DB = "live_dw"


@dataclass
class EvalCase:
    case_id: str
    question: str
    gold_sql: str
    tables: list[str]
    expected_columns: list[str]
    difficulty: str
    guard_passed: bool = False
    guard_rule: str | None = None
    executed: bool = False
    returned_columns: list[str] = field(default_factory=list)
    row_count: int = 0
    elapsed_ms: int = 0
    passed: bool = False
    attribution: str = ""
    notes: str = ""


def load_cases(csv_path: Path) -> list[EvalCase]:
    cases: list[EvalCase] = []
    with csv_path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("enabled", "true").lower() != "true":
                continue
            cases.append(
                EvalCase(
                    case_id=row["id"],
                    question=row["question"],
                    gold_sql=row["gold_sql"].strip(),
                    tables=[t for t in row["tables"].split(",") if t],
                    expected_columns=[c for c in row["expected_columns"].split(",") if c],
                    difficulty=row.get("difficulty", ""),
                )
            )
    return cases


def fetch_visible_columns(conn: pymysql.Connection) -> dict[str, list[str]]:
    """只读账号可见表的列清单；作为 Guard 列白名单的上界（召回侧会再收敛）。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT table_name, column_name
            FROM information_schema.columns
            WHERE table_schema = %s
            ORDER BY table_name, ordinal_position
            """,
            (DW_DB,),
        )
        rows = cur.fetchall()
    columns: dict[str, list[str]] = {}
    for table, column in rows:
        columns.setdefault(table, []).append(column)
    return columns


def attribute(case: EvalCase) -> str:
    if not case.guard_passed:
        return f"guard:{case.guard_rule or 'BLOCK'}"
    if not case.executed:
        return "executor:执行异常"
    missing = [c for c in case.expected_columns if c not in case.returned_columns]
    if missing:
        return f"semantic:缺列 {','.join(missing)}"
    if case.row_count == 0:
        return "data:结果为空"
    return ""


def run_baseline(cases: list[EvalCase]) -> dict[str, object]:
    conn = pymysql.connect(
        host=DW_HOST, port=DW_PORT, user=DW_USER, password=DW_PASSWORD,
        database=DW_DB, charset="utf8mb4",
    )
    visible = fetch_visible_columns(conn)
    all_columns = sorted({c for cols in visible.values() for c in cols})

    try:
        for case in cases:
            ctx = GuardContext(
                allowed_tables=case.tables,
                allowed_columns=all_columns,
                deny_columns=[],
                row_filter=None,
                max_rows=5000,
            )
            started = time.perf_counter()
            result = check(case.gold_sql, ctx)
            case.guard_passed = result.passed
            case.guard_rule = result.rule

            if not result.passed:
                case.attribution = attribute(case)
                continue

            try:
                with conn.cursor() as cur:
                    cur.execute(result.cleaned_sql)
                    case.returned_columns = [desc[0] for desc in cur.description]
                    case.row_count = cur.rowcount if cur.rowcount and cur.rowcount > 0 else len(cur.fetchall())
                case.executed = True
            except pymysql.MySQLError as exc:
                case.notes = f"执行异常：{exc.__class__.__name__}"
            case.elapsed_ms = int((time.perf_counter() - started) * 1000)
            case.attribution = attribute(case)
            case.passed = (
                case.executed
                and not case.attribution
            )
    finally:
        conn.close()

    passed = sum(1 for c in cases if c.passed)
    ex = round(passed / len(cases), 4) if cases else 0.0
    failures = [
        {"case_id": c.case_id, "question": c.question, "attribution": c.attribution, "notes": c.notes}
        for c in cases
        if not c.passed
    ]
    return {
        "mode": "baseline",
        "total": len(cases),
        "passed": passed,
        "ex": ex,
        "failure_rate": round(1 - ex, 4),
        "failures": failures,
        "cases": [asdict(c) for c in cases],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", default="docs/eval/questions-v0.1.csv")
    parser.add_argument("--json", default="docs/eval/w4-eval-baseline.json")
    parser.add_argument("--live", action="store_true", help="预留：完整流水线口径（需 LLM 在线）")
    args = parser.parse_args()

    cases = load_cases(REPO_ROOT / args.csv)
    report = run_baseline(cases)
    report["live_ex"] = "N/A（LLM 未接入；--live 口径待模型服务上线后补跑）" if args.live else "N/A"

    print("=" * 72)
    print(f"基线跑批：{report['passed']}/{report['total']} 通过，EX={report['ex'] * 100:.1f}%")
    print("-" * 72)
    for case in cases:
        mark = "✓" if case.passed else "✗"
        print(f"{case.case_id} {mark} 行数={case.row_count:<4} 耗时={case.elapsed_ms}ms {case.attribution}")
    print("-" * 72)
    if report["failures"]:
        print("失败归因：")
        for item in report["failures"]:
            print(f"  {item['case_id']} [{item['attribution']}] {item['question']} {item['notes']}")
    else:
        print("失败题：无")

    out_path = REPO_ROOT / args.json
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"报告已写入：{out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
