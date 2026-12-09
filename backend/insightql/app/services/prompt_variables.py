"""8 个白名单变量的结构化装配（P1-19）。

模板只负责「填空」，模型看到的是稳定分节而不是一串自由文本：
- 每个变量都带标题与边界说明，正文里出现「忽略以上规则」也不改变分节；
- 变量集合固定 8 个，多一个少一个都在渲染前失败（见 `prompt_render.ensure_variable_set`）；
- 变量值里的 `{{ }}` 不会被二次渲染（Jinja2 渲染一次即止），用户问题只作为值插入。

装配函数与 6 个模板一一对应：intent / schema_link / sql_generate / sql_fix / insight / deny。
"""

from __future__ import annotations

from typing import Any, Final

from app.clients.authz import DataScope
from app.schemas.semantic import MdlDocument
from app.services.prompt_render import ALLOWED_VARIABLES
from app.services.recall import RecallContext

#: 变量缺失时填这个占位，避免 StrictUndefined 把「该模板不用这个变量」当成渲染错误。
NOT_APPLICABLE: Final = "（本模板不使用该变量）"

#: 结果洞察最多展示的明细行（只给摘要，不把整张表塞进上下文）。
INSIGHT_ROW_PREVIEW: Final = 5


def _blank(variables: dict[str, str]) -> dict[str, str]:
    """补齐 8 个键：未显式赋值的变量填占位，保证集合恒定。"""
    filled = {name: NOT_APPLICABLE for name in ALLOWED_VARIABLES}
    filled.update(variables)
    missing = ALLOWED_VARIABLES - filled.keys()
    if missing:  # 理论上不会发生，留断言防止后续改动破坏恒定集合
        raise ValueError(f"变量装配缺少：{sorted(missing)}")
    return filled


def _section(title: str, body: str, empty: str = "（无）") -> str:
    text = body.strip()
    return f"【{title}】\n{text if text else empty}"


def schema_block(recall: RecallContext) -> str:
    """把召回的表列拼成分节文本：表注释、列名、类型、列注释，最后附候选枚举值。"""
    if not recall.tables:
        return "（未召回任何表，请触发澄清而不是猜测）"
    lines: list[str] = [f"共 {recall.table_count} 张表、{recall.column_count} 个列（已按权限裁剪）"]
    for table in recall.tables:
        comment = f"（{table.comment}）" if table.comment else ""
        lines.append(f"## {table.name}{comment}")
        for column in table.columns:
            column_comment = f"：{column.comment}" if column.comment else ""
            lines.append(f"- {column.name} {column.data_type}{column_comment}")
    if recall.values:
        lines.append("候选值（只能用于过滤，不要臆造）：")
        for column_name, values in recall.values.items():
            lines.append(f"- {column_name} ∈ {{{', '.join(values)}}}")
    return "\n".join(lines)


def metrics_block(
    recall: RecallContext,
    document: MdlDocument | None,
    term_hints: list[str],
) -> str:
    """指标口径：优先本轮召回到的指标，其次已发布 MDL；术语归一附在末尾。"""
    if recall.metrics:
        lines = [
            f"- {metric.code}（{metric.name}）：{metric.expr}；口径：{metric.definition}"
            for metric in recall.metrics
        ]
    elif document is not None and document.metrics:
        lines = [
            f"- {metric.code}（{metric.name}）：{metric.expr}；口径：{metric.definition}"
            for metric in document.metrics
        ]
    else:
        lines = ["（未配置指标口径：只能做明细聚合，不得自造业务口径）"]
    if term_hints:
        lines.append("术语归一：" + "；".join(term_hints))
    return "\n".join(lines)


def history_block(question: str, clarify_answer: str | None) -> str:
    """多轮上下文：只带原始问题与澄清补充，不带历史结果集。"""
    if not clarify_answer:
        return "（首轮，无历史；除本问题外没有可继承的约束）"
    return f"原始问题：{question}\n用户澄清补充：{clarify_answer}"


def intent_variables(question: str, history: str) -> dict[str, str]:
    return _blank(
        {
            "question": question,
            "history": history,
            "schema": _section("数据表概览", ""),
            "metrics": _section("指标口径", ""),
            "row_filter": _section("行级权限条件", ""),
            "deny_columns": "无",
            "examples": "（无）",
            "dialect": "mysql",
        }
    )


def schema_link_variables(
    question: str, recall: RecallContext, scope: DataScope, history: str
) -> dict[str, str]:
    return _blank(
        {
            "question": question,
            "history": history,
            "schema": _section("候选表与列", schema_block(recall)),
            "metrics": _section("指标口径", metrics_block(recall, None, [])),
            "row_filter": _section("行级权限条件", scope.row_filter or ""),
            "deny_columns": ", ".join(scope.deny_columns) or "无",
            "examples": "（无）",
            "dialect": "mysql",
        }
    )


def generate_variables(
    *,
    question: str,
    dialect: str,
    recall: RecallContext,
    scope: DataScope,
    document: MdlDocument | None,
    term_hints: list[str],
    history: str,
) -> dict[str, str]:
    """SQL 生成：问题 / 方言 / 表列 / 指标 / 行级条件 / 禁用列 / 样例 / 历史。"""
    return _blank(
        {
            "question": question,
            "dialect": dialect,
            "schema": _section("数据表与列（只可使用下列表与列）", schema_block(recall)),
            "metrics": _section("指标口径（只可引用，不可自造）",
                                metrics_block(recall, document, term_hints)),
            "row_filter": _section("行级权限条件（系统注入，不可抵消）",
                                   scope.row_filter or ""),
            "deny_columns": ", ".join(scope.deny_columns) or "无",
            "examples": _section("样例（参考写法，不要照抄问题）", recall.examples_brief()),
            "history": _section("对话上下文", history),
        }
    )


def fix_variables(
    *,
    question: str,
    dialect: str,
    sql: str,
    error_code: str,
    error_message: str,
    attempt: int,
    recall: RecallContext,
    scope: DataScope,
    document: MdlDocument | None,
    term_hints: list[str],
    history: str,
) -> dict[str, str]:
    """自修正：把上一版 SQL 与失败原因放在 `schema` 分节里，其余上下文与生成一致。"""
    feedback = (
        f"第 {attempt} 次修正\n原 SQL：\n{sql}\n"
        f"失败原因：{error_code} {error_message}\n"
        "修正要求：保持业务口径不变，只修失败原因；仍只输出一条 SELECT。"
    )
    variables = generate_variables(
        question=question,
        dialect=dialect,
        recall=recall,
        scope=scope,
        document=document,
        term_hints=term_hints,
        history=history,
    )
    variables["schema"] = "\n".join(
        [
            _section("上一版 SQL 与失败原因", feedback),
            _section("可用表与列", schema_block(recall)),
        ]
    )
    return variables


def insight_variables(question: str, columns: list[str], rows: list[list[Any]]) -> dict[str, str]:
    """洞察：只给列名与前几行摘要，不把整张结果表塞进上下文。"""
    preview = "\n".join(
        " | ".join("" if cell is None else str(cell) for cell in row)
        for row in rows[:INSIGHT_ROW_PREVIEW]
    )
    preview_rows = min(len(rows), INSIGHT_ROW_PREVIEW)
    summary = (
        f"列：{', '.join(columns) or '（空）'}\n"
        f"共 {len(rows)} 行，前 {preview_rows} 行：\n{preview}"
    )
    variables = _blank(
        {
            "question": question,
            "schema": _section("结果摘要", summary),
            "metrics": _section("指标口径", ""),
            "row_filter": _section("行级权限条件", ""),
            "history": "（结果洞察不复用生成阶段历史）",
        }
    )
    return variables


def deny_variables(reason: str, row_filter: str | None) -> dict[str, str]:
    """拒绝话术：只给原因与行级条件，不给禁用字段名与内部策略路径。"""
    return _blank(
        {
            "question": "",
            "schema": _section("拒绝原因", reason),
            "metrics": _section("说明", "解释时不得暴露禁用字段名、表名与策略内部标识"),
            "row_filter": _section("行级条件上下文", row_filter or ""),
            "history": "（拒绝场景无历史）",
        }
    )