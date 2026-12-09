"""轻量召回（P0-22）：表注释 + 关键词打分；Milvus 向量召回未就绪，本阶段不接。

硬上限（AGENTS §5）：表 ≤ 8、列 ≤ 30，超限**裁剪**而不是截断字符串。
权限裁剪在进上下文之前完成：`tables` 白名单做减法，`deny_columns` 直接删掉，
不是提示模型「不要用」；上下文必须携带 `row_filter` / `deny_columns` / `policy_hash`。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Final

from app.clients.authz import DataScope

MAX_TABLES: Final = 8
MAX_COLUMNS: Final = 30

_WORD_RE: Final = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]{2,}")


@dataclass(frozen=True)
class SnapshotColumn:
    """元数据快照里的一列，召回打分的最小单位。"""

    name: str
    comment: str | None
    data_type: str


@dataclass(frozen=True)
class SnapshotTable:
    name: str
    comment: str | None
    columns: list[SnapshotColumn] = field(default_factory=list)


@dataclass(frozen=True)
class RecallColumn:
    name: str
    comment: str | None
    data_type: str


@dataclass(frozen=True)
class RecallTable:
    name: str
    comment: str | None
    score: float
    columns: list[RecallColumn]


@dataclass(frozen=True)
class RecallMetric:
    """召回到的指标口径；模型只能引用，不能自造聚合（docs/02 §5.3）。"""

    code: str
    name: str
    expr: str
    definition: str


@dataclass(frozen=True)
class RecallExample:
    """Few-shot 样例：问句与标准 SQL 成对，按涉及表过滤。"""

    question: str
    sql: str
    tables: list[str]
    difficulty: int


@dataclass(frozen=True)
class RecallContext:
    """进入 Prompt 的召回上下文包；不含结果集单元格值。

    除表列外还带指标、样例、枚举值与置信度：
    `confidence >= 0.75` 直接生成，`0.5 ~ 0.75` 生成并标注，`< 0.5` 反问澄清。
    值提示来自低基数列的真实去重值，不是结果集。
    """

    tables: list[RecallTable]
    row_filter: str | None
    deny_columns: list[str]
    mask_columns: dict[str, str]
    policy_hash: str
    metrics: list[RecallMetric] = field(default_factory=list)
    examples: list[RecallExample] = field(default_factory=list)
    values: dict[str, list[str]] = field(default_factory=dict)
    confidence: float = 1.0
    low_confidence: bool = False
    need_clarify: bool = False
    second_recall: bool = False
    modes: dict[str, str] = field(default_factory=dict)
    #: 低置信时给用户的候选理解：[{"id": 表名, "label": 表注释}]，最多 3 个。
    candidates: list[dict[str, str]] = field(default_factory=list)

    @property
    def table_count(self) -> int:
        return len(self.tables)

    @property
    def column_count(self) -> int:
        return sum(len(table.columns) for table in self.tables)

    def schema_brief(self) -> str:
        """拼成给模型的 Schema 文本；列已按权限裁剪，值提示只含候选枚举。"""
        lines: list[str] = []
        for table in self.tables:
            comment = f"（{table.comment}）" if table.comment else ""
            column_names = ", ".join(column.name for column in table.columns)
            lines.append(f"{table.name}{comment}: {column_names}")
        if self.values:
            hints = "；".join(
                f"{column} ∈ {{{', '.join(values)}}}"
                for column, values in self.values.items()
            )
            lines.append(f"候选值（用于过滤，不要臆造）：{hints}")
        return "\n".join(lines)

    def examples_brief(self, limit: int = 5) -> str:
        """Few-shot 文本：只给问句与 SQL，不给执行结果。"""
        if not self.examples:
            return "（暂无样例）"
        return "\n".join(
            f"问：{example.question}\nSQL：{example.sql}"
            for example in self.examples[:limit]
        )

    def metrics_brief(self) -> str:
        if not self.metrics:
            return "（本轮未命中指标，遵循已发布口径）"
        return "\n".join(
            f"- {metric.code}（{metric.name}）: {metric.expr}；口径：{metric.definition}"
            for metric in self.metrics
        )


def _tokens(question: str) -> list[str]:
    return [token.lower() for token in _WORD_RE.findall(question.lower())]


def _hit(text: str | None, token: str) -> bool:
    return text is not None and token in text.lower()


def _table_score(table: SnapshotTable, tokens: list[str]) -> float:
    score = 0.0
    table_name = table.name.lower()
    for token in tokens:
        if token in table_name:
            score += 3.0
        if _hit(table.comment, token):
            score += 2.0
    return score


def _column_score(column: SnapshotColumn, tokens: list[str]) -> float:
    score = 0.0
    name = column.name.lower()
    for token in tokens:
        if token in name:
            score += 1.0
        if _hit(column.comment, token):
            score += 1.5
    return score


def _allowed_tables(scope: DataScope, snapshot: list[SnapshotTable]) -> list[SnapshotTable]:
    """表级白名单：`*` 表示全可见但仍减去 `deny_tables`；否则按名单交集。"""
    if scope.tables == ["*"]:
        deny = set(scope.deny_tables)
        return [table for table in snapshot if table.name not in deny]
    allowed = set(scope.tables)
    return [table for table in snapshot if table.name in allowed]


def recall(
    question: str,
    snapshot: list[SnapshotTable],
    scope: DataScope,
    max_tables: int = MAX_TABLES,
    max_columns: int = MAX_COLUMNS,
) -> RecallContext:
    """打分 → 表裁剪 → 列裁剪 → 权限删除，输出上下文包。"""
    tokens = _tokens(question)
    permitted = _allowed_tables(scope, snapshot)

    scored = sorted(
        permitted,
        key=lambda table: (_table_score(table, tokens), table.name),
        reverse=True,
    )
    top_tables = scored[:max_tables]

    deny = set(scope.deny_columns)
    chosen: list[RecallTable] = []
    remaining_columns = max_columns
    for table in top_tables:
        columns = [
            SnapshotColumn(
                name=column.name, comment=column.comment, data_type=column.data_type
            )
            for column in table.columns
            if column.name not in deny
        ]
        ranked = sorted(
            columns,
            key=lambda column: (_column_score(column, tokens), column.name),
            reverse=True,
        )
        kept = ranked[: max(0, remaining_columns)]
        remaining_columns -= len(kept)
        chosen.append(
            RecallTable(
                name=table.name,
                comment=table.comment,
                score=_table_score(table, tokens),
                columns=[
                    RecallColumn(
                        name=column.name,
                        comment=column.comment,
                        data_type=column.data_type,
                    )
                    for column in kept
                ],
            )
        )
        if remaining_columns <= 0:
            break

    return RecallContext(
        tables=chosen,
        row_filter=scope.row_filter,
        deny_columns=list(scope.deny_columns),
        mask_columns=dict(scope.mask_columns),
        policy_hash=scope.policy_hash,
    )
