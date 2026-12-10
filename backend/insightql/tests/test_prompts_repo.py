"""Prompt 仓储 SQL 形态：`GROUP BY` 与 `ORDER BY` 必须对齐。

PG 对 `ORDER BY` 里出现的列有硬约束：要么在 `GROUP BY` 里，要么被聚合。
不满足时抛 `GroupingError`，被统一异常处理器收敛成 503，前端只看得到
「服务暂不可用」，排查成本极高（W12 `/api/v1/prompts/templates` 事故）。
"""

from __future__ import annotations

import re
from typing import Any

from app.repositories import prompts as prompt_repo

_AGGREGATES = ("min(", "max(", "count(", "sum(", "avg(")


class _EmptyResult:
    def fetchall(self) -> list[Any]:
        return []


class _RecordingSession:
    """只记录 SQL 文本，不连库；本用例校验的是语句形态而非数据。"""

    def __init__(self) -> None:
        self.sql = ""

    async def execute(self, statement: Any) -> _EmptyResult:
        self.sql = re.sub(r"\s+", " ", str(statement)).strip().lower()
        return _EmptyResult()


def _split_top_level(clause: str) -> list[str]:
    """按顶层逗号切分，`max(case when ... end)` 里的逗号不算分隔符。"""
    parts: list[str] = []
    depth = 0
    buffer = ""
    for char in clause:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append(buffer.strip())
            buffer = ""
            continue
        buffer += char
    if buffer.strip():
        parts.append(buffer.strip())
    return parts


def _group_by_and_order_by(sql: str) -> tuple[list[str], list[str]]:
    group_match = re.search(r"group by (.+?) order by (.+)$", sql)
    assert group_match, f"未找到 GROUP BY / ORDER BY：{sql}"
    return _split_top_level(group_match.group(1)), _split_top_level(group_match.group(2))


async def test_list_templates_orders_by_grouped_or_aggregated_column() -> None:
    session = _RecordingSession()
    assert await prompt_repo.list_templates(session) == []  # type: ignore[arg-type]

    grouped, ordered = _group_by_and_order_by(session.sql)
    for expr in ordered:
        assert expr in grouped or expr.startswith(_AGGREGATES), (
            f"ORDER BY 表达式 `{expr}` 既不在 GROUP BY 里也没被聚合，"
            f"PG 会抛 GroupingError 并最终表现为 503"
        )