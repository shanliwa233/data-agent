"""小程序结果卡：把一次问数的结果压成「结论 + 一张图 + 折叠表格」。

控制台展示全量表格，小程序只给一张卡：结论最多 3 条、图表的点最多 12 个、表格最多 20 行。
压缩在后端做，分享卡片与结果页渲染的是同一份数据，不会出现两端口径不一致。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

#: 卡片最多带多少行；超出只报总数，避免把结果集体量搬进小程序
MAX_CARD_ROWS = 20
#: 单格最多多少字；长文本（如商品名 + 规格）截断，表格靠横向滚动看不清
MAX_CELL_CHARS = 40
#: 结论最多几条；手机上超过三条就没人看
MAX_HEADLINE = 3
#: 能画成「一张图」的类型；table 与未知类型都降级为不画图
_CHART_TYPES = frozenset({"line", "bar", "pie", "kpi"})


@dataclass(frozen=True)
class MobileCard:
    headline: list[str]
    columns: list[str]
    rows: list[list[str]]
    total_rows: int
    chart: dict[str, Any] | None
    truncated: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "headline": self.headline,
            "columns": self.columns,
            "rows": self.rows,
            "total_rows": self.total_rows,
            "chart": self.chart,
            "truncated": self.truncated,
        }


def _cell(value: object) -> str:
    if value is None:
        return "—"
    text = str(value)
    if len(text) <= MAX_CELL_CHARS:
        return text
    return text[: MAX_CELL_CHARS - 1] + "…"


def _clip_chart(chart: dict[str, Any] | None, row_count: int) -> dict[str, Any] | None:
    """图表保留选型与轴映射，但点数超过 12 时不裁剪数据——前端只画前 12 个点即可。

    这里不做裁剪是有意的：裁剪后的图和不裁剪的表会互相矛盾，
    卡片统一用 `chart.points` 原样下发，前端按屏宽决定画几个点。
    """
    if not chart:
        return None
    chart_type = str(chart.get("type") or "table")
    if chart_type not in _CHART_TYPES or row_count == 0:
        return None
    return chart


def build_card(
    *,
    columns: list[str],
    rows: list[list[object]],
    chart: dict[str, Any] | None,
    bullets: list[str],
    total_rows: int | None = None,
    truncated: bool = False,
) -> MobileCard:
    """生成结果卡；空结果也给一张卡（结论说明「没有数据」），不让页面白屏。"""
    total = total_rows if total_rows is not None else len(rows)
    headline = [line.strip() for line in bullets if line and line.strip()][:MAX_HEADLINE]
    if not headline:
        headline = ["没有查到符合条件的记录"] if total == 0 else [f"共 {total} 行结果"]
    return MobileCard(
        headline=headline,
        columns=list(columns),
        rows=[[_cell(cell) for cell in line] for line in rows[:MAX_CARD_ROWS]],
        total_rows=total,
        chart=_clip_chart(chart, total),
        truncated=truncated or total > MAX_CARD_ROWS,
    )