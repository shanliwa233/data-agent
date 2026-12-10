"""召回引擎：建库、两阶段 Linking、Few-shot 与值检索的唯一入口。

口径（docs/02 §5）：
- 选表 Top 8、每表选列 Top 12、总列数 ≤ 30；超限裁剪，不截字符串；
- 置信度 `>= 0.75` 直接生成，`0.5 ~ 0.75` 标注，`< 0.5` 反问澄清；
- 低置信先做二次召回（术语全量展开 + 关键词兜底），二次仍低才澄清；
- 权限在打分前生效：不可见表不进候选，`deny_columns` 不进列集合。

索引在进程内按数据源缓存，TTL 默认 30 分钟；`rebuild()` 是全量重建入口，
写指标版本与数据源，便于回答「这一轮召回用的是哪版索引」。
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final

from anyio import to_thread
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients import mysql_meta
from app.clients.authz import DataScope
from app.core.errors import ApiError
from app.core.kms import LocalKms
from app.repositories import datasources as ds_repo
from app.repositories import semantic as semantic_repo
from app.repositories.datasources import DatasourceRow
from app.repositories.semantic import TermRow
from app.retrieval.documents import (
    DocDraft,
    build_example_docs,
    build_schema_docs,
    build_value_docs,
)
from app.retrieval.embedding import Embedder, HashEmbedder
from app.retrieval.vector_store import (
    COL_VALUE,
    EXAMPLE_QA,
    SCHEMA_DOC,
    SearchHit,
    VectorDoc,
    VectorStore,
)
from app.schemas.semantic import MdlDocument, MdlMetric
from app.services.recall import (
    RecallColumn,
    RecallContext,
    RecallExample,
    RecallMetric,
    RecallTable,
    SnapshotColumn,
    SnapshotTable,
)

logger = logging.getLogger(__name__)

MAX_TABLES: Final = 8
#: 列预算：W12 从 30/12 提到 40/14。原预算下三表 Join 摊到每表只有 10 列，
#: `gmv`、`refund_amount`、`anchor_name` 这类「问题里没直接点名、但答案必须有」的列
#: 会被裁掉，模型只能在可见列里凑，于是 13/30 条错在 column_miss（见 W12 诊断）。
MAX_COLUMNS_PER_TABLE: Final = 14
MAX_COLUMNS: Final = 40
#: 列级召回（P2-29）：每张表在「必带列」之外只留分数靠前的若干列，且必须过相对门槛。
#: 之前是「只要分数 > 0 就留」，宽表能把预算吃满，一次三表 Join 塞进 40 列，
#: 上下文变大 → prefill 变慢（P95 从 17.1s 涨到 20.3s）。必带列（指标口径列、维表名称列、
#: Join 键、日期列）不受这两个阈值约束，因此不会把「答案需要的列」裁掉。
COLUMN_TOP_PER_TABLE: Final = 6
COLUMN_RELATIVE_FLOOR: Final = 0.35
COLUMN_MIN_SCORE: Final = 0.02
MAX_EXAMPLES: Final = 5
MAX_METRICS: Final = 4
MAX_VALUES: Final = 4

_IDENT_RE: Final = re.compile(r"^[A-Za-z0-9_]+$")
_ASCII_WORD: Final = re.compile(r"[a-z0-9_]{2,}")
_CJK_RUN: Final = re.compile(r"[\u4e00-\u9fff]{2,}")

#: 只对「看起来是枚举」的字符串列做值检索，避免对高基数列做全表 DISTINCT。
_CATEGORICAL_HINTS: Final = (
    "name",
    "level",
    "type",
    "status",
    "region",
    "city",
    "category",
    "channel",
    "gender",
    "brand",
    "grade",
)


@dataclass(frozen=True)
class IndexStats:
    datasource_code: str
    datasource_id: int
    tables: int
    columns: int
    examples: int
    values: int
    embedder: str
    vector_store: str
    mdl_version: int | None
    built_at: str
    duration_ms: int
    terms: int = 0


@dataclass
class IndexBundle:
    datasource: DatasourceRow
    snapshot: dict[str, SnapshotTable]
    terms: list[TermRow]
    metrics: list[MdlMetric]
    stats: IndexStats
    joins: list[semantic_repo.JoinPathRow] = field(default_factory=list)
    built_monotonic: float = field(default_factory=time.monotonic)


def _tokens(text_value: str) -> set[str]:
    lowered = text_value.lower()
    tokens = set(_ASCII_WORD.findall(lowered))
    for run in _CJK_RUN.findall(lowered):
        tokens.add(run)
        tokens.update(run[i : i + 2] for i in range(len(run) - 1))
    return {token for token in tokens if token}


#: 列名里的函数名/关键字：从指标表达式抽列名时要剔掉，否则会把 SQL 关键字当列。
_SQL_NOISE: Final = frozenset(
    {
        "sum", "count", "avg", "min", "max", "nullif", "coalesce", "cast", "decimal",
        "case", "when", "then", "else", "end", "distinct", "null", "if", "round", "as",
    }
)

#: 维表里「给人看的名称列」：不问也要带上，否则模型只能输出 id。
_NAME_SUFFIX: Final = "_name"


def _metric_columns(bundle: IndexBundle, selected: list[str]) -> set[str]:
    """指标表达式里引用到的列：`sum(gmv)` → `gmv`。

    这些列是「答案要有、问题里不一定提」的典型：问「加购件数最多的场次」时没人说 gmv，
    但 gold 口径要求同时给出 gmv；列不在上下文里，模型就只好要么漏列、要么臆造。
    """
    chosen = set(selected)
    names: set[str] = set()
    for metric in bundle.metrics:
        if not chosen.intersection(metric.depends_tables):
            continue
        for token in _ASCII_WORD.findall((metric.expr or "").lower()):
            if token not in _SQL_NOISE:
                names.add(token)
    return names


def _keyword_score(text_value: str, tokens: set[str]) -> float:
    if not tokens:
        return 0.0
    lowered = (text_value or "").lower()
    hits = sum(1 for token in tokens if token in lowered)
    return min(1.0, hits / len(tokens))


def _to_snapshot(rows: dict[str, ds_repo.SnapshotTable]) -> dict[str, SnapshotTable]:
    snapshot: dict[str, SnapshotTable] = {}
    for table in rows.values():
        snapshot[table.table_name] = SnapshotTable(
            name=table.table_name,
            comment=table.table_comment,
            columns=[
                SnapshotColumn(
                    name=column.column_name,
                    comment=column.column_comment,
                    data_type=column.data_type,
                )
                for column in table.columns.values()
            ],
        )
    return snapshot


def _allowed_tables(
    scope: DataScope, snapshot: dict[str, SnapshotTable]
) -> dict[str, SnapshotTable]:
    if scope.tables == ["*"]:
        deny = set(scope.deny_tables)
        return {name: table for name, table in snapshot.items() if name not in deny}
    allowed = set(scope.tables)
    return {name: table for name, table in snapshot.items() if name in allowed}


def _categorical(column_name: str, data_type: str) -> bool:
    lowered = column_name.lower()
    if lowered.endswith("_id") or lowered in {"dt", "date_key", "created_at", "updated_at"}:
        return False
    if "char" not in data_type.lower():
        return False
    return any(hint in lowered for hint in _CATEGORICAL_HINTS)


def _load_values(
    datasource: DatasourceRow,
    snapshot: dict[str, SnapshotTable],
    kms: LocalKms,
) -> dict[tuple[str, str], list[str]]:
    """低基数列取值：`DISTINCT` + 限量，只用于值匹配，不写关系库。

    连接失败不阻断建库：返回空值集合并把原因写日志，召回仍可用表列。
    """
    credential = kms.resolve(datasource.secret_ref)
    url = mysql_meta.build_url(
        datasource.host, datasource.port, datasource.db_name, credential
    )
    engine = mysql_meta.build_engine(url)
    values: dict[tuple[str, str], list[str]] = {}
    try:
        with engine.connect() as connection:
            for table in snapshot.values():
                if not _IDENT_RE.match(table.name):
                    continue
                candidates = [
                    column
                    for column in table.columns
                    if _IDENT_RE.match(column.name)
                    and _categorical(column.name, column.data_type)
                ]
                for column in candidates[:3]:
                    rows: Iterable[Any] = connection.execute(
                        text(
                            f"SELECT DISTINCT `{column.name}` AS value "
                            f"FROM `{table.name}` "
                            f"WHERE `{column.name}` IS NOT NULL LIMIT 50"
                        )
                    ).scalars()
                    picked: list[str] = [
                        str(value) for value in rows if str(value).strip()
                    ][:50]
                    if picked:
                        values[(table.name, column.name)] = picked
                if len(values) >= 24:
                    break
    except Exception as exc:
        logger.info(
            "低基数值加载跳过",
            extra={"event": "recall.values_skipped", "error": str(exc)[:120]},
        )
        return {}
    finally:
        mysql_meta.engine_dispose(engine)
    return values


class RecallEngine:
    """召回服务：索引缓存 + 检索 + 置信度 + 二次召回。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        embedder: Embedder,
        store: VectorStore,
        kms: LocalKms | None = None,
        index_ttl_seconds: int = 1800,
        direct_threshold: float = 0.75,
        clarify_threshold: float = 0.5,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session_factory = session_factory
        self._embedder = embedder
        self._store = store
        self._kms = kms
        self._index_ttl = max(60, index_ttl_seconds)
        self._direct_threshold = direct_threshold
        self._clarify_threshold = clarify_threshold
        self._clock = clock
        self._bundles: dict[str, IndexBundle] = {}

    # -- 建库 -------------------------------------------------------------

    async def status(self, code: str) -> IndexStats | None:
        bundle = self._bundles.get(code)
        return bundle.stats if bundle else None

    async def rebuild(self, code: str) -> IndexStats:
        """全量重建：表列 + 术语 + 样例 + 低基数值，写完替换缓存。"""
        started = time.perf_counter()
        async with self._session_factory() as session:
            datasource = await ds_repo.get_by_code(session, code)
            if datasource is None:
                raise ApiError(404, "INVALID_ARGUMENT", "数据源不存在")
            rows = await ds_repo.load_snapshot(session, datasource.id)
            terms = await semantic_repo.list_terms(session, datasource.id)
            samples = await semantic_repo.list_samples(session, datasource.id, limit=200)
            published = await semantic_repo.get_published(session, datasource.id)
            joins = (
                await semantic_repo.list_join_paths(session, published.id)
                if published is not None
                else []
            )
            if not joins:
                joins = await semantic_repo.list_effective_join_paths(session, datasource.id)
        snapshot = _to_snapshot(rows)
        if not snapshot:
            raise ApiError(422, "INVALID_ARGUMENT", "数据源尚未同步 Schema，无法建召回索引")
        metrics: list[MdlMetric] = []
        mdl_version: int | None = None
        if published is not None:
            mdl_version = published.version
            try:
                metrics = list(MdlDocument.model_validate(published.mdl).metrics)
            except Exception:
                logger.warning("MDL 解析失败，指标不参与召回", extra={"event": "recall.mdl_bad"})

        values: dict[tuple[str, str], list[str]] = {}
        if self._kms is not None:
            try:
                values = await to_thread.run_sync(
                    _load_values, datasource, snapshot, self._kms
                )
            except ApiError:
                values = {}

        drafts: dict[str, list[DocDraft]] = {
            SCHEMA_DOC: build_schema_docs(datasource.id, snapshot, terms, metrics),
            EXAMPLE_QA: build_example_docs(datasource.id, samples),
            COL_VALUE: build_value_docs(
                datasource.id,
                values,
                {
                    (table.name, column.name): column.comment or ""
                    for table in snapshot.values()
                    for column in table.columns
                },
            ),
        }
        vectors = await self._embed_drafts(drafts)
        for collection in drafts:
            await self._store.replace(collection, vectors.get(collection, []))
        counts = {
            collection: await self._store.count(collection) for collection in drafts
        }
        stats = IndexStats(
            datasource_code=code,
            datasource_id=datasource.id,
            tables=len(snapshot),
            columns=sum(len(table.columns) for table in snapshot.values()),
            examples=counts.get(EXAMPLE_QA, 0),
            values=counts.get(COL_VALUE, 0),
            embedder=self._embedder.mode,
            vector_store=self._store.mode,
            mdl_version=mdl_version,
            built_at=datetime.now(UTC).isoformat(timespec="seconds"),
            duration_ms=int((time.perf_counter() - started) * 1000),
            terms=len(terms),
        )
        self._bundles[code] = IndexBundle(
            datasource=datasource,
            snapshot=snapshot,
            terms=terms,
            metrics=metrics,
            stats=stats,
            joins=joins,
        )
        logger.info(
            "召回索引重建完成",
            extra={
                "event": "recall.rebuild",
                "datasource": code,
                "tables": stats.tables,
                "examples": stats.examples,
                "values": stats.values,
            },
        )
        return stats

    async def _embed_drafts(
        self, drafts: dict[str, list[DocDraft]]
    ) -> dict[str, list[VectorDoc]]:
        vectors: dict[str, list[VectorDoc]] = {}
        for collection, docs in drafts.items():
            if not docs:
                vectors[collection] = []
                continue
            try:
                embedded = await self._embedder.embed([doc.text for doc in docs])
            except ApiError:
                if self._embedder.mode != "http":
                    raise
                # 端点不可用时整库切哈希，保证查询向量与索引向量同源。
                logger.warning(
                    "Embedding 服务不可用，本次建库切本地哈希",
                    extra={"event": "recall.embedding_fallback"},
                )
                self._embedder = HashEmbedder(self._embedder.dim)
                embedded = await self._embedder.embed([doc.text for doc in docs])
            vectors[collection] = [
                VectorDoc(
                    doc_id=doc.doc_id,
                    text=doc.text,
                    vector=tuple(vector),
                    payload=doc.payload,
                )
                for doc, vector in zip(docs, embedded, strict=True)
            ]
        return vectors

    async def ensure(self, code: str, force: bool = False) -> IndexBundle:
        bundle = self._bundles.get(code)
        if (
            bundle is not None
            and not force
            and self._clock() - bundle.built_monotonic < self._index_ttl
        ):
            return bundle
        await self.rebuild(code)
        return self._bundles[code]

    # -- 检索 -------------------------------------------------------------

    async def link(
        self,
        question: str,
        scope: DataScope,
        clarify_round: int = 0,
    ) -> RecallContext:
        bundle = await self.ensure(scope.datasource)
        allowed = _allowed_tables(scope, bundle.snapshot)
        expanded, term_hits = self._expand(question, bundle.terms)
        tokens = _tokens(expanded)

        modes = {"embedder": self._embedder.mode, "vector_store": self._store.mode}
        query_vector: list[float] | None = None
        try:
            query_vector = (await self._embedder.embed([expanded]))[0]
        except ApiError:
            modes["embedder"] = "keyword"
        hits = (
            await self._store.search(
                SCHEMA_DOC, query_vector, 60, {"datasource_id": bundle.datasource.id}
            )
            if query_vector is not None
            else []
        )

        table_scores, column_scores = self._score_schema(bundle, allowed, hits, tokens, term_hits)
        selected = self._pick_tables(table_scores)
        confidence = self._confidence(selected, table_scores, term_hits, modes)
        second_recall = False
        if confidence < self._clarify_threshold and clarify_round == 0:
            second_recall = True
            self._second_pass(bundle, allowed, tokens, term_hits, table_scores)
            selected = self._pick_tables(table_scores)
            confidence = self._confidence(selected, table_scores, term_hits, modes)
        selected = self._expand_joins(bundle, allowed, selected)
        if not selected and allowed:
            # 一个表都没命中时不空手澄清：拿前 3 张可见表当候选，让用户纠正理解。
            selected = list(allowed)[:3]
            confidence = 0.0

        tables = self._build_tables(
            bundle, allowed, selected, table_scores, column_scores, tokens, scope
        )
        metrics = self._metrics(bundle, selected, term_hits)
        examples = await self._examples(bundle, query_vector, selected)
        values = await self._values(bundle, query_vector, tables, question)
        low = confidence < self._direct_threshold
        candidates = [
            {
                "id": table.name,
                "label": f"{table.comment or table.name}（{table.name}）",
            }
            for table in tables[:3]
        ]
        return RecallContext(
            tables=tables,
            row_filter=scope.row_filter,
            deny_columns=list(scope.deny_columns),
            mask_columns=dict(scope.mask_columns),
            policy_hash=scope.policy_hash,
            metrics=metrics,
            examples=examples,
            values=values,
            confidence=confidence,
            low_confidence=low,
            need_clarify=confidence < self._clarify_threshold and clarify_round == 0,
            second_recall=second_recall,
            modes=modes,
            candidates=candidates,
        )

    async def visible_schema(self, scope: DataScope) -> tuple[list[str], list[str]]:
        """Guard 的表列白名单：按数据范围取全部可见表列，而不是只取 Top 8 召回表。"""
        bundle = await self.ensure(scope.datasource)
        allowed = _allowed_tables(scope, bundle.snapshot)
        denied = set(scope.deny_columns)
        tables = [table.name for table in allowed.values()]
        columns = [
            column.name
            for table in allowed.values()
            for column in table.columns
            if column.name not in denied
        ]
        return tables, columns

    # -- 打分与裁剪 -------------------------------------------------------

    def _expand(self, question: str, terms: list[TermRow]) -> tuple[str, list[str]]:
        lowered = question.lower()
        hits: list[str] = []
        extras: list[str] = []
        for term in terms:
            if term.status != 1:
                continue
            words = [term.word, *[word for word in term.synonyms if word]]
            matched = [word for word in words if word and word.lower() in lowered]
            if not matched:
                continue
            hits.append(term.target_ref)
            extras.extend(words)
        if not extras:
            return question, hits
        return f"{question} {' '.join(dict.fromkeys(extras))}", hits

    def _score_schema(
        self,
        bundle: IndexBundle,
        allowed: dict[str, SnapshotTable],
        hits: Sequence[SearchHit],
        tokens: set[str],
        term_hits: list[str],
    ) -> tuple[dict[str, float], dict[tuple[str, str], float]]:
        vector_table: dict[str, float] = {}
        vector_column: dict[tuple[str, str], float] = {}
        for hit in hits:
            hit_table = str(hit.payload.get("table", ""))
            if hit_table not in allowed:
                continue
            if hit.payload.get("kind") == "table":
                vector_table[hit_table] = max(vector_table.get(hit_table, 0.0), hit.score)
            elif hit.payload.get("kind") == "column":
                hit_column = str(hit.payload.get("column", ""))
                vector_column[(hit_table, hit_column)] = max(
                    vector_column.get((hit_table, hit_column), 0.0), hit.score
                )
                vector_table[hit_table] = max(
                    vector_table.get(hit_table, 0.0), hit.score * 0.85
                )

        term_tables = self._term_tables(bundle, term_hits)
        table_scores: dict[str, float] = {}
        for table_name, source in allowed.items():
            # 表级关键词要把列名与列注释一起算：`hour_no` / `category_l1` 这类
            # 语义只在列上，若只看表注释，召回会把「小时」「类目」判给错误的表。
            column_text = " ".join(
                f"{column.name} {column.comment or ''}" for column in source.columns
            )
            keyword = _keyword_score(
                f"{table_name} {source.comment or ''} {column_text}", tokens
            )
            score = (
                0.55 * vector_table.get(table_name, 0.0)
                + 0.30 * keyword
                + 0.15 * (1.0 if table_name in term_tables else 0.0)
            )
            if score > 0:
                table_scores[table_name] = round(score, 4)

        column_scores: dict[tuple[str, str], float] = {}
        term_columns = self._term_columns(bundle, term_hits)
        for table_name, source in allowed.items():
            for column in source.columns:
                keyword = _keyword_score(f"{column.name} {column.comment or ''}", tokens)
                boost = 1.0 if (table_name, column.name) in term_columns else 0.0
                score = (
                    0.60 * vector_column.get((table_name, column.name), 0.0)
                    + 0.30 * keyword
                    + 0.10 * boost
                )
                if score > 0:
                    column_scores[(table_name, column.name)] = round(score, 4)
        return table_scores, column_scores

    def _term_tables(self, bundle: IndexBundle, term_hits: list[str]) -> set[str]:
        tables: set[str] = set()
        metric_tables = {metric.code: metric.depends_tables for metric in bundle.metrics}
        for target in term_hits:
            if target.startswith("table:"):
                tables.add(target.split(":", 1)[1])
            elif target.startswith("column:"):
                tables.add(target.split(":", 1)[1].split(".", 1)[0])
            elif target.startswith("metric:"):
                tables.update(metric_tables.get(target.split(":", 1)[1], []))
        return tables

    def _term_columns(self, bundle: IndexBundle, term_hits: list[str]) -> set[tuple[str, str]]:
        columns: set[tuple[str, str]] = set()
        for target in term_hits:
            if not target.startswith("column:"):
                continue
            table, _, column = target.split(":", 1)[1].partition(".")
            if table and column:
                columns.add((table, column))
        return columns

    def _expand_joins(
        self,
        bundle: IndexBundle,
        allowed: dict[str, SnapshotTable],
        selected: list[str],
    ) -> list[str]:
        """按 MDL Join 路径补维表：事实表命中后，维度表必须一起进上下文。

        只沿 `priority <= 10` 的主外键路径扩展（日期维优先级 20，不自动带入），
        既保证「场次 + 直播间 + 主播」这类 Join 可用，又避免每道题都拖上 dim_date。
        """
        if not selected:
            return selected
        ordered = list(selected)
        for table in list(selected):
            for path in sorted(bundle.joins, key=lambda item: (item.priority, item.id)):
                if path.priority > 10:
                    continue
                other = None
                if path.left_table == table:
                    other = path.right_table
                elif path.right_table == table:
                    other = path.left_table
                if other and other in allowed and other not in ordered:
                    ordered.append(other)
                if len(ordered) >= MAX_TABLES:
                    return ordered
        return ordered

    def _pick_tables(self, scores: dict[str, float]) -> list[str]:
        if not scores:
            return []
        ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        # 相对阈值：只保留与第一名同量级的候选，避免把「沾了一个词」的表塞进上下文。
        cutoff = max(0.05, ranked[0][1] * 0.5)
        return [name for name, score in ranked[:MAX_TABLES] if score >= cutoff]

    def _confidence(
        self,
        selected: list[str],
        scores: dict[str, float],
        term_hits: list[str],
        modes: dict[str, str],
    ) -> float:
        if not selected:
            return 0.0
        top = scores.get(selected[0], 0.0)
        second = scores.get(selected[1], 0.0) if len(selected) > 1 else 0.0
        margin = (top - second) / top if top > 0 else 0.0
        term_ratio = 1.0 if term_hits else 0.0
        quality = 1.0 if modes.get("embedder") == "http" else 0.92
        # v1 经验公式：表命中强度为主，领先幅度与术语指向加权；W6 评测跑完再校准。
        raw = 0.60 * min(1.0, top * 1.6) + 0.20 * margin + 0.20 * term_ratio
        return round(min(1.0, max(0.0, raw * quality)), 3)

    def _second_pass(
        self,
        bundle: IndexBundle,
        allowed: dict[str, SnapshotTable],
        tokens: set[str],
        term_hits: list[str],
        scores: dict[str, float],
    ) -> None:
        """二次召回：术语全量展开 + 注释关键词重扫，只补候选不覆盖已有分数。"""
        extra_tokens = set(tokens)
        for term in bundle.terms:
            if term.target_ref in term_hits:
                extra_tokens.update(_tokens(term.word))
                for word in term.synonyms:
                    extra_tokens.update(_tokens(word))
        for name, table in allowed.items():
            keyword = _keyword_score(f"{name} {table.comment or ''}", extra_tokens)
            if keyword <= 0:
                continue
            boosted = max(scores.get(name, 0.0), 0.30 * keyword + 0.15)
            scores[name] = round(boosted, 4)

    def _build_tables(
        self,
        bundle: IndexBundle,
        allowed: dict[str, SnapshotTable],
        selected: list[str],
        table_scores: dict[str, float],
        column_scores: dict[tuple[str, str], float],
        tokens: set[str],
        scope: DataScope,
    ) -> list[RecallTable]:
        deny = set(scope.deny_columns)
        tables: list[RecallTable] = []
        remaining = MAX_COLUMNS
        # 多表 Join 时把 30 列预算摊开：否则前两张宽表吃满预算，维表一列都拿不到，
        # 模型看得到 dim_room 却看不到 room_name，等于白召回。
        per_table = min(MAX_COLUMNS_PER_TABLE, max(4, MAX_COLUMNS // max(1, len(selected))))
        essential = {"dt", "date_key"}
        # 指标口径引用的列与维表的名称列：属于「问题不点名但答案必须有」，一律带上。
        essential |= _metric_columns(bundle, selected)
        for name in selected:
            if name.startswith("dim_"):
                essential |= {
                    column.name
                    for column in allowed[name].columns
                    if column.name.endswith(_NAME_SUFFIX)
                }
        for path in bundle.joins:
            if path.left_table in selected:
                essential.add(path.left_column)
            if path.right_table in selected:
                essential.add(path.right_column)
        for name in selected:
            source = allowed[name]
            candidates = [column for column in source.columns if column.name not in deny]
            ranked = sorted(
                candidates,
                key=lambda column: (
                    -column_scores.get((name, column.name), 0.0),
                    column.name,
                ),
            )
            kept = [column for column in ranked if column_scores.get((name, column.name), 0) > 0]
            # Join 键与日期列是生成 SQL 的硬依赖，哪怕问题里没出现也要带上。
            must = [column for column in candidates if column.name in essential]
            optional = [column for column in kept if column not in must]
            if optional:
                top_score = column_scores.get((name, optional[0].name), 0.0)
                floor = max(COLUMN_MIN_SCORE, top_score * COLUMN_RELATIVE_FLOOR)
                optional = [
                    column
                    for column in optional
                    if column_scores.get((name, column.name), 0.0) >= floor
                ][:COLUMN_TOP_PER_TABLE]
            kept = must + optional
            if len(kept) < 4:
                # 关键词/向量都没命中也至少给主键与核心列，避免模型缺 Join 键
                for column in candidates:
                    if column not in kept:
                        kept.append(column)
                    if len(kept) >= 4:
                        break
            kept = kept[: min(per_table, max(0, remaining))]
            remaining -= len(kept)
            tables.append(
                RecallTable(
                    name=name,
                    comment=source.comment,
                    score=table_scores.get(name, 0.0),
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
            if remaining <= 0:
                break
        return tables

    def _metrics(
        self, bundle: IndexBundle, selected: list[str], term_hits: list[str]
    ) -> list[RecallMetric]:
        chosen = set(selected)
        metric_codes = {
            target.split(":", 1)[1]
            for target in term_hits
            if target.startswith("metric:")
        }
        picked: list[RecallMetric] = []
        for metric in bundle.metrics:
            hit_table = bool(chosen.intersection(metric.depends_tables))
            hit_term = metric.code in metric_codes
            if not (hit_table or hit_term):
                continue
            picked.append(
                RecallMetric(
                    code=metric.code,
                    name=metric.name,
                    expr=metric.expr,
                    definition=metric.definition,
                )
            )
            if len(picked) >= MAX_METRICS:
                break
        return picked

    async def _examples(
        self, bundle: IndexBundle, query_vector: list[float] | None, selected: list[str]
    ) -> list[RecallExample]:
        if query_vector is None:
            return []
        hits = await self._store.search(
            EXAMPLE_QA, query_vector, 12, {"datasource_id": bundle.datasource.id}
        )
        chosen = set(selected)
        scored: list[tuple[int, float, SearchHit]] = []
        for hit in hits:
            tables = [str(table) for table in hit.payload.get("tables", [])]
            overlap = len(chosen.intersection(tables))
            scored.append((overlap, hit.score, hit))
        scored.sort(key=lambda item: (-item[0], -item[1]))
        examples: list[RecallExample] = []
        for overlap, _score, hit in scored:
            if examples and overlap == 0:
                continue
            examples.append(
                RecallExample(
                    question=str(hit.payload.get("question", "")),
                    sql=str(hit.payload.get("sql", "")),
                    tables=[str(table) for table in hit.payload.get("tables", [])],
                    difficulty=int(hit.payload.get("difficulty", 1)),
                )
            )
            if len(examples) >= MAX_EXAMPLES:
                break
        return examples

    async def _values(
        self,
        bundle: IndexBundle,
        query_vector: list[float] | None,
        tables: list[RecallTable],
        question: str,
    ) -> dict[str, list[str]]:
        if query_vector is None:
            return {}
        hits = await self._store.search(
            COL_VALUE, query_vector, 30, {"datasource_id": bundle.datasource.id}
        )
        allowed_columns = {column.name for table in tables for column in table.columns}
        grouped: dict[str, list[tuple[float, str]]] = {}
        for hit in hits:
            column = str(hit.payload.get("column", ""))
            value = str(hit.payload.get("value", ""))
            if column not in allowed_columns or not value:
                continue
            # 问题里原样出现的值优先，避免「华东」被同义值挤出候选。
            score = hit.score + (0.5 if value in question else 0.0)
            grouped.setdefault(column, []).append((score, value))
        # 只保留「问题里出现了该列某个值」或「向量明显命中」的列，再给全该列候选枚举。
        picked = [
            column
            for column, items in grouped.items()
            if max(score for score, _value in items) >= 0.2
            or any(value in question for _score, value in items)
        ]
        return {
            column: [
                value
                for _score, value in sorted(grouped[column], key=lambda item: -item[0])[
                    :MAX_VALUES
                ]
            ]
            for column in picked[:MAX_VALUES]
        }


__all__ = [
    "MAX_COLUMNS",
    "MAX_COLUMNS_PER_TABLE",
    "MAX_TABLES",
    "IndexBundle",
    "IndexStats",
    "RecallEngine",
]