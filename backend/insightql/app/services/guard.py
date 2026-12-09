"""Guard 最小集（P0-27）：AST 级只读校验 + 权限注入 + 复核。

覆盖规则（全部走 sqlglot AST，禁止正则「大概看一下」）：

1. 单语句、可解析；只允许 ``SELECT`` / ``WITH``；拒绝 DDL/DML/权限管理/实用语句；
2. 拒绝系统库（`information_schema` / `mysql` / `performance_schema` / `sys` / `pg_catalog`）；
3. 表白名单：物理表必须在召回允许集合内；
4. 列白名单：引用列必须在允许集合内，命中 ``deny_columns`` 直接拒绝；
5. 自动补 ``LIMIT``：缺省取 ``max_rows``，硬上限 10000；
6. ``row_filter`` 以 AST 方式注入 WHERE，注入后再对结果 AST 复核一次白名单/拒绝列。

P0 边界（见 P0 §6）：OR / CTE / 子查询绕过的完整复核属 P1，本阶段 P0 环境只接脱敏副本，
不接生产数据源；本文件不做结果缓存，避免「缓存命中绕过权限」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

import sqlglot
from sqlglot import exp

#: 硬上限：LIMIT 不得超过该值，即使数据源配置了更大的 max_rows。
HARD_LIMIT_ROWS: Final = 10_000

#: 禁止的语句类型：DDL、DML、权限管理、实用语句（按 sqlglot 表达式类登记）。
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

#: 系统库 / 系统 schema：任何物理表落在这些库下一律拒绝。
_SYSTEM_DBS: Final[frozenset[str]] = frozenset(
    {
        "information_schema",
        "mysql",
        "performance_schema",
        "sys",
        "pg_catalog",
        "pg_toast",
    }
)


@dataclass(frozen=True)
class GuardContext:
    """一次校验的权限上下文；由编排器从召回上下文与数据范围快照装配。"""

    allowed_tables: list[str]
    allowed_columns: list[str]
    deny_columns: list[str]
    row_filter: str | None
    max_rows: int

    @property
    def allowed_table_set(self) -> frozenset[str]:
        return frozenset(self.allowed_tables)

    @property
    def allowed_column_set(self) -> frozenset[str]:
        return frozenset(self.allowed_columns)

    @property
    def deny_column_set(self) -> frozenset[str]:
        return frozenset(self.deny_columns)

    @property
    def effective_limit(self) -> int:
        """最终 LIMIT：数据源 max_rows 与硬上限取小，至少为 1。"""
        return max(1, min(int(self.max_rows), HARD_LIMIT_ROWS))


@dataclass(frozen=True)
class GuardResult:
    """校验结论；`rule` 为命中的拒绝规则，通过时为 None。"""

    passed: bool
    rule: str | None
    cleaned_sql: str
    retry_count: int = 0
    tables: list[str] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)


def _cte_aliases(statement: exp.Expression) -> set[str]:
    """收集 WITH 子句里的 CTE 别名；这些不是物理表，不表白名单校验。"""
    aliases: set[str] = set()
    with_clause = statement.args.get("with")
    if isinstance(with_clause, exp.With):
        for cte in with_clause.expressions:
            if isinstance(cte, exp.CTE):
                aliases.add(cte.alias_or_name)
    return aliases


def _physical_tables(statement: exp.Expression) -> list[exp.Table]:
    """返回物理表节点（剔除 CTE 别名）。"""
    aliases = _cte_aliases(statement)
    tables: list[exp.Table] = []
    for node in statement.walk():
        if isinstance(node, exp.Table) and node.name not in aliases:
            tables.append(node)
    return tables


def _referenced_columns(statement: exp.Expression) -> list[exp.Column]:
    """返回列引用节点；`*` 单独由调用方按规则判定。"""
    return [node for node in statement.walk() if isinstance(node, exp.Column)]


def _projection_aliases(statement: exp.Expression) -> set[str]:
    """收集 SELECT 投影里的输出别名；ORDER BY 可引用这些别名，不按来源列白名单校验。"""
    aliases: set[str] = set()
    for select in (n for n in statement.walk() if isinstance(n, exp.Select)):
        for proj in select.expressions:
            if isinstance(proj, exp.Alias):
                aliases.add(proj.alias_or_name)
    return aliases


def _check_tables(statement: exp.Expression, ctx: GuardContext) -> str | None:
    for table in _physical_tables(statement):
        db = (table.db or "").lower()
        if db in _SYSTEM_DBS:
            return "SYSTEM_TABLE"
        if table.name not in ctx.allowed_table_set:
            return "TABLE_NOT_ALLOWED"
    return None


def _check_columns(statement: exp.Expression, ctx: GuardContext) -> str | None:
    aliases = _projection_aliases(statement)
    for column in _referenced_columns(statement):
        name = column.name
        if name in aliases:
            continue
        if name in ctx.deny_column_set:
            return "DENY_COLUMN"
        if name not in ctx.allowed_column_set:
            return "COLUMN_NOT_ALLOWED"
    return None


def _has_star(statement: exp.Expression) -> bool:
    """存在裸星号即拒绝；`COUNT(*)` 里的星号是聚合计数，不属于列通配。"""
    for node in (n for n in statement.walk() if isinstance(n, exp.Star)):
        parent = node.parent
        if isinstance(parent, exp.Count):
            continue
        return True
    return False


def _attach_row_filter(statement: exp.Select, predicate: exp.Expression) -> None:
    """把 row_filter 谓词 AND 进主 WHERE；已有 WHERE 时合并，否则新建。"""
    existing = statement.args.get("where")
    if existing is None:
        statement.set("where", exp.Where(this=predicate))
        return
    existing.set("this", exp.And(this=existing.this, expression=predicate))


def _ensure_limit(statement: exp.Select, limit: int) -> None:
    """最外层补 LIMIT；已有 LIMIT 时取两者更小值，不放大原有限制。"""
    existing = statement.args.get("limit")
    if isinstance(existing, exp.Limit) and existing.expression is not None:
        try:
            current = int(existing.expression.this)
            limit = min(current, limit)
        except (TypeError, ValueError):
            pass
    statement.set("limit", exp.Limit(expression=exp.Literal.number(limit)))


def _outer_select(statement: exp.Expression) -> exp.Select | None:
    """取最外层 SELECT（WITH 包装时取其主查询）。"""
    if isinstance(statement, exp.Select):
        return statement
    if isinstance(statement, exp.With):
        return statement.this if isinstance(statement.this, exp.Select) else None
    return None


def check(sql: str, ctx: GuardContext, dialect: str = "mysql") -> GuardResult:
    """AST 校验 → 注入 row_filter/补 LIMIT → 复核。任一环节失败即拒绝。"""
    trimmed = (sql or "").strip().rstrip(";").strip()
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
    if _has_star(statement):
        return GuardResult(passed=False, rule="STAR_COLUMN", cleaned_sql=trimmed)

    # 注入前的首轮白名单 / 拒绝列校验。
    rule = _check_tables(statement, ctx) or _check_columns(statement, ctx)
    if rule is not None:
        return GuardResult(passed=False, rule=rule, cleaned_sql=trimmed)

    outer = _outer_select(statement)
    if outer is None:
        return GuardResult(passed=False, rule="NON_SELECT", cleaned_sql=trimmed)

    # row_filter AST 注入（P0：单表 field op value / IN；跨表与 org_path 前缀留 P1）。
    if ctx.row_filter and ctx.row_filter.strip():
        try:
            predicate = sqlglot.parse_one(ctx.row_filter.strip(), read=dialect)
        except sqlglot.errors.ParseError:
            return GuardResult(passed=False, rule="ROW_FILTER_INVALID", cleaned_sql=trimmed)
        if predicate is None:
            return GuardResult(passed=False, rule="ROW_FILTER_INVALID", cleaned_sql=trimmed)
        _attach_row_filter(outer, predicate)

    _ensure_limit(outer, ctx.effective_limit)

    # 注入后复核一次：白名单表/列不得在注入环节被绕过。
    rule = _check_tables(statement, ctx) or _check_columns(statement, ctx)
    if rule is not None:
        return GuardResult(passed=False, rule=rule, cleaned_sql=trimmed)

    cleaned = statement.sql(dialect=dialect)
    return GuardResult(
        passed=True,
        rule=None,
        cleaned_sql=cleaned,
        tables=sorted({table.name for table in _physical_tables(statement)}),
        columns=sorted({column.name for column in _referenced_columns(statement)}),
    )
