"""结果洞察与图表选型（P1-22）。

两条硬约束：
1. **结论只陈述能直接算出的事实**：最高 / 最低 / 环比。没有时间对比列就不写「上升下降」，
   没有对比基数（上期为 0 或缺失）就跳过环比，不拿 0 当分母硬算。
2. **图表只是呈现方式**：选型规则失败或数据不满足条件一律回落到 `table`，
   前端渲染失败也必须回落纯表格——洞察与图表都不影响表格返回。

图表选型（docs/02 §1.4 ⑦）：
- 单值（1 行 1 列，或 1 行 2 列）→ `kpi`
- 时间列 + 度量 → `line`
- 维度 + 度量，分类数 2~6 且度量非负 → `pie`
- 其余分类对比 → `bar`；没有可用度量列 → `table`
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final, TypeGuard

MAX_BULLETS: Final = 3

#: 时间列识别：列名或日期样式取值命中即视为时间轴。
_TIME_NAMES: Final[frozenset[str]] = frozenset(
    {
        "dt",
        "stat_date",
        "date",
        "date_key",
        "biz_date",
        "day",
        "week",
        "month",
        "ym",
        "hour",
    }
)

#: 饼图最多分类数：超过 6 类切片不可读，改用柱状图。
_PIE_MAX_SLICES: Final = 6


@dataclass(frozen=True)
class ChartSpec:
    """给前端的图表配置；`type=table` 表示不画图。"""

    type: str
    x: str | None
    y: str | None
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "x": self.x, "y": self.y, "reason": self.reason}


def _is_number(value: Any) -> TypeGuard[int | float | Decimal]:
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


def _numeric_columns(columns: list[str], rows: list[list[object]]) -> list[str]:
    """所有非空取值都是数字的列；用于挑度量。"""
    numeric: list[str] = []
    for index, name in enumerate(columns):
        if name.lower().endswith("_id") or name.lower() == "id":
            continue
        values = [row[index] for row in rows if row[index] is not None]
        if values and all(_is_number(value) for value in values):
            numeric.append(name)
    return numeric


def _time_column(columns: list[str], rows: list[list[object]]) -> str | None:
    """时间列：先看列名，再看首列取值是否像日期（YYYY-MM-DD / YYYYMMDD / YYYY-MM）。"""
    lowered = [name.lower() for name in columns]
    for name in lowered:
        if name in _TIME_NAMES:
            return columns[lowered.index(name)]
    if not columns or not rows:
        return None
    sample = rows[0][0]
    if not isinstance(sample, str):
        return None
    text = sample.strip()
    if len(text) in {7, 8, 10} and text[:4].isdigit():
        return columns[0]
    return None


def choose_chart(columns: list[str], rows: list[list[object]]) -> ChartSpec:
    """按结果形状选图；任何一条规则不满足都回落表格，不硬凑。"""
    if not rows:
        return ChartSpec("table", None, None, "结果为空，不画图")
    if len(rows) == 1 and len(columns) == 1:
        return ChartSpec("kpi", None, columns[0], "单值结果")
    if len(rows) == 1 and len(columns) == 2:
        numeric = _numeric_columns(columns, rows)
        if numeric:
            return ChartSpec("kpi", columns[0], numeric[0], "单行结果，用 KPI 展示")

    numeric = _numeric_columns(columns, rows)
    if not numeric:
        return ChartSpec("table", None, None, "没有可度量的数值列")

    time_column = _time_column(columns, rows)
    if time_column is not None:
        measure = next((name for name in numeric if name != time_column), None)
        if measure is not None and len(rows) >= 2:
            return ChartSpec("line", time_column, measure, "时间序列趋势")

    dimension = next(
        (
            name
            for name in columns
            if name not in numeric and not (name.lower().endswith("_id") or name.lower() == "id")
        ),
        None,
    )
    if dimension is None:
        dimension = next((name for name in columns if name not in numeric), None)
    if dimension is None:
        return ChartSpec("table", None, None, "只有度量列，没有可用于分类的维度")
    measure = next((name for name in numeric if name != dimension), None)
    if measure is None:
        return ChartSpec("table", None, None, "维度和度量无法配对")

    index = columns.index(measure)
    categories = [row[index] for row in rows]
    if (
        2 <= len(rows) <= _PIE_MAX_SLICES
        and all(_is_number(value) and value >= 0 for value in categories)
    ):
        return ChartSpec("pie", dimension, measure, "少量分类的占比")
    return ChartSpec("bar", dimension, measure, "分类对比")


def _format(value: Any) -> str:
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, float):
        if abs(value) >= 100:
            return f"{value:,.0f}"
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)


def _dimension_index(columns: list[str], row: list[object], measure_index: int) -> int | None:
    """挑维度列：优先「非 ID 且非纯数字」的列。

    直接取第一个非度量列会挑到 `anchor_id`，结论就成了「最高：20 的 gmv 为 40,879」——
    手机上这一句就是整个结果页的标题，显示的必须是主播名而不是主键。
    """
    candidates = [index for index in range(len(columns)) if index != measure_index]
    for index in candidates:
        name = columns[index].lower()
        if name == "id" or name.endswith("_id"):
            continue
        if not _is_number(row[index]):
            return index
    return candidates[0] if candidates else None


def _pair(
    columns: list[str], row: list[object], measure: str
) -> tuple[str, Any]:
    """取一行里的「维度值 + 度量值」；没有维度列时用行号占位。"""
    measure_index = columns.index(measure)
    dimension_index = _dimension_index(columns, row, measure_index)
    if dimension_index is None:
        return ("当前值", row[measure_index])
    return (str(row[dimension_index]), row[measure_index])


def summarize(columns: list[str], rows: list[list[object]]) -> list[str]:
    """最多 3 条事实结论：最高 / 最低 / 环比；没依据的结论不写。"""
    if not rows or not columns:
        return ["结果集为空，可放宽时间范围或调整口径后重试。"]

    numeric = _numeric_columns(columns, rows)
    if not numeric:
        headline = [f"本次返回 {len(rows)} 行、{len(columns)} 个字段。"]
        headline.append(f"字段：{', '.join(columns[:6])}")
        return headline[:MAX_BULLETS]

    measure = numeric[0]
    measure_index = columns.index(measure)
    bullets: list[str] = []

    if len(rows) > 1:
        ordered = sorted(
            rows, key=lambda row: (row[measure_index] is None, row[measure_index])
        )
        low_row, high_row = ordered[0], ordered[-1]
        low_label, low_value = _pair(columns, low_row, measure)
        high_label, high_value = _pair(columns, high_row, measure)
        if low_value is not None:
            bullets.append(f"最低：{low_label} 的 {measure} 为 {_format(low_value)}")
        if high_value is not None:
            bullets.append(f"最高：{high_label} 的 {measure} 为 {_format(high_value)}")

        time_column = _time_column(columns, rows)
        if time_column is not None and len(rows) >= 2:
            time_index = columns.index(time_column)
            series = sorted(
                (row for row in rows if row[measure_index] is not None),
                key=lambda row: str(row[time_index]),
            )
            if len(series) >= 2:
                prev = series[-2][measure_index]
                last = series[-1][measure_index]
                if _is_number(prev) and _is_number(last) and prev != 0:
                    delta = (float(last) - float(prev)) / abs(float(prev)) * 100
                    trend = "上升" if delta >= 0 else "下降"
                    bullets.append(
                        f"环比：{series[-1][time_index]} 较 {series[-2][time_index]} "
                        f"{trend} {abs(delta):.1f}%"
                    )
    else:
        label, value = _pair(columns, rows[0], measure)
        bullets.append(f"{label} 的 {measure} 为 {_format(value)}（仅 1 行，无对比）")

    return bullets[:MAX_BULLETS]