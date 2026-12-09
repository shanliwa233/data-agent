"""检索文档：把注释、同义词、样例与低基数值拼成可嵌入文本。

文档只含元数据与样例 SQL，不含真实结果集；`payload` 里保留结构化字段，
供 Linking 反查表/列与过滤，不把整份 Schema 塞进向量库。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.retrieval.vector_store import COL_VALUE, EXAMPLE_QA, SCHEMA_DOC
from app.services.recall import SnapshotTable


class TermLike(Protocol):
    """术语行的只读视图；用 property 声明，让 `Sequence[TermRow]` 可直接传入。"""

    @property
    def word(self) -> str: ...

    @property
    def synonyms(self) -> list[str]: ...

    @property
    def target_type(self) -> str: ...

    @property
    def target_ref(self) -> str: ...

    @property
    def status(self) -> int: ...


class MetricLike(Protocol):
    @property
    def code(self) -> str: ...

    @property
    def name(self) -> str: ...

    @property
    def expr(self) -> str: ...

    @property
    def definition(self) -> str: ...

    @property
    def depends_tables(self) -> list[str]: ...


@dataclass(frozen=True)
class DocDraft:
    doc_id: str
    collection: str
    text: str
    payload: dict[str, Any] = field(default_factory=dict)


def _term_index(
    terms: Sequence[TermLike], metrics: Sequence[MetricLike]
) -> tuple[dict[tuple[str, str], list[str]], dict[str, list[str]]]:
    """返回「表.列 / 表」的同义词索引与「表」的指标词索引。"""
    column_synonyms: dict[tuple[str, str], list[str]] = {}
    table_synonyms: dict[str, list[str]] = {}
    metric_tables = {metric.code: metric.depends_tables for metric in metrics}
    for term in terms:
        if term.status != 1:
            continue
        words = [term.word, *[word for word in term.synonyms if word]]
        target = term.target_ref
        if target.startswith("column:"):
            ref = target.split(":", 1)[1]
            table, _, column = ref.partition(".")
            if table and column:
                column_synonyms.setdefault((table, column), []).extend(words)
        elif target.startswith("table:"):
            table_synonyms.setdefault(target.split(":", 1)[1], []).extend(words)
        elif target.startswith("metric:"):
            code = target.split(":", 1)[1]
            for table in metric_tables.get(code, []):
                table_synonyms.setdefault(table, []).extend(words)
    return column_synonyms, table_synonyms


def build_schema_docs(
    datasource_id: int,
    snapshot: dict[str, SnapshotTable],
    terms: Sequence[TermLike],
    metrics: Sequence[MetricLike],
) -> list[DocDraft]:
    """表与列各一条文档：`表名/列名 + 注释 + 同义词 + 业务域`。"""
    column_synonyms, table_synonyms = _term_index(terms, metrics)
    metric_words: dict[str, list[str]] = {}
    for metric in metrics:
        for target_table in metric.depends_tables:
            metric_words.setdefault(target_table, []).extend([metric.code, metric.name])

    docs: list[DocDraft] = []
    for table in snapshot.values():
        synonyms = table_synonyms.get(table.name, [])
        words = metric_words.get(table.name, [])
        table_text = " ".join(
            part
            for part in (
                table.name,
                table.comment or "",
                " ".join(dict.fromkeys(synonyms)),
                " ".join(dict.fromkeys(words)),
            )
            if part
        )
        docs.append(
            DocDraft(
                doc_id=f"table:{table.name}",
                collection=SCHEMA_DOC,
                text=table_text,
                payload={
                    "kind": "table",
                    "datasource_id": datasource_id,
                    "table": table.name,
                    "comment": table.comment or "",
                    "column_count": len(table.columns),
                },
            )
        )
        for column in table.columns:
            synonyms = column_synonyms.get((table.name, column.name), [])
            column_text = " ".join(
                part
                for part in (
                    f"{table.name}.{column.name}",
                    column.name,
                    column.comment or "",
                    table.comment or "",
                    " ".join(dict.fromkeys(synonyms)),
                )
                if part
            )
            docs.append(
                DocDraft(
                    doc_id=f"column:{table.name}.{column.name}",
                    collection=SCHEMA_DOC,
                    text=column_text,
                    payload={
                        "kind": "column",
                        "datasource_id": datasource_id,
                        "table": table.name,
                        "column": column.name,
                        "comment": column.comment or "",
                        "data_type": column.data_type,
                    },
                )
            )
    return docs


def build_example_docs(
    datasource_id: int, samples: list[dict[str, Any]]
) -> list[DocDraft]:
    """样例文档：问句做检索文本，SQL 与涉及表进 payload。"""
    docs: list[DocDraft] = []
    for sample in samples:
        if not sample.get("enabled", True):
            continue
        tables = [str(table) for table in sample.get("tables") or []]
        question = str(sample.get("question", "")).strip()
        if not question:
            continue
        docs.append(
            DocDraft(
                doc_id=f"sample:{sample['id']}",
                collection=EXAMPLE_QA,
                text=" ".join([question, *tables]),
                payload={
                    "kind": "example",
                    "datasource_id": datasource_id,
                    "sample_id": int(sample["id"]),
                    "question": question,
                    "sql": str(sample.get("sql_text", "")),
                    "tables": tables,
                    "difficulty": int(sample.get("difficulty", 1)),
                },
            )
        )
    return docs


def build_value_docs(
    datasource_id: int,
    values: dict[tuple[str, str], list[str]],
    comments: dict[tuple[str, str], str] | None = None,
) -> list[DocDraft]:
    """值文档：一个列值一条，文本带列名与业务注释，便于「华东」这类词命中。

    列注释里常带枚举映射（如 `1 男 2 女`、`self 品牌自播 / talent 达人带货`），
    一并写入检索文本，口语词才能落到真实存储值上。
    """
    docs: list[DocDraft] = []
    for (table, column), column_values in values.items():
        comment = (comments or {}).get((table, column), "")
        for index, value in enumerate(column_values):
            docs.append(
                DocDraft(
                    doc_id=f"value:{table}.{column}:{index}",
                    collection=COL_VALUE,
                    text=f"{column} {value} {comment}".strip(),
                    payload={
                        "kind": "value",
                        "datasource_id": datasource_id,
                        "table": table,
                        "column": column,
                        "value": value,
                    },
                )
            )
    return docs