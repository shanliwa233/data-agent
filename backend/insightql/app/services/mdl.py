"""MDL 业务校验与版本 diff（P1-01/P1-02）。

三条硬规则，缺一条就等于把口径交还给模型猜测：

1. 指标 `expr` 只能是**聚合表达式片段**——不允许子查询、不允许裸列；
2. 维度、指标依赖、同义词指向、层级都必须落在已声明实体上；
3. diff 以 name/code/word 为键，新增、删除、改动分三态，供发布前确认。

本模块只做纯函数，不碰数据库与 HTTP；错误用 `ValueError` 抛出，由服务层收敛为 422。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final, cast

import sqlglot
from pydantic import BaseModel
from sqlglot import exp
from sqlglot.errors import ParseError

from app.schemas.semantic import (
    MdlDiff,
    MdlDiffEntry,
    MdlDocument,
)

#: 聚合片段里允许出现的 AST 节点：聚合函数 + 四则运算 + 字面量 + 安全函数。
_ALLOWED_NODES: Final[tuple[type[exp.Expression], ...]] = (
    exp.Select,
    exp.Column,
    exp.Identifier,
    exp.Star,
    exp.Distinct,
    exp.Literal,
    exp.Null,
    exp.Boolean,
    exp.Paren,
    exp.Add,
    exp.Sub,
    exp.Mul,
    exp.Div,
    exp.Neg,
    exp.Sum,
    exp.Avg,
    exp.Count,
    exp.Min,
    exp.Max,
    exp.Nullif,
    exp.Coalesce,
    exp.Cast,
    exp.DataType,
)

#: 一个聚合片段至少要命中一个聚合函数，否则是裸列或常量，口径无从谈起。
_AGGREGATES: Final[tuple[type[exp.Expression], ...]] = (
    exp.Sum,
    exp.Avg,
    exp.Count,
    exp.Min,
    exp.Max,
)

_SAMPLE_STATEMENTS: Final[tuple[type[exp.Expression], ...]] = (exp.Select, exp.Union)


def validate_metric_expr(expr: str) -> None:
    """校验指标表达式：单条聚合片段，无 FROM/WHERE/子查询；非法即 `ValueError`。"""
    text = expr.strip()
    if not text:
        raise ValueError("指标表达式不能为空")
    if ";" in text:
        raise ValueError("指标表达式只能是单个片段，不能包含分号")
    try:
        statements = sqlglot.parse(f"SELECT {text}")
    except ParseError as exc:
        raise ValueError(f"指标表达式无法解析：{exc}") from exc
    if len(statements) != 1 or statements[0] is None:
        raise ValueError("指标表达式只能是单个片段")
    select = statements[0]
    if not isinstance(select, exp.Select):
        raise ValueError("指标表达式必须是聚合片段")
    if select.args.get("from") is not None or select.args.get("joins"):
        raise ValueError("指标表达式不能包含 FROM 或 JOIN")
    if select.args.get("where") is not None or select.args.get("group") is not None:
        raise ValueError("指标表达式不能包含 WHERE 或 GROUP BY")

    projections = select.expressions
    if len(projections) != 1:
        raise ValueError("指标表达式只能包含一个投影")

    has_aggregate = False
    for node in select.walk():
        if isinstance(node, _AGGREGATES):
            has_aggregate = True
        if not isinstance(node, _ALLOWED_NODES):
            raise ValueError(f"指标表达式不允许出现 {type(node).__name__}，只能引用聚合函数与字段")
    if not has_aggregate:
        raise ValueError("指标表达式必须包含聚合函数，如 sum(gmv)")


def validate_mdl(doc: MdlDocument) -> None:
    """整份 MDL 的业务校验：引用完整性 + 指标表达式；失败即 `ValueError`。"""
    tables = {entity.table for entity in doc.entities}
    metric_codes = {metric.code for metric in doc.metrics}
    dimension_names = {dimension.name for dimension in doc.dimensions}

    for dimension in doc.dimensions:
        if "." not in dimension.column:
            raise ValueError(f"维度 {dimension.name} 的 column 必须是 表.列 形式")
        table = dimension.column.split(".", 1)[0]
        if table not in tables:
            raise ValueError(f"维度 {dimension.name} 引用了未声明的实体表 {table}")

    for metric in doc.metrics:
        validate_metric_expr(metric.expr)
        unknown = sorted(set(metric.depends_tables) - tables)
        if unknown:
            raise ValueError(f"指标 {metric.code} 依赖了未声明的实体表：{unknown}")

    for hierarchy in doc.hierarchies:
        missing = sorted(set(hierarchy.levels) - dimension_names)
        if missing:
            raise ValueError(f"层级 {hierarchy.name} 引用了未声明的维度：{missing}")

    for synonym in doc.synonyms:
        kind, _, ref = synonym.target.partition(":")
        if kind == "metric" and ref not in metric_codes:
            raise ValueError(f"同义词 {synonym.word} 指向了不存在的指标 {ref}")
        if kind == "table" and ref not in tables:
            raise ValueError(f"同义词 {synonym.word} 指向了未声明的实体表 {ref}")
        if kind == "column":
            table = ref.split(".", 1)[0] if "." in ref else ""
            if table not in tables:
                raise ValueError(f"同义词 {synonym.word} 指向了未声明的实体表 {table or ref}")


def normalize_term(word: str, synonyms: list[str]) -> tuple[str, list[str]]:
    """术语归一：去空白、去空串、去重、去掉与标准词相同的同义词；保持输入顺序。"""
    standard = word.strip()
    if not standard:
        raise ValueError("标准词不能为空")
    normalized: list[str] = []
    seen = {standard.lower()}
    for item in synonyms:
        candidate = item.strip()
        if not candidate:
            continue
        key = candidate.lower()
        if key in seen:
            continue
        seen.add(key)
        normalized.append(candidate)
    return standard, normalized


def _canonical(model: BaseModel) -> dict[str, object]:
    """统一成可比较的字典；列表顺序不影响比较结果。"""
    return cast(dict[str, object], model.model_dump(mode="json"))


def _diff_group(
    before: Sequence[BaseModel],
    after: Sequence[BaseModel],
    key_field: str,
) -> list[MdlDiffEntry]:
    """按 key 比较两组对象，输出 added / removed / changed（含改动字段名）。"""
    before_map = {str(_canonical(item)[key_field]): _canonical(item) for item in before}
    after_map = {str(_canonical(item)[key_field]): _canonical(item) for item in after}
    entries: list[MdlDiffEntry] = []
    for key in sorted(set(before_map) | set(after_map)):
        left = before_map.get(key)
        right = after_map.get(key)
        if left is None and right is not None:
            entries.append(MdlDiffEntry(kind="added", key=key, after=right))
        elif left is not None and right is None:
            entries.append(MdlDiffEntry(kind="removed", key=key, before=left))
        elif left is not None and right is not None and left != right:
            fields = sorted(
                field
                for field in set(left) | set(right)
                if left.get(field) != right.get(field)
            )
            entries.append(
                MdlDiffEntry(kind="changed", key=key, before=left, after=right, fields=fields)
            )
    return entries


def diff_mdl(before: MdlDocument | None, after: MdlDocument) -> MdlDiff:
    """版本 diff：`before` 为空表示首个版本，所有对象都算新增。"""
    if before is None:
        empty = MdlDocument(
            entities=[], dimensions=[], metrics=[], hierarchies=[], synonyms=[]
        )
        before = empty
    return MdlDiff(
        entities=_diff_group(before.entities, after.entities, "name"),
        dimensions=_diff_group(before.dimensions, after.dimensions, "name"),
        metrics=_diff_group(before.metrics, after.metrics, "code"),
        hierarchies=_diff_group(before.hierarchies, after.hierarchies, "name"),
        synonyms=_diff_group(before.synonyms, after.synonyms, "word"),
    )


def changed_metric_codes(diff: MdlDiff) -> list[str]:
    """受影响的指标：新增/删除/改动都会改变可选口径或 SQL 聚合表达式。"""
    return [entry.key for entry in diff.metrics]


def validate_sample_sql(sql: str, declared_tables: set[str]) -> list[str]:
    """样例 SQL 校验：单语句、只读、表在 MDL 已声明；返回错误列表（空表示通过）。"""
    errors: list[str] = []
    text = sql.strip()
    if not text:
        return ["SQL 不能为空"]
    if ";" in text.rstrip(";"):
        return ["样例只允许单条语句"]
    try:
        statements = sqlglot.parse(text, read="mysql")
    except ParseError as exc:
        return [f"SQL 无法解析：{exc}"]
    statement = statements[0] if statements else None
    if statement is None:
        return ["SQL 无法解析"]
    if not isinstance(statement, _SAMPLE_STATEMENTS):
        return ["样例只允许 SELECT 查询"]
    referenced = {
        table.name for table in statement.find_all(exp.Table) if table.name
    }
    undeclared = sorted(referenced - declared_tables)
    if undeclared:
        errors.append(f"引用了未在 MDL 声明的表：{undeclared}")
    return errors