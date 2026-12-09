"""P1 验收：MDL 校验、diff、版本冲突、回滚幂等、指标禁止自造聚合、缓存失效。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from app.core.errors import ApiError
from app.repositories.semantic import (
    JoinPathRow,
    MetricRow,
    ModelDetailRow,
    TermRow,
)
from app.schemas.semantic import (
    JoinPathCreate,
    MdlDimension,
    MdlDocument,
    MdlEntity,
    MdlMetric,
    MdlSynonym,
    MetricCreate,
    ModelCreate,
    SampleQaCreate,
    TermCreate,
)
from app.services.mdl import (
    diff_mdl,
    normalize_term,
    validate_mdl,
    validate_metric_expr,
    validate_sample_sql,
)
from app.services.semantic_service import CachedMdl, MdlCache, SemanticService

NOW = datetime(2026, 12, 9, 8, 0, tzinfo=UTC)


def _doc(expr: str = "sum(gmv)") -> MdlDocument:
    return MdlDocument(
        entities=[
            MdlEntity(name="gmv", table="ads_gmv_overview_day", primary_key="dt"),
            MdlEntity(name="room", table="dim_room", primary_key="room_id"),
        ],
        dimensions=[MdlDimension(name="region", column="dim_room.room_id")],
        metrics=[
            MdlMetric(
                code="gmv_paid",
                name="支付 GMV",
                definition="支付金额之和",
                expr=expr,
                depends_tables=["ads_gmv_overview_day"],
                unit="元",
            )
        ],
        hierarchies=[],
        synonyms=[MdlSynonym(word="成交额", target="metric:gmv_paid")],
    )


class FakeStore:
    """内存仓储：行为与 DbSemanticStore 对齐，便于把状态机测透而不连库。"""

    def __init__(self) -> None:
        self.versions: dict[int, dict[str, Any]] = {}
        self.metrics_by_model: dict[int, list[MetricRow]] = {}
        self.paths_by_model: dict[int, list[JoinPathRow]] = {}
        self.terms: list[TermRow] = []
        self.samples: list[dict[str, Any]] = []
        self.audits: list[dict[str, Any]] = []
        self._seq = 0
        self._metric_seq = 0
        self._path_seq = 0
        self._term_seq = 0

    async def datasource_code(self, datasource_id: int) -> str:
        if datasource_id != 1:
            raise LookupError("数据源不存在")
        return "live_dw"

    async def list_versions(self, datasource_id: int) -> list[ModelDetailRow]:
        return [
            self._row(model_id)
            for model_id, row in sorted(self.versions.items(), reverse=True)
            if row["datasource_id"] == datasource_id
        ]

    async def version(self, model_id: int) -> ModelDetailRow | None:
        return self._row(model_id) if model_id in self.versions else None

    async def draft(self, datasource_id: int) -> ModelDetailRow | None:
        drafts = [
            model_id
            for model_id, row in self.versions.items()
            if row["datasource_id"] == datasource_id and row["status"] == "draft"
        ]
        return self._row(max(drafts)) if drafts else None

    async def published(self, datasource_id: int) -> ModelDetailRow | None:
        published = [
            model_id
            for model_id, row in self.versions.items()
            if row["datasource_id"] == datasource_id and row["status"] == "published"
        ]
        return self._row(max(published)) if published else None

    async def published_by_code(self, datasource_code: str) -> ModelDetailRow | None:
        if datasource_code != "live_dw":
            return None
        return await self.published(1)

    async def create_draft(self, datasource_id: int, mdl: dict[str, Any]) -> int:
        self._seq += 1
        self.versions[self._seq] = {
            "id": self._seq,
            "datasource_id": datasource_id,
            "datasource_code": "live_dw",
            "version": self._seq,
            "status": "draft",
            "changelog": None,
            "published_by": None,
            "published_at": None,
            "created_at": NOW,
            "mdl": mdl,
        }
        self.metrics_by_model[self._seq] = []
        self.paths_by_model[self._seq] = []
        return self._seq

    async def save_draft(
        self,
        model_id: int,
        mdl: dict[str, Any],
        metrics: list[MdlMetric],
        changelog: str | None = None,
    ) -> None:
        self.versions[model_id]["mdl"] = mdl
        if changelog is not None:
            self.versions[model_id]["changelog"] = changelog
        self.metrics_by_model[model_id] = [
            MetricRow(
                id=self._next_metric_id(),
                semantic_model_id=model_id,
                code=item.code,
                name=item.name,
                definition=item.definition,
                expr=item.expr,
                depends_tables=list(item.depends_tables),
                unit=item.unit,
                status=1,
            )
            for item in metrics
        ]

    async def delete_draft(self, model_id: int) -> None:
        self.versions.pop(model_id, None)
        self.metrics_by_model.pop(model_id, None)
        self.paths_by_model.pop(model_id, None)

    async def publish(
        self,
        model_id: int,
        *,
        operator: str,
        changelog: str,
        metrics: list[MdlMetric],
        join_paths: list[JoinPathCreate],
        synonyms: list[tuple[str, str]],
        datasource_id: int,
        audit_payload: dict[str, Any],
    ) -> None:
        for other_id, row in self.versions.items():
            if (
                other_id != model_id
                and row["datasource_id"] == datasource_id
                and row["status"] == "published"
            ):
                row["status"] = "archived"
        target = self.versions[model_id]
        target["status"] = "published"
        target["changelog"] = changelog
        target["published_by"] = operator
        target["published_at"] = NOW
        self.metrics_by_model[model_id] = [
            MetricRow(
                id=self._next_metric_id(),
                semantic_model_id=model_id,
                code=item.code,
                name=item.name,
                definition=item.definition,
                expr=item.expr,
                depends_tables=list(item.depends_tables),
                unit=item.unit,
                status=1,
            )
            for item in metrics
        ]
        self.paths_by_model[model_id] = [
            JoinPathRow(
                id=self._next_path_id(),
                semantic_model_id=model_id,
                left_table=path.left_table,
                left_column=path.left_column,
                right_table=path.right_table,
                right_column=path.right_column,
                join_type=path.join_type,
                priority=path.priority,
                note=path.note,
            )
            for path in join_paths
        ]
        self.audits.append(audit_payload)

    async def metrics(self, model_id: int) -> list[MetricRow]:
        return self.metrics_by_model.get(model_id, [])

    async def join_paths(self, model_id: int) -> list[JoinPathRow]:
        return self.paths_by_model.get(model_id, [])

    async def save_join_paths(self, model_id: int, paths: list[JoinPathCreate]) -> None:
        existing = {
            (row.left_table, row.right_table)
            for row in self.paths_by_model.get(model_id, [])
        }
        self.paths_by_model[model_id] = [
            JoinPathRow(
                id=self._next_path_id(),
                semantic_model_id=model_id,
                left_table=path.left_table,
                left_column=path.left_column,
                right_table=path.right_table,
                right_column=path.right_column,
                join_type=path.join_type,
                priority=path.priority,
                note=path.note,
            )
            for path in paths
        ]
        assert len(self.paths_by_model[model_id]) >= len(existing)

    async def remove_join_path(self, model_id: int, path_id: int) -> None:
        self.paths_by_model[model_id] = [
            row for row in self.paths_by_model.get(model_id, []) if row.id != path_id
        ]

    async def terms(self, datasource_id: int, keyword: str | None = None) -> list[TermRow]:
        if keyword is None:
            return list(self.terms)
        return [term for term in self.terms if keyword in term.word or keyword in term.synonyms]

    async def terms_by_datasource(self, datasource_id: int) -> list[TermRow]:
        return list(self.terms)

    async def save_term(self, **kwargs: Any) -> TermRow:
        self._term_seq += 1
        row = TermRow(id=self._term_seq, **kwargs)
        self.terms = [term for term in self.terms if term.word != row.word]
        self.terms.append(row)
        return row

    async def remove_term(self, datasource_id: int, word: str) -> None:
        self.terms = [term for term in self.terms if term.word != word]

    async def samples(
        self, datasource_id: int, table: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        rows = [row for row in self.samples if table is None or table in row["tables"]]
        return rows[:limit]

    async def add_sample(self, payload: dict[str, Any]) -> dict[str, Any]:
        row = {**payload, "id": len(self.samples) + 1, "enabled": True, "created_at": NOW}
        self.samples.append(row)
        return row

    def _next_metric_id(self) -> int:
        self._metric_seq += 1
        return self._metric_seq

    def _next_path_id(self) -> int:
        self._path_seq += 1
        return self._path_seq

    def _row(self, model_id: int) -> ModelDetailRow:
        row = self.versions[model_id]
        return ModelDetailRow(
            id=row["id"],
            datasource_id=row["datasource_id"],
            datasource_code=row["datasource_code"],
            version=row["version"],
            status=row["status"],
            changelog=row["changelog"],
            published_by=row["published_by"],
            published_at=row["published_at"],
            created_at=row["created_at"],
            metric_count=len(self.metrics_by_model.get(model_id, [])),
            join_path_count=len(self.paths_by_model.get(model_id, [])),
            mdl=row["mdl"],
        )


async def _seeded_service() -> tuple[SemanticService, FakeStore, MdlCache]:
    store = FakeStore()
    cache = MdlCache()
    service = SemanticService(store, cache)
    model_id = await store.create_draft(1, _doc().model_dump(mode="json"))
    await store.save_draft(model_id, _doc().model_dump(mode="json"), _doc().metrics)
    await service.publish(model_id, changelog="初始版本", operator="system")
    cache.put("live_dw", CachedMdl(version="v1", document=_doc()))
    return service, store, cache


def test_metric_expr_accepts_aggregate_fragments() -> None:
    for expr in (
        "sum(gmv)",
        "sum(refund_amount) / nullif(sum(gmv), 0)",
        "sum(gmv) / nullif(sum(uv), 0) * 1000",
        "count(distinct user_id)",
    ):
        validate_metric_expr(expr)


@pytest.mark.parametrize(
    "expr",
    [
        "pay_amount",
        "sum(gmv) from ads_gmv_overview_day",
        "(select sum(gmv) from ads_gmv_overview_day)",
        "sum((select max(gmv) from ads_gmv_overview_day))",
        "sum(gmv); drop table ads_gmv_overview_day",
    ],
)
def test_metric_expr_rejects_bare_column_and_subquery(expr: str) -> None:
    with pytest.raises(ValueError):
        validate_metric_expr(expr)


def test_mdl_rejects_undeclared_references() -> None:
    bad_dimension = _doc().model_copy(
        update={"dimensions": [MdlDimension(name="region", column="dim_user.region")]}
    )
    with pytest.raises(ValueError, match="未声明的实体表"):
        validate_mdl(bad_dimension)

    bad_synonym = _doc().model_copy(
        update={"synonyms": [MdlSynonym(word="客单价", target="metric:avg_order_value")]}
    )
    with pytest.raises(ValueError, match="不存在的指标"):
        validate_mdl(bad_synonym)


def test_diff_reports_added_removed_changed() -> None:
    before = _doc()
    after = _doc(expr="sum(gmv) - sum(refund_amount)").model_copy(
        update={
            "metrics": [
                _doc(expr="sum(gmv) - sum(refund_amount)").metrics[0],
                MdlMetric(
                    code="uv_enter",
                    name="观看 UV",
                    definition="去重观看人数",
                    expr="sum(uv)",
                    depends_tables=["ads_gmv_overview_day"],
                ),
            ],
            "synonyms": [],
        }
    )
    diff = diff_mdl(before, after)
    kinds = {(entry.kind, entry.key) for entry in diff.metrics}
    assert ("changed", "gmv_paid") in kinds
    assert ("added", "uv_enter") in kinds
    changed = next(entry for entry in diff.metrics if entry.key == "gmv_paid")
    assert changed.fields == ["expr"]
    assert [entry.kind for entry in diff.synonyms] == ["removed"]


async def test_publish_requires_changelog() -> None:
    service, _store, _cache = await _seeded_service()
    row, _ = await service.create_draft(ModelCreate(datasource_id=1), operator="sub_1")
    with pytest.raises(ApiError) as exc:
        await service.publish(row.id, changelog="  ", operator="sub_1")
    assert exc.value.status_code == 422


async def test_publish_conflict_when_based_on_stale_version() -> None:
    service, _store, _cache = await _seeded_service()
    row, _ = await service.create_draft(ModelCreate(datasource_id=1), operator="sub_1")
    with pytest.raises(ApiError) as exc:
        await service.publish(
            row.id, changelog="基于过期版本发布", operator="sub_1", expected_version=99
        )
    assert exc.value.status_code == 409
    assert exc.value.code == "SEMANTIC_VERSION_CONFLICT"


async def test_publish_archives_previous_writes_audit_and_invalidates_cache() -> None:
    service, store, cache = await _seeded_service()
    row, _ = await service.create_draft(ModelCreate(datasource_id=1), operator="sub_1")
    await service.update_metric(
        1,
        "gmv_paid",
        MetricCreate(
            datasource_id=1,
            code="gmv_paid",
            name="支付 GMV",
            definition="支付金额扣退款",
            expr="sum(gmv) - sum(refund_amount)",
            depends_tables=["ads_gmv_overview_day"],
            unit="元",
        ),
    )
    published, doc, diff = await service.publish(
        row.id, changelog="GMV 改为净额口径", operator="sub_10001"
    )
    assert published.version == 2
    assert published.status == "published"
    assert store.versions[1]["status"] == "archived"
    assert [metric.expr for metric in doc.metrics] == ["sum(gmv) - sum(refund_amount)"]
    assert diff.metrics[0].fields == ["definition", "expr"]
    assert store.audits[-1]["event"] == "semantic.publish"
    assert store.audits[-1]["changed_metrics"] == ["gmv_paid"]
    assert cache.get("live_dw") is None


async def test_rollback_republishes_old_version_and_is_idempotent() -> None:
    service, store, _cache = await _seeded_service()
    row, _ = await service.create_draft(ModelCreate(datasource_id=1), operator="sub_1")
    await service.update_metric(
        1,
        "gmv_paid",
        MetricCreate(
            datasource_id=1,
            code="gmv_paid",
            name="支付 GMV",
            definition="改过的口径",
            expr="sum(gmv) - sum(refund_amount)",
            depends_tables=["ads_gmv_overview_day"],
        ),
    )
    await service.publish(row.id, changelog="发布 v2", operator="sub_1")

    first, _doc1, _diff1, rolled = await service.rollback(
        1, changelog="回滚到 v1", operator="sub_1"
    )
    second, _doc2, _diff2, rolled_again = await service.rollback(
        1, changelog="再回滚一次", operator="sub_1"
    )
    assert rolled is True
    assert first.version == 3
    assert rolled_again is False
    assert second.version == 3
    assert second.mdl["metrics"][0]["expr"] == "sum(gmv)"
    assert len(store.audits) == 3  # v1 + v2 + 回滚


async def test_add_metric_rejects_self_made_aggregate() -> None:
    service, _store, _cache = await _seeded_service()
    with pytest.raises(ApiError) as exc:
        await service.add_metric(
            MetricCreate(
                datasource_id=1,
                code="custom_gmv",
                name="自定义GMV",
                definition="自造口径",
                expr="(select sum(gmv) from ads_gmv_overview_day)",
                depends_tables=["ads_gmv_overview_day"],
            )
        )
    assert exc.value.status_code == 422


async def test_join_path_must_use_declared_entities() -> None:
    service, _store, _cache = await _seeded_service()
    with pytest.raises(ApiError) as exc:
        await service.add_join_path(
            JoinPathCreate(
                datasource_id=1,
                left_table="ads_gmv_overview_day",
                left_column="dt",
                right_table="dim_user",
                right_column="user_id",
            )
        )
    assert exc.value.status_code == 422


async def test_term_synonyms_are_normalized_and_target_checked() -> None:
    service, _store, _cache = await _seeded_service()
    row = await service.save_term(
        TermCreate(
            datasource_id=1,
            word=" 支付GMV ",
            synonyms=[" 成交额 ", "成交额", "", "GMV", "支付gmv"],
            target_type="metric",
            target_ref="metric:gmv_paid",
        )
    )
    assert row.word == "支付GMV"
    assert row.synonyms == ["成交额", "GMV"]

    with pytest.raises(ApiError):
        await service.save_term(
            TermCreate(
                datasource_id=1,
                word="客单价",
                synonyms=[],
                target_type="metric",
                target_ref="metric:avg_order_value",
            )
        )


async def test_sample_validation_rejects_undeclared_table() -> None:
    service, _store, _cache = await _seeded_service()
    result = await service.validate_sample(
        SampleQaCreate(
            datasource_id=1,
            question="昨天各直播间 GMV",
            sql_text="select room_id, sum(gmv) from dws_room_hour group by room_id",
        )
    )
    assert result.ok is False
    assert "未在 MDL 声明" in result.errors[0]

    with pytest.raises(ApiError):
        await service.add_sample(
            SampleQaCreate(
                datasource_id=1,
                question="昨天各直播间 GMV",
                sql_text="select room_id from dws_room_hour",
            ),
            operator="sub_1",
        )


def test_sample_sql_must_be_single_select() -> None:
    declared = {"ads_gmv_overview_day"}
    assert validate_sample_sql("select sum(gmv) from ads_gmv_overview_day", declared) == []
    assert validate_sample_sql("delete from ads_gmv_overview_day", declared)


def test_normalize_term_deduplicates_and_strips() -> None:
    word, synonyms = normalize_term("支付GMV", [" GMV ", "gmv", "成交额", ""])
    assert word == "支付GMV"
    assert synonyms == ["GMV", "成交额"]


def test_cache_expires_after_30_minutes() -> None:
    now = [1000.0]
    cache = MdlCache(clock=lambda: now[0])
    cache.put("live_dw", CachedMdl(version="v1", document=_doc()))
    assert cache.get("live_dw") is not None
    now[0] += 1799
    assert cache.get("live_dw") is not None
    now[0] += 2
    assert cache.get("live_dw") is None