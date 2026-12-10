"""评测比对与抽样：EX 口径、六类错误归因、固定冒烟样本（P2-02 / P2-03）。

EX 口径与 `docs/eval/README.md` 一致：
- 列名归一后按 `expected_columns` 投影，行集合（多重集）逐值比较；
- 数值容差 0.01（四舍五入到分），日期统一 ISO 文本，None 保持 None；
- 列名不一致但行集一致 → 通过并标 `column_mismatch`，不把别名差异当错答；
- 行数不一致 / 值不一致 / 空结果分别归到 `wrong_filter` / `wrong_agg` / `empty`。

样本选择是**确定性**的：同一评测集、同一题号集合，任何时候都选出同一组题，
禁止每次随机重抽（P2 计划 §3.5）。
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from itertools import combinations
from typing import Any

#: 六类错误 + 流水线级失败；与 `eval_case_result.error_type` 注释一致。
ERROR_TYPES: tuple[str, ...] = (
    "none",
    "table_miss",
    "column_miss",
    "syntax",
    "wrong_agg",
    "wrong_filter",
    "empty",
    "pipeline",
)

_TABLE_PATTERN = re.compile(r"\b(?:from|join)\s+([`\w.]+)", re.IGNORECASE)
_AGG_PATTERN = re.compile(r"\b(sum|count|avg|min|max)\s*\(", re.IGNORECASE)


@dataclass(frozen=True)
class CompareOutcome:
    passed: bool
    error_type: str
    column_mismatch: bool
    detail: str


def _norm(value: Any) -> Any:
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


def rows_counter(rows: Iterable[Sequence[Any]]) -> Counter[tuple[Any, ...]]:
    return Counter(tuple(_norm(v) for v in row) for row in rows)


def _project(
    rows: list[list[Any]], columns: list[str], target: list[str]
) -> list[list[Any]] | None:
    index = {name.lower(): i for i, name in enumerate(columns)}
    positions = [index.get(name.lower()) for name in target]
    if any(i is None for i in positions):
        return None
    return [[row[i] for i in positions] for row in rows if len(row) == len(columns)]  # type: ignore[index]


def sql_tables(sql: str) -> set[str]:
    """从 SQL 里取 FROM / JOIN 后的表名，去掉库名前缀与反引号。"""
    tables: set[str] = set()
    for raw in _TABLE_PATTERN.findall(sql or ""):
        name = raw.replace("`", "").split(".")[-1].strip().lower()
        if name:
            tables.add(name)
    return tables


def _expected_tables(tables: Sequence[str]) -> set[str]:
    return {t.split(".")[-1].strip().lower() for t in tables if t.strip()}


def compare_result(
    *,
    question: str,
    gold_sql: str,
    expected_columns: Sequence[str],
    expected_tables: Sequence[str],
    gold_rows: list[list[Any]],
    gold_columns: list[str],
    actual_rows: list[list[Any]],
    actual_columns: list[str],
    pred_sql: str,
    pipeline_status: str = "success",
    pipeline_error: str = "",
) -> CompareOutcome:
    """把一次模型结果与 gold 结果比对，返回是否通过 + 错误类型。"""
    if pipeline_status != "success":
        if pipeline_status == "denied":
            return CompareOutcome(False, "pipeline", False, pipeline_error or "denied")
        return CompareOutcome(False, "pipeline", False, pipeline_error or pipeline_status)

    tables = _expected_tables(expected_tables) or sql_tables(gold_sql)
    pred_tables = sql_tables(pred_sql)
    if tables and pred_tables and not (tables & pred_tables):
        return CompareOutcome(
            False,
            "table_miss",
            False,
            f"表不匹配：期望 {sorted(tables)}，实际 {sorted(pred_tables)}",
        )

    if not actual_rows and gold_rows:
        return CompareOutcome(False, "empty", False, f"空结果，期望 {len(gold_rows)} 行")

    target = [c for c in expected_columns if c] or gold_columns
    gold = _project(gold_rows, gold_columns, target)
    if gold is None:
        target = gold_columns
        gold = gold_rows
    column_mismatch = [c.lower() for c in actual_columns] != [c.lower() for c in gold_columns]

    if len(actual_rows) != len(gold):
        return CompareOutcome(
            False,
            "wrong_filter",
            column_mismatch,
            f"行数不一致：期望 {len(gold)}，实际 {len(actual_rows)}",
        )

    projected = _project(actual_rows, actual_columns, target)
    if projected is not None:
        if rows_counter(projected) == rows_counter(gold):
            return CompareOutcome(True, "none", column_mismatch, "")
        return CompareOutcome(
            False, _value_error_type(pred_sql), column_mismatch, "行数一致但取值不一致"
        )

    # 模型常多带 id/名称等辅助列且别名不同：按列位置枚举同列数组合，找到一组对得上即算通过。
    if len(actual_columns) >= len(target):
        for idxs in combinations(range(len(actual_columns)), len(target)):
            subset = [
                [row[i] for i in idxs] for row in actual_rows if len(row) == len(actual_columns)
            ]
            if rows_counter(subset) == rows_counter(gold):
                return CompareOutcome(True, "none", True, "列名不匹配但按列位置对齐")
    return CompareOutcome(
        False,
        "column_miss",
        True,
        f"列不匹配：期望 {target}，实际 {actual_columns}",
    )


def _value_error_type(pred_sql: str) -> str:
    """行数一致但值错：带聚合函数归 wrong_agg，否则归 wrong_filter。"""
    return "wrong_agg" if _AGG_PATTERN.search(pred_sql or "") else "wrong_filter"


def sample_fingerprint(case_nos: Sequence[str]) -> str:
    """样本指纹：题号排序后 sha256 前 8 位；两批指纹一致才允许直接比 EX 差值。"""
    canonical = ",".join(sorted({str(no).strip() for no in case_nos if str(no).strip()}))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:8]


@dataclass(frozen=True)
class CaseMeta:
    case_no: str
    difficulty: int
    metric: str
    tables: tuple[str, ...]


def select_smoke_cases(cases: Sequence[CaseMeta], size: int = 30) -> list[str]:
    """固定分层抽样：覆盖三档难度、全部主指标与全部可见表，再补齐题量。

    顺序固定（按题号排序后按难度/指标/表轮转），因此同一评测集取到的题号永远一致；
    结果需要固化进 `eval_dataset.sample_case_nos`，后续批次直接读固化列表。
    """
    ordered = sorted(cases, key=lambda c: c.case_no)
    if size <= 0 or len(ordered) <= size:
        return [c.case_no for c in ordered]

    picked: list[str] = []
    picked_set: set[str] = set()

    def take(case: CaseMeta) -> bool:
        if case.case_no in picked_set or len(picked) >= size:
            return False
        picked.append(case.case_no)
        picked_set.add(case.case_no)
        return True

    # 1) 三档难度各至少一题，优先不同指标。
    for difficulty in sorted({c.difficulty for c in ordered}):
        candidates = [c for c in ordered if c.difficulty == difficulty]
        seen_metrics = {c.metric for c in ordered if c.case_no in picked_set}
        candidates.sort(key=lambda c: (c.metric in seen_metrics, c.case_no))
        for case in candidates:
            if take(case):
                break

    # 2) 指标覆盖：每个不同 metric 至少一题。
    for metric in sorted({c.metric for c in ordered if c.metric}):
        if len(picked) >= size:
            break
        for case in ordered:
            if case.metric == metric and take(case):
                break

    # 3) 表覆盖：每张涉及表至少一题。
    all_tables = sorted({t for c in ordered for t in c.tables})
    for table in all_tables:
        if len(picked) >= size:
            break
        for case in ordered:
            if table in case.tables and take(case):
                break

    # 4) 余量按难度轮转补齐，保持三档比例接近全集。
    by_difficulty: dict[int, list[CaseMeta]] = {}
    for case in ordered:
        by_difficulty.setdefault(case.difficulty, []).append(case)
    cursors = {difficulty: 0 for difficulty in by_difficulty}
    while len(picked) < size:
        progressed = False
        for difficulty in sorted(by_difficulty):
            bucket = by_difficulty[difficulty]
            while cursors[difficulty] < len(bucket):
                case = bucket[cursors[difficulty]]
                cursors[difficulty] += 1
                if case.case_no not in picked_set:
                    take(case)
                    progressed = True
                    break
        if not progressed:
            break
    return picked


def coverage(cases: Sequence[CaseMeta]) -> dict[str, Any]:
    """冒烟样本覆盖面自检：指标数、表数、难度分布，供报告与门禁引用。"""
    return {
        "metrics": sorted({c.metric for c in cases if c.metric}),
        "tables": sorted({t for c in cases for t in c.tables}),
        "difficulties": sorted({c.difficulty for c in cases}),
    }
