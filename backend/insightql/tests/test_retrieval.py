"""P1 W6 召回测试：哈希向量可复现、内存向量库、两阶段选表选列、样例与值。"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from app.clients.authz import DataScope
from app.repositories.datasources import DatasourceRow
from app.retrieval.documents import (
    build_example_docs,
    build_schema_docs,
    build_value_docs,
)
from app.retrieval.embedding import HashEmbedder
from app.retrieval.service import IndexBundle, IndexStats, RecallEngine
from app.retrieval.vector_store import (
    COL_VALUE,
    EXAMPLE_QA,
    SCHEMA_DOC,
    MemoryVectorStore,
    VectorDoc,
)
from app.schemas.semantic import MdlMetric
from app.services.recall import SnapshotColumn, SnapshotTable


class _Term:
    def __init__(self, word: str, synonyms: list[str], target: str) -> None:
        self.word = word
        self.synonyms = synonyms
        self.target_type = target.split(":", 1)[0]
        self.target_ref = target
        self.status = 1


TERMS: list[Any] = [
    _Term("支付GMV", ["成交额", "带货额", "GMV"], "metric:gmv_paid"),
    _Term("观看人数", ["UV", "在线人数"], "metric:uv_enter"),
    _Term("大区", ["区域", "地区"], "column:dim_user.region"),
    _Term("达人", ["主播", "网红"], "column:dim_anchor.anchor_id"),
    _Term("停留时长", ["人均停留"], "column:dws_live_session_stat.avg_stay_sec"),
]

METRICS = [
    MdlMetric(
        code="gmv_paid",
        name="支付GMV",
        expr="sum(gmv_paid)",
        definition="支付时间在周期内的实付金额之和，不扣退款",
        depends_tables=["dws_live_session_stat"],
    ),
    MdlMetric(
        code="uv_enter",
        name="观看人数",
        expr="sum(uv_enter)",
        definition="进入直播间的人数",
        depends_tables=["dws_live_session_stat"],
    ),
]


def _snapshot() -> dict[str, SnapshotTable]:
    return {
        "dws_live_session_stat": SnapshotTable(
            name="dws_live_session_stat",
            comment="直播场次汇总",
            columns=[
                SnapshotColumn("session_id", "场次 ID", "bigint"),
                SnapshotColumn("anchor_id", "主播 ID", "bigint"),
                SnapshotColumn("gmv_paid", "支付 GMV", "decimal(18,2)"),
                SnapshotColumn("uv_enter", "观看人数", "bigint"),
                SnapshotColumn("avg_stay_sec", "人均停留秒数", "int"),
            ],
        ),
        "dim_anchor": SnapshotTable(
            name="dim_anchor",
            comment="主播维表",
            columns=[
                SnapshotColumn("anchor_id", "主播 ID", "bigint"),
                SnapshotColumn("anchor_name", "主播名", "varchar(64)"),
                SnapshotColumn("anchor_level", "主播等级", "varchar(16)"),
            ],
        ),
        "dim_user": SnapshotTable(
            name="dim_user",
            comment="用户维表",
            columns=[
                SnapshotColumn("user_id", "用户 ID", "bigint"),
                SnapshotColumn("region", "大区", "varchar(32)"),
                SnapshotColumn("city_level", "城市等级", "varchar(16)"),
            ],
        ),
        "ads_gmv_overview_day": SnapshotTable(
            name="ads_gmv_overview_day",
            comment="大盘日汇总",
            columns=[
                SnapshotColumn("dt", "日期", "date"),
                SnapshotColumn("gmv", "支付 GMV", "decimal(18,2)"),
                SnapshotColumn("pay_order_cnt", "支付订单数", "bigint"),
            ],
        ),
    }


def _datasource() -> DatasourceRow:
    now = datetime.now(UTC)
    return DatasourceRow(
        id=1,
        code="live_dw",
        name="直播电商数仓",
        db_type="mysql",
        host="localhost",
        port=3307,
        db_name="live_dw",
        account_mode="readonly",
        secret_ref="kms://ds/live_dw_ro",
        max_rows=5000,
        query_timeout_s=30,
        status=1,
        last_sync_at=now,
        created_by="system",
        created_at=now,
        updated_at=now,
    )


def _scope(tables: list[str] | None = None) -> DataScope:
    return DataScope(
        datasource="live_dw",
        tables=tables or ["*"],
        row_filter="region IN ('华东','华东一区')",
        deny_columns=["cost_price"],
        mask_columns={"phone": "phone"},
        policy_hash="abc12345",
        expires_in=60,
    )


def _vectors(docs: Sequence[Any], embedder: HashEmbedder) -> list[VectorDoc]:
    vectors = asyncio.run(embedder.embed([doc.text for doc in docs]))
    return [
        VectorDoc(doc_id=doc.doc_id, text=doc.text, vector=tuple(vector), payload=doc.payload)
        for doc, vector in zip(docs, vectors, strict=True)
    ]


def _engine() -> RecallEngine:
    embedder = HashEmbedder(256)
    store = MemoryVectorStore()
    engine = RecallEngine(None, embedder, store)  # type: ignore[arg-type]
    snapshot = _snapshot()
    docs = build_schema_docs(1, snapshot, TERMS, METRICS)
    asyncio.run(store.replace(SCHEMA_DOC, _vectors(docs, embedder)))
    samples = [
        {
            "id": 11,
            "question": "昨天支付 GMV 是多少",
            "sql_text": "SELECT sum(gmv_paid) FROM dws_live_session_stat LIMIT 100",
            "tables": ["dws_live_session_stat"],
            "difficulty": 1,
            "enabled": True,
        },
        {
            "id": 12,
            "question": "各大区用户数",
            "sql_text": "SELECT region, count(*) FROM dim_user GROUP BY region LIMIT 100",
            "tables": ["dim_user"],
            "difficulty": 1,
            "enabled": True,
        },
    ]
    asyncio.run(store.replace(EXAMPLE_QA, _vectors(build_example_docs(1, samples), embedder)))
    values = {("dim_user", "region"): ["华东", "华东一区", "华南"]}
    asyncio.run(store.replace(COL_VALUE, _vectors(build_value_docs(1, values), embedder)))
    stats = IndexStats(
        datasource_code="live_dw",
        datasource_id=1,
        tables=len(snapshot),
        columns=sum(len(table.columns) for table in snapshot.values()),
        examples=2,
        values=3,
        embedder=embedder.mode,
        vector_store=store.mode,
        mdl_version=1,
        built_at="2026-12-09T00:00:00+00:00",
        duration_ms=1,
    )
    engine._bundles["live_dw"] = IndexBundle(
        datasource=_datasource(),
        snapshot=snapshot,
        terms=TERMS,  # type: ignore[arg-type]
        metrics=METRICS,
        stats=stats,
    )
    return engine


def test_hash_embedder_is_deterministic_and_normalized() -> None:
    embedder = HashEmbedder(64)
    first, second = asyncio.run(embedder.embed(["达人带货额环比", "达人带货额环比"]))
    assert first == second
    assert len(first) == 64
    assert abs(sum(value * value for value in first) - 1.0) < 1e-9


def test_memory_store_filters_by_payload() -> None:
    async def scenario() -> None:
        store = MemoryVectorStore()
        await store.replace(
            SCHEMA_DOC,
            [
                VectorDoc("a", "支付GMV", (1.0, 0.0), {"datasource_id": 1}),
                VectorDoc("b", "支付GMV", (1.0, 0.0), {"datasource_id": 2}),
            ],
        )
        hits = await store.search(SCHEMA_DOC, (1.0, 0.0), 5, {"datasource_id": 1})
        assert [hit.doc_id for hit in hits] == ["a"]

    asyncio.run(scenario())


def test_link_selects_session_table_and_gmv_metric() -> None:
    engine = _engine()
    context = asyncio.run(engine.link("达人带货额环比", _scope()))
    names = [table.name for table in context.tables]
    assert names[0] == "dws_live_session_stat"
    assert "dim_anchor" in names
    assert "ads_gmv_overview_day" not in names
    assert next(metric.code for metric in context.metrics) == "gmv_paid"
    assert context.examples
    assert context.examples[0].tables == ["dws_live_session_stat"]
    assert context.confidence >= 0.5
    assert context.need_clarify is False
    assert context.modes["embedder"] == "local-hash"


def test_link_respects_table_allowlist_and_deny_columns() -> None:
    engine = _engine()
    context = asyncio.run(
        engine.link(
            "场次支付GMV",
            _scope(tables=["dws_live_session_stat", "dim_anchor"]),
        )
    )
    names = {table.name for table in context.tables}
    assert names <= {"dws_live_session_stat", "dim_anchor"}
    for table in context.tables:
        assert "cost_price" not in {column.name for column in table.columns}


def test_values_only_use_selected_columns() -> None:
    engine = _engine()
    context = asyncio.run(engine.link("华东大区场次支付GMV", _scope()))
    for column in context.values:
        assert column in {
            candidate.name for table in context.tables for candidate in table.columns
        }
    assert context.values.get("region") == ["华东", "华东一区", "华南"][:4]


def test_unrelated_question_needs_clarify() -> None:
    engine = _engine()
    context = asyncio.run(engine.link("今天天气怎么样", _scope()))
    assert context.confidence < 0.5
    assert context.need_clarify is True
    assert context.candidates