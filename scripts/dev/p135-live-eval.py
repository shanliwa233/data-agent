#!/usr/bin/env python3
"""P1-35 真实模型评测：调 `/api/v1/ask` 走完整流水线，与 gold SQL 结果比对 EX。

与 baseline 的区别：baseline 只证明 gold SQL 可执行；本脚本证明「模型生成的 SQL 执行结果」
与人工 gold 一致。EX 口径：行数一致 + 单元格值多重集一致（数值容差 0.01，日期按 ISO 文本），
列名不一致单独记 `column_mismatch`，不直接判失败，避免别名差异掩盖真实错答。

用法：
    python scripts/dev/p135-live-eval.py --token "$TOKEN" --limit 5
    python scripts/dev/p135-live-eval.py --token "$TOKEN" \
        --csv docs/eval/questions-v1.1-120.csv --json docs/eval/p135-live-120.json
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from collections import Counter
from itertools import combinations
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any

import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[2]
DW = dict(
    host="127.0.0.1",
    port=3307,
    user="t2sql_ro",
    password="dev_live_dw_ro_pwd",
    database="live_dw",
    charset="utf8mb4",
)
API = "http://localhost:8080"


@dataclass
class Case:
    case_id: str
    question: str
    gold_sql: str
    expected_columns: list[str]
    difficulty: str
    gold_rows: list[list[Any]] = field(default_factory=list)
    gold_columns: list[str] = field(default_factory=list)
    model_rows: list[list[Any]] = field(default_factory=list)
    model_columns: list[str] = field(default_factory=list)
    model_sql: str = ""
    status: str = ""
    passed: bool = False
    attribution: str = ""
    column_mismatch: bool = False
    elapsed_ms: int = 0
    error: str = ""


def load_cases(path: Path, limit: int | None, ids: set[str] | None) -> list[Case]:
    cases: list[Case] = []
    with path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("enabled", "true").lower() != "true":
                continue
            if ids and row["id"] not in ids:
                continue
            cases.append(
                Case(
                    case_id=row["id"],
                    question=row["question"],
                    gold_sql=row["gold_sql"].strip(),
                    expected_columns=[c for c in row["expected_columns"].split(",") if c],
                    difficulty=row.get("difficulty", ""),
                )
            )
            if limit and len(cases) >= limit:
                break
    return cases


def norm(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    if isinstance(value, float):
        return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, str):
        try:
            return float(Decimal(value.strip()).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        except InvalidOperation:
            return value.strip()
    return value


def rows_counter(rows: list[list[Any]]) -> Counter:
    return Counter(tuple(norm(v) for v in row) for row in rows)


def project_rows(rows: list[list[Any]], columns: list[str], target: list[str]) -> list[list[Any]] | None:
    """按列名把模型结果投影到 gold 列；列名对不上时返回 None，退回按位置比较。"""
    index = {name.lower(): i for i, name in enumerate(columns)}
    target_idx = [index.get(name.lower()) for name in target]
    if any(i is None for i in target_idx):
        return None
    return [[row[i] for i in target_idx] for row in rows if len(row) == len(columns)]


def compare(case: Case) -> tuple[bool, str, bool]:
    target = case.expected_columns or case.gold_columns
    gold = project_rows(case.gold_rows, case.gold_columns, target)
    if gold is None:
        target = case.gold_columns
        gold = case.gold_rows
    if len(case.model_rows) != len(gold):
        return False, f"row_count:{len(case.model_rows)}!={len(gold)}", False
    projected = project_rows(case.model_rows, case.model_columns, target)
    column_mismatch = [c.lower() for c in case.model_columns] != [c.lower() for c in case.gold_columns]
    if projected is not None:
        if rows_counter(projected) == rows_counter(gold):
            return True, "", column_mismatch
        return False, "value_mismatch", column_mismatch
    # 模型常多带 id/名称等辅助列、别名也不同；按列位置枚举同列数的组合，找一组能对上 gold 的。
    if len(case.model_columns) >= len(target):
        for idxs in combinations(range(len(case.model_columns)), len(target)):
            subset = [[row[i] for i in idxs] for row in case.model_rows if len(row) == len(case.model_columns)]
            if rows_counter(subset) == rows_counter(gold):
                return True, "", column_mismatch
    return False, "column_count", column_mismatch


def execute_gold(cases: list[Case]) -> None:
    conn = pymysql.connect(**DW)
    try:
        with conn.cursor() as cur:
            for case in cases:
                cur.execute(case.gold_sql)
                case.gold_columns = [d[0] for d in cur.description]
                case.gold_rows = [[norm(v) for v in r] for r in cur.fetchall()]
    finally:
        conn.close()


def ask(client: httpx.Client, token: str, question: str) -> tuple[str, str, list[list[Any]], list[str], str]:
    headers = {"Authorization": f"Bearer {token}"}
    resp = client.post(
        f"{API}/api/v1/ask",
        headers=headers,
        json={"question": question, "datasource_id": "live_dw"},
        timeout=30,
    )
    resp.raise_for_status()
    query_id = resp.json()["query_id"]
    stream_url = resp.json()["stream_url"]

    done_payload: dict[str, Any] | None = None
    error = ""
    clarify = ""
    with client.stream(
        "GET", f"{API}{stream_url}", headers={**headers, "Accept": "text/event-stream"}, timeout=90
    ) as stream:
        stream.raise_for_status()
        event = ""
        for line in stream.iter_lines():
            if line.startswith("event: "):
                event = line[7:].strip()
            elif line.startswith("data: "):
                try:
                    data = json.loads(line[6:])
                except json.JSONDecodeError:
                    continue
                if event == "done":
                    done_payload = data.get("payload") or {}
                    break
                if event == "error":
                    error = f"{data.get('payload', {}).get('code')}: {data.get('payload', {}).get('message')}"
                    break
                if event == "clarify":
                    clarify = str(data.get("payload", {}).get("missing"))
                    break
    if error:
        return query_id, error, [], [], "error"
    if clarify:
        return query_id, f"clarify:{clarify}", [], [], "clarify"
    if done_payload is None:
        return query_id, "no done event", [], [], "error"
    return (
        query_id,
        "",
        [list(r) for r in done_payload.get("rows", [])],
        list(done_payload.get("columns", [])),
        "done",
    )


def run(cases: list[Case], token: str, delay: float) -> dict[str, Any]:
    execute_gold(cases)
    with httpx.Client() as client:
        for case in cases:
            started = time.perf_counter()
            last_exc: Exception | None = None
            for attempt in range(4):
                try:
                    _, error, rows, columns, status = ask(client, token, case.question)
                    case.model_rows = rows
                    case.model_columns = columns
                    case.status = status
                    case.error = error
                    last_exc = None
                    break
                except httpx.HTTPStatusError as exc:
                    last_exc = exc
                    if exc.response.status_code == 429:
                        time.sleep(5 * (attempt + 1))
                        continue
                    break
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    break
            if last_exc is not None:
                case.status = "error"
                case.error = f"{last_exc.__class__.__name__}: {last_exc}"
            case.elapsed_ms = int((time.perf_counter() - started) * 1000)

            if case.status != "done":
                case.attribution = f"pipeline:{case.status}"
                continue
            passed, attribution, column_mismatch = compare(case)
            if not passed:
                case.attribution = attribution
                case.column_mismatch = column_mismatch
                continue
            case.passed = True
            case.column_mismatch = column_mismatch
            if delay:
                time.sleep(delay)

    passed = sum(1 for c in cases if c.passed)
    ex = round(passed / len(cases), 4) if cases else 0.0
    failures = [
        {
            "case_id": c.case_id,
            "question": c.question,
            "attribution": c.attribution,
            "error": c.error,
            "gold_rows": len(c.gold_rows),
            "model_rows": len(c.model_rows),
            "gold_columns": c.gold_columns,
            "model_columns": c.model_columns,
        }
        for c in cases
        if not c.passed
    ]
    return {
        "mode": "live",
        "total": len(cases),
        "passed": passed,
        "ex": ex,
        "failures": failures,
        "cases": [asdict(c) for c in cases],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", default="docs/eval/questions-v1.1-120.csv")
    parser.add_argument("--json", default="docs/eval/p135-live-120.json")
    parser.add_argument("--token", required=True, help="管理员 Bearer token")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--ids", default="", help="逗号分隔的题号，如 Q001,Q011")
    parser.add_argument("--delay", type=float, default=0.5)
    args = parser.parse_args()

    ids = {x.strip() for x in args.ids.split(",") if x.strip()} or None
    cases = load_cases(ROOT / args.csv, args.limit or None, ids)
    if not cases:
        raise SystemExit("没有可跑的题目")
    report = run(cases, args.token, args.delay)
    print("=" * 72)
    print(f"真实模型跑批：{report['passed']}/{report['total']} 通过，EX={report['ex'] * 100:.1f}%")
    for c in cases:
        mark = "✓" if c.passed else "✗"
        print(f"{c.case_id} {mark} 行数={len(c.model_rows)}/{len(c.gold_rows)} {c.attribution} {c.error}")
    out = ROOT / args.json
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"报告已写入：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())