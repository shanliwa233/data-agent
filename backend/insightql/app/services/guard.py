"""Guard 完整集（P1-21）：AST 级只读校验 + 权限注入 + 注入后复核。

P0 只做了「单条 SELECT + 白名单 + 简单 WHERE 注入」，三处可被绕过，P1 全部在 AST 上封死：

1. **OR 绕过**：`WHERE dt > '2026-01-01' OR 1=1` 与 row_filter 用 AND 合并后，若不加括号
   会被渲染成 `dt > ... OR 1 = 1 AND region = ...`，行级条件被 `OR` 吃掉。现在合并时强制
   给原 WHERE 套 `Paren`，并对 `1=1` / `a=a` / `TRUE` 这类恒真谓词直接拒绝（`TAUTOLOGY_FILTER`）。
2. **CTE / 子查询隔离**：row_filter 只注入最外层时，`WITH x AS (SELECT ... FROM 表)` 与
   `FROM (SELECT ...)` 内的物理表读不到过滤条件。现在对**每个直接读物理表的 SELECT 作用域**
   分别注入，注入后逐作用域复核。
3. **别名遮蔽**：`SELECT phone FROM (SELECT gmv AS phone FROM 表) t` 曾因「投影别名全局跳过」
   放行。现在别名按作用域生效，且投影别名命中 `deny_columns` 一律拒绝（`ALIAS_SHADOW`）。

其余规则：单语句、只允许 SELECT/WITH/集合运算，拒绝 DDL/DML/锁读/系统库、`SELECT *`、
白名单外表与列、`deny_columns`；自动补 `LIMIT`（硬上限 10000）；方言取自数据源，转写后复核。

本文件不做结果缓存，避免「缓存命中绕过权限」。
"""

from __future__ import annotations

import contextlib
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

#: 允许的根节点：SELECT 与 WITH。集合运算单独拒绝（规则 `SET_OPERATION`）。
_ALLOWED_ROOTS: Final[tuple[type[exp.Expression], ...]] = (exp.Select, exp.With)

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


#: 危险函数：读文件、拖库外联、阻塞式探测。生成侧不会产出，命中即视为注入。
_DANGEROUS_FUNCTIONS: Final[frozenset[str]] = frozenset(
    {
        "load_file",
        "load_data",
        "sleep",
        "benchmark",
        "get_lock",
        "release_lock",
        "sys_exec",
        "sys_eval",
        "pg_sleep",
        "pg_read_file",
        "pg_ls_dir",
        "dblink",
        "xp_cmdshell",
        "lo_import",
        "lo_export",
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
    dialect: str = "mysql"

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
    filters_applied: int = 0


# -- 作用域工具 ------------------------------------------------------------


def _cte_aliases(statement: exp.Expression) -> set[str]:
    """收集整条语句里所有 CTE 别名；它们不是物理表，不参与表白名单校验。"""
    return {cte.alias_or_name for cte in statement.find_all(exp.CTE)}


def _physical_tables(statement: exp.Expression, cte_aliases: set[str]) -> list[exp.Table]:
    """返回物理表节点（剔除 CTE 别名）。"""
    return [
        node
        for node in statement.find_all(exp.Table)
        if node.name not in cte_aliases
    ]


def _scope_owner(node: exp.Expression) -> exp.Select | None:
    """取节点所属的 SELECT 作用域（最近的 Select 祖先）。"""
    parent = node.parent
    while parent is not None:
        if isinstance(parent, exp.Select):
            return parent
        parent = parent.parent
    return None


def _scope_tables(select: exp.Select, cte_aliases: set[str]) -> list[exp.Table]:
    """只取本 SELECT 作用域内（FROM / JOIN）直接读取的物理表，不下钻子查询。"""
    nodes: list[exp.Table] = []
    from_clause = select.args.get("from")
    if from_clause is not None:
        nodes.extend(from_clause.find_all(exp.Table))
    for join in select.args.get("joins") or []:
        nodes.extend(join.find_all(exp.Table))
    return [
        node
        for node in nodes
        if node.name not in cte_aliases and _scope_owner(node) is select
    ]


def _scope_aliases(select: exp.Select) -> set[str]:
    """本作用域 SELECT 投影里声明的输出别名（只在 ORDER BY / GROUP BY / HAVING 里可引用）。"""
    aliases: set[str] = set()
    for projection in select.expressions:
        if isinstance(projection, exp.Alias):
            aliases.add(projection.alias_or_name)
    return aliases


def _is_alias_reference(column: exp.Column) -> bool:
    """判断列引用是否指向同作用域的输出别名，而不是物理列。

    三条约束同时满足才算别名引用：无表限定、名字命中本作用域别名、且不在投影表达式内部。
    这样 `SELECT region AS gmv` 里的 `region` 仍按物理列校验，别名不会被当成挡箭牌。
    """
    if column.table:
        return False
    select = _scope_owner(column)
    if select is None or column.name not in _scope_aliases(select):
        return False
    ancestor = column.parent
    while ancestor is not None and ancestor is not select:
        if isinstance(ancestor, (exp.Order, exp.Group, exp.Having)):
            return True
        if isinstance(ancestor, exp.Select):
            break
        ancestor = ancestor.parent
    return False


# -- 规则 ------------------------------------------------------------------


def _check_tables(
    statement: exp.Expression, ctx: GuardContext, cte_aliases: set[str]
) -> str | None:
    for table in _physical_tables(statement, cte_aliases):
        db = (table.db or "").lower()
        if db in _SYSTEM_DBS:
            return "SYSTEM_TABLE"
        if table.name not in ctx.allowed_table_set:
            return "TABLE_NOT_ALLOWED"
    return None


def _check_columns(statement: exp.Expression, ctx: GuardContext) -> str | None:
    for column in statement.find_all(exp.Column):
        if column.name in {"*"}:
            continue
        if _is_alias_reference(column):
            continue
        if column.name in ctx.deny_column_set:
            return "DENY_COLUMN"
        if column.name not in ctx.allowed_column_set:
            return "COLUMN_NOT_ALLOWED"
    return None


def _check_alias_shadow(statement: exp.Expression, ctx: GuardContext) -> str | None:
    """投影别名不得借用拒绝列的名字：`gmv AS phone` 之后外层就能「合法」引用 phone。"""
    for alias in statement.find_all(exp.Alias):
        if alias.alias_or_name in ctx.deny_column_set:
            return "ALIAS_SHADOW"
    return None


def _check_session_variables(statement: exp.Expression) -> str | None:
    """拒绝读取会话/全局变量（`@@version`、`@@datadir`）：问数不需要，探测才需要。"""
    if statement.find(exp.SessionParameter) is not None:
        return "SYSTEM_VARIABLE"
    return None


def _check_functions(statement: exp.Expression) -> str | None:
    """危险函数一律拒绝：读服务器文件、外联、阻塞探测都属于「不是问数」的用法。"""
    for node in statement.find_all(exp.Func):
        name = (
            str(node.this).lower()
            if isinstance(node, exp.Anonymous)
            else str(node.key).lower()
        )
        if name in _DANGEROUS_FUNCTIONS:
            return "DANGEROUS_FUNCTION"
    return None


def _has_star(statement: exp.Expression) -> bool:
    """存在裸星号即拒绝；`COUNT(*)` 里的星号是聚合计数，不属于列通配。"""
    for node in statement.find_all(exp.Star):
        parent = node.parent
        if isinstance(parent, exp.Count):
            continue
        return True
    return False


def _check_tautology(statement: exp.Expression) -> str | None:
    """拒绝恒真谓词：`1=1`、`'a'='a'`、`a=a`、`TRUE`。

    行级条件用 AND 合并后恒真谓词本不致命，但它只出现在两类输入里：模型幻觉式的占位条件，
    和故意构造的注入。二者都不该被执行，直接拦在 AST 上比事后解释便宜。
    """
    for select in statement.find_all(exp.Select):
        where = select.args.get("where")
        if where is None:
            continue
        for node in where.walk():
            if isinstance(node, exp.Boolean) and node.this:
                return "TAUTOLOGY_FILTER"
            if isinstance(node, exp.EQ) and node.left.sql() == node.right.sql():
                return "TAUTOLOGY_FILTER"
    return None


def _qualify_row_filter(
    predicate: exp.Expression, select: exp.Select
) -> exp.Expression:
    """给 row_filter 中未带表名的列补上主表别名，避免 JOIN 时列名歧义。

    数据范围只描述「过滤哪些行」，不绑定表；注入到多表作用域时必须落到主表，
    否则 `WHERE region IN (...)` 在两张表都有 region 时会被数据库判为 ambiguous。
    """
    from_ = select.args.get("from")
    if from_ is None or from_.this is None:
        return predicate
    alias = from_.this.alias_or_name
    if not alias:
        return predicate
    for column in predicate.find_all(exp.Column):
        if not column.table:
            column.set("table", exp.to_identifier(alias))
    return predicate


def _attach_row_filter(select: exp.Select, predicate: exp.Expression) -> None:
    """把 row_filter 谓词 AND 进该作用域的 WHERE；原 WHERE 强制加括号，避免 OR 吃掉条件。"""
    existing = select.args.get("where")
    if existing is None or existing.this is None:
        select.set("where", exp.Where(this=predicate))
        return
    inner = existing.this
    wrapped = inner if isinstance(inner, exp.Paren) else exp.Paren(this=inner)
    existing.set("this", exp.And(this=wrapped, expression=predicate))


def _filter_present(select: exp.Select, predicate_sql: str) -> bool:
    """注入后复核：该作用域 WHERE 顶层必须是 `<row_filter>` 或 `(<原条件>) AND <row_filter>`。

    原本没有 WHERE 的作用域（纯 JOIN 表、CTE 主查询）注入后只有谓词本身，不能强求 AND。
    """
    where = select.args.get("where")
    if where is None:
        return False
    if str(where.this.sql()) == predicate_sql:
        return True
    if not isinstance(where.this, exp.And):
        return False
    return str(where.this.expression.sql()) == predicate_sql


def _ensure_limit(outer: exp.Expression, limit: int) -> None:
    """最外层补 LIMIT；已有 LIMIT 时取两者更小值，不放大原有限制。"""
    existing = outer.args.get("limit")
    if isinstance(existing, exp.Limit) and existing.expression is not None:
        with contextlib.suppress(TypeError, ValueError):
            limit = min(int(existing.expression.this), limit)
    outer.set("limit", exp.Limit(expression=exp.Literal.number(limit)))


def _outer_query(statement: exp.Expression) -> exp.Expression | None:
    """取最外层查询节点：SELECT、WITH 的主查询或集合运算。"""
    if isinstance(statement, (exp.Select, exp.SetOperation)):
        return statement
    if isinstance(statement, exp.With):
        inner = statement.this
        if isinstance(inner, (exp.Select, exp.SetOperation)):
            return inner
    return None


def check(sql: str, ctx: GuardContext, dialect: str | None = None) -> GuardResult:
    """AST 校验 → 逐作用域注入 row_filter / 补 LIMIT → 复核。任一环节失败即拒绝。"""
    read_dialect = dialect or ctx.dialect or "mysql"
    trimmed = (sql or "").strip().rstrip(";").strip()
    if not trimmed:
        return GuardResult(passed=False, rule="EMPTY_SQL", cleaned_sql="")

    try:
        statements = [stmt for stmt in sqlglot.parse(trimmed, read=read_dialect) if stmt]
    except sqlglot.errors.ParseError:
        return GuardResult(passed=False, rule="PARSE_ERROR", cleaned_sql=trimmed)

    if len(statements) > 1:
        return GuardResult(passed=False, rule="MULTI_STATEMENT", cleaned_sql=trimmed)

    statement = statements[0]
    if isinstance(statement, _FORBIDDEN):
        return GuardResult(passed=False, rule="FORBIDDEN_STATEMENT", cleaned_sql=trimmed)
    if statement.find(exp.SetOperation) is not None:
        # UNION / EXCEPT / INTERSECT：两条 SELECT 的权限范围可能不同，合并结果无法用单条
        # row_filter 保证一致，生成侧也不产出它（docs/02 §6.3「必须是单条 SELECT」）。
        return GuardResult(passed=False, rule="SET_OPERATION", cleaned_sql=trimmed)
    if not isinstance(statement, _ALLOWED_ROOTS):
        return GuardResult(passed=False, rule="NON_SELECT", cleaned_sql=trimmed)
    if statement.find(exp.Lock) is not None:
        return GuardResult(passed=False, rule="FORBIDDEN_STATEMENT", cleaned_sql=trimmed)
    if _has_star(statement):
        return GuardResult(passed=False, rule="STAR_COLUMN", cleaned_sql=trimmed)

    cte_aliases = _cte_aliases(statement)

    # 注入前首轮校验：表、列、别名遮蔽、恒真谓词。
    rule = (
        _check_tables(statement, ctx, cte_aliases)
        or _check_alias_shadow(statement, ctx)
        or _check_columns(statement, ctx)
        or _check_functions(statement)
        or _check_session_variables(statement)
        or _check_tautology(statement)
    )
    if rule is not None:
        return GuardResult(passed=False, rule=rule, cleaned_sql=trimmed)

    outer = _outer_query(statement)
    if outer is None:
        return GuardResult(passed=False, rule="NON_SELECT", cleaned_sql=trimmed)

    # row_filter：解析一次，逐作用域复制注入；任何一个直接读物理表的作用域都不能漏。
    predicate_sql: str | None = None
    filters_applied = 0
    applied_filters: list[tuple[exp.Select, str]] = []
    if ctx.row_filter and ctx.row_filter.strip():
        try:
            template = sqlglot.parse_one(ctx.row_filter.strip(), read=read_dialect)
        except sqlglot.errors.ParseError:
            return GuardResult(passed=False, rule="ROW_FILTER_INVALID", cleaned_sql=trimmed)
        if template is None:
            return GuardResult(passed=False, rule="ROW_FILTER_INVALID", cleaned_sql=trimmed)
        predicate_sql = template.sql()
        for select in statement.find_all(exp.Select):
            if _scope_tables(select, cte_aliases):
                qualified = _qualify_row_filter(template.copy(), select)
                _attach_row_filter(select, qualified)
                applied_filters.append((select, qualified.sql()))
                filters_applied += 1
        if filters_applied == 0:
            # 有 row_filter 却找不到可注入的作用域，说明语句结构与预期不一致，宁可拒绝。
            return GuardResult(passed=False, rule="FILTER_NOT_APPLIED", cleaned_sql=trimmed)

    _ensure_limit(outer, ctx.effective_limit)

    # 注入后复核：作用于每个作用域，不只看最外层。
    rule = (
        _check_tables(statement, ctx, cte_aliases)
        or _check_alias_shadow(statement, ctx)
        or _check_columns(statement, ctx)
        or _check_functions(statement)
        or _check_session_variables(statement)
        or _check_tautology(statement)
    )
    if rule is not None:
        return GuardResult(passed=False, rule=rule, cleaned_sql=trimmed)

    if predicate_sql is not None:
        for select, filter_sql in applied_filters:
            if not _filter_present(select, filter_sql):
                return GuardResult(passed=False, rule="FILTER_MISSING", cleaned_sql=trimmed)

    cleaned = statement.sql(dialect=read_dialect)
    return GuardResult(
        passed=True,
        rule=None,
        cleaned_sql=cleaned,
        tables=sorted({table.name for table in _physical_tables(statement, cte_aliases)}),
        columns=sorted(
            {
                column.name
                for column in statement.find_all(exp.Column)
                if column.name != "*"
            }
        ),
        filters_applied=filters_applied,
    )

