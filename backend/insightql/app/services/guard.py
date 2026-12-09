"""Guard 最小集（W3 保底）：单语句 + 只允许 SELECT/WITH，拒绝 DDL/DML。

完整拦截矩阵（表列白名单、`deny_columns` AST 复核、`OR`/CTE 绕过、强制 LIMIT、
row_filter AST 注入）属 W4（P0-27），本周不提前写成半成品开关。
AST 校验用 sqlglot，禁止正则「大概看一下」（AGENTS §8）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

import sqlglot
from sqlglot import exp

#: 禁止的语句类型：DDL、DML、权限管理、实用语句（按 sqlglot 实际表达式类登记）。
_FORBIDDEN: Final[tuple[type[exp.Expression], ...]] = (
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.Command,
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Grant,
    exp.Set,
    exp.Use,
    exp.Merge,
)


@dataclass(frozen=True)
class GuardResult:
    """校验结论；`rule` 为命中的拒绝规则，通过时为 None。"""

    passed: bool
    rule: str | None
    cleaned_sql: str
    retry_count: int = 0


def check(sql: str, dialect: str = "mysql") -> GuardResult:
    """解析并判定；解析失败、多语句、非 SELECT/WITH 一律拒绝。"""
    trimmed = sql.strip().rstrip(";").strip()
    if not trimmed:
        return GuardResult(passed=False, rule="EMPTY_SQL", cleaned_sql="")

    try:
        statements = [stmt for stmt in sqlglot.parse(trimmed, read=dialect) if stmt]
    except sqlglot.errors.ParseError:
        return GuardResult(passed=False, rule="PARSE_ERROR", cleaned_sql=trimmed)

    if len(statements) > 1:
        return GuardResult(passed=False, rule="MULTI_STATEMENT", cleaned_sql=trimmed)

    statement = statements[0]
    if isinstance(statement, _FORBIDDEN):
        return GuardResult(passed=False, rule="FORBIDDEN_STATEMENT", cleaned_sql=trimmed)
    if not isinstance(statement, (exp.Select, exp.With)):
        return GuardResult(passed=False, rule="NON_SELECT", cleaned_sql=trimmed)

    return GuardResult(passed=True, rule=None, cleaned_sql=statement.sql(dialect=dialect))
