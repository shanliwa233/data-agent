"""语义层服务（P1-02/P1-03/P1-04）：版本发布、回滚、CRUD 与 MDL 缓存。

三条不变量：

1. **一个数据源同时只有一个草稿**：改口径先落草稿，发布即新版本，旧版本归档；
2. **发布必须写 changelog 并落 `semantic.publish` 审计**，与状态流转同事务；
3. **生成只读已发布版本**：缓存键 `mdl:{datasource_code}`，TTL 30 分钟，发布即失效；
   进行中的请求持有的是内存中的旧文档对象，天然「保旧版」。
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from app.core.errors import ApiError
from app.repositories.semantic import (
    JoinPathRow,
    MetricRow,
    ModelDetailRow,
    ModelRow,
    TermRow,
)
from app.schemas.semantic import (
    JoinPathCreate,
    MdlDiff,
    MdlDocument,
    MdlMetric,
    MetricCreate,
    ModelCreate,
    ModelUpdate,
    SampleQaCreate,
    SampleValidation,
    TermCreate,
)
from app.services.mdl import (
    changed_metric_codes,
    diff_mdl,
    normalize_term,
    validate_mdl,
    validate_metric_expr,
    validate_sample_sql,
)

#: MDL 缓存时长：发布后 30 分钟内不重复读库；发布时主动失效，不靠过期兜底。
MDL_CACHE_TTL_SECONDS = 1800


def _empty_mdl() -> MdlDocument:
    return MdlDocument(
        entities=[], dimensions=[], metrics=[], hierarchies=[], synonyms=[]
    )


def _invalid(message: str, errors: list[str] | None = None) -> ApiError:
    return ApiError(422, "INVALID_ARGUMENT", message, details={"errors": errors or [message]})


def _conflict(message: str, **details: Any) -> ApiError:
    return ApiError(409, "SEMANTIC_VERSION_CONFLICT", message, details=details)


class SemanticStore(Protocol):
    """仓储契约：测试用内存实现替换，服务层不直接碰 SQL。"""

    async def datasource_code(self, datasource_id: int) -> str: ...

    async def list_versions(self, datasource_id: int) -> list[ModelRow]: ...

    async def datasources(self) -> list[dict[str, Any]]: ...

    async def version(self, model_id: int) -> ModelDetailRow | None: ...

    async def draft(self, datasource_id: int) -> ModelDetailRow | None: ...

    async def published(self, datasource_id: int) -> ModelDetailRow | None: ...

    async def published_by_code(self, datasource_code: str) -> ModelDetailRow | None: ...

    async def create_draft(self, datasource_id: int, mdl: dict[str, Any]) -> int: ...

    async def save_draft(
        self,
        model_id: int,
        mdl: dict[str, Any],
        metrics: list[MdlMetric],
        changelog: str | None = None,
    ) -> None: ...

    async def delete_draft(self, model_id: int) -> None: ...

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
    ) -> None: ...

    async def metrics(self, model_id: int) -> list[MetricRow]: ...

    async def join_paths(self, model_id: int) -> list[JoinPathRow]: ...

    async def save_join_paths(self, model_id: int, paths: list[JoinPathCreate]) -> None: ...

    async def remove_join_path(self, model_id: int, path_id: int) -> None: ...

    async def terms(self, datasource_id: int, keyword: str | None = None) -> list[TermRow]: ...

    async def terms_by_datasource(self, datasource_id: int) -> list[TermRow]: ...

    async def save_term(self, **kwargs: Any) -> TermRow: ...

    async def remove_term(self, datasource_id: int, word: str) -> None: ...

    async def samples(
        self, datasource_id: int, table: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]: ...

    async def add_sample(self, payload: dict[str, Any]) -> dict[str, Any]: ...


@dataclass(frozen=True)
class CachedMdl:
    """缓存里的 MDL 快照：版本号用于 `query_log.mdl_version` 与归因。"""

    version: str
    document: MdlDocument


@dataclass
class _Entry:
    value: CachedMdl
    expires_at: float


class MdlCache:
    """进程内 MDL 缓存；键为 `mdl:{datasource_code}`，发布时整体失效。"""

    def __init__(
        self,
        ttl_seconds: int = MDL_CACHE_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._items: dict[str, _Entry] = {}
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key(datasource_code: str) -> str:
        return f"mdl:{datasource_code}"

    def get(self, datasource_code: str) -> CachedMdl | None:
        entry = self._items.get(self.key(datasource_code))
        if entry is None or entry.expires_at <= self._clock():
            self._items.pop(self.key(datasource_code), None)
            self.misses += 1
            return None
        self.hits += 1
        return entry.value

    def put(self, datasource_code: str, value: CachedMdl) -> None:
        self._items[self.key(datasource_code)] = _Entry(
            value=value, expires_at=self._clock() + self._ttl
        )

    def invalidate(self, datasource_code: str | None = None) -> int:
        """发布后清空；不带参数时全清（运维用），返回清理条数。"""
        if datasource_code is None:
            removed = len(self._items)
            self._items.clear()
            return removed
        return 1 if self._items.pop(self.key(datasource_code), None) is not None else 0


class SemanticService:
    """语义模型与知识库用例集合；所有写操作都要求草稿态，发布才生效。"""

    def __init__(self, store: SemanticStore, cache: MdlCache | None = None) -> None:
        self._store = store
        self._cache = cache or MdlCache()

    # -- 版本 -------------------------------------------------------------

    async def list_versions(self, datasource_id: int) -> list[ModelRow]:
        return await self._store.list_versions(datasource_id)

    async def list_datasources(self) -> list[dict[str, Any]]:
        """语义页数据源下拉；不返回连接串与账号，避免越权信息外泄。"""
        return await self._store.datasources()

    async def get_version(self, model_id: int) -> tuple[ModelDetailRow, MdlDocument]:
        row = await self._store.version(model_id)
        if row is None:
            raise ApiError(404, "INVALID_ARGUMENT", "语义模型版本不存在")
        return row, MdlDocument.model_validate(row.mdl)

    async def version_with_diff(
        self, model_id: int
    ) -> tuple[ModelDetailRow, MdlDocument, MdlDiff | None]:
        """详情页要能回答「这版改了什么」：草稿对比生效版，历史版对比上一版。"""
        row, document = await self.get_version(model_id)
        base: ModelDetailRow | None = None
        if row.status == "draft":
            base = await self._store.published(row.datasource_id)
        else:
            versions = await self._store.list_versions(row.datasource_id)
            previous = [item for item in versions if item.version < row.version]
            if previous:
                base = await self._store.version(max(previous, key=lambda item: item.version).id)
        if base is None or base.id == row.id:
            return row, document, diff_mdl(None, document)
        return row, document, diff_mdl(MdlDocument.model_validate(base.mdl), document)

    async def create_draft(
        self, payload: ModelCreate, operator: str
    ) -> tuple[ModelDetailRow, MdlDocument]:
        """建草稿：未给 MDL 时从当前生效版本复制，`changelog` 只作为草稿备注。"""
        existing = await self._store.draft(payload.datasource_id)
        if existing is not None:
            raise _conflict(
                "该数据源已有未发布的草稿，请先发布或删除",
                draft_id=existing.id,
                draft_version=existing.version,
            )
        if payload.mdl is not None:
            document = payload.mdl
            try:
                validate_mdl(document)
            except ValueError as exc:
                raise _invalid("MDL 校验未通过", [str(exc)]) from exc
        else:
            published = await self._store.published(payload.datasource_id)
            document = (
                MdlDocument.model_validate(published.mdl) if published else _empty_mdl()
            )
        model_id = await self._store.create_draft(
            payload.datasource_id, document.model_dump(mode="json")
        )
        await self._store.save_draft(
            model_id, document.model_dump(mode="json"), document.metrics, payload.changelog
        )
        row = await self._store.version(model_id)
        if row is None:  # pragma: no cover - 刚写入的行必然存在
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "草稿写入后读取失败")
        return row, document

    async def update_draft(
        self, model_id: int, payload: ModelUpdate
    ) -> tuple[ModelDetailRow, MdlDocument]:
        row = await self._require_draft(model_id)
        if payload.expected_version is not None and payload.expected_version != row.version:
            raise _conflict(
                "版本已变化，请刷新后重试",
                expected=payload.expected_version,
                current=row.version,
            )
        try:
            validate_mdl(payload.mdl)
        except ValueError as exc:
            raise _invalid("MDL 校验未通过", [str(exc)]) from exc
        await self._store.save_draft(
            model_id, payload.mdl.model_dump(mode="json"), payload.mdl.metrics
        )
        refreshed = await self._store.version(model_id)
        if refreshed is None:  # pragma: no cover
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "草稿写入后读取失败")
        return refreshed, payload.mdl

    async def publish(
        self,
        model_id: int,
        *,
        changelog: str,
        operator: str,
        expected_version: int | None = None,
    ) -> tuple[ModelDetailRow, MdlDocument, MdlDiff]:
        """发布：校验 → 归档旧版 → 置为 published → 派生指标/Join → 术语同步 → 审计。"""
        row = await self._store.version(model_id)
        if row is None:
            raise ApiError(404, "INVALID_ARGUMENT", "语义模型版本不存在")
        if row.status != "draft":
            raise _conflict("只有草稿可以发布", status=row.status, version=row.version)
        if not changelog.strip():
            raise _invalid("发布必须填写变更说明")

        published = await self._store.published(row.datasource_id)
        if (
            expected_version is not None
            and published is not None
            and published.version != expected_version
        ):
            raise _conflict(
                "当前生效版本已变化，请基于最新版本重新发布",
                expected=expected_version,
                current=published.version,
            )

        document = MdlDocument.model_validate(row.mdl)
        try:
            validate_mdl(document)
        except ValueError as exc:
            raise _invalid("MDL 校验未通过，不能发布", [str(exc)]) from exc

        paths = await self._validate_join_paths(model_id, document)
        diff = diff_mdl(
            MdlDocument.model_validate(published.mdl) if published else None, document
        )
        datasource_code = await self._store.datasource_code(row.datasource_id)
        audit_payload = {
            "event_id": uuid.uuid4().hex,
            "event": "semantic.publish",
            "operator": operator,
            "object": f"semantic:{datasource_code}",
            "model_version": row.version,
            "previous_version": published.version if published else None,
            "changed_metrics": changed_metric_codes(diff),
            "diff_total": diff.total,
            "diff_summary": changelog,
            "occurred_at": datetime.now(UTC).isoformat(),
        }
        await self._store.publish(
            model_id,
            operator=operator,
            changelog=changelog,
            metrics=document.metrics,
            join_paths=paths,
            synonyms=[(item.word, item.target) for item in document.synonyms],
            datasource_id=row.datasource_id,
            audit_payload=audit_payload,
        )
        self._cache.invalidate(datasource_code)
        refreshed = await self._store.version(model_id)
        if refreshed is None:  # pragma: no cover
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "发布后读取失败")
        return refreshed, document, diff

    async def rollback(
        self, model_id: int, *, changelog: str, operator: str
    ) -> tuple[ModelDetailRow, MdlDocument, MdlDiff, bool]:
        """回滚 = 把旧版本重新发布成新版本；内容已一致时幂等返回当前生效版本。"""
        target = await self._store.version(model_id)
        if target is None:
            raise ApiError(404, "INVALID_ARGUMENT", "语义模型版本不存在")
        published = await self._store.published(target.datasource_id)
        target_doc = MdlDocument.model_validate(target.mdl)
        if (
            published is not None
            and MdlDocument.model_validate(published.mdl) == target_doc
        ):
            return published, target_doc, MdlDiff(), False

        draft = await self._store.draft(target.datasource_id)
        if draft is not None:
            raise _conflict(
                "存在未发布的草稿，请先发布或删除后回滚",
                draft_id=draft.id,
                draft_version=draft.version,
            )
        new_id = await self._store.create_draft(
            target.datasource_id, target_doc.model_dump(mode="json")
        )
        await self._store.save_draft(
            new_id, target_doc.model_dump(mode="json"), target_doc.metrics
        )
        published_row, document, diff = await self.publish(
            new_id,
            changelog=changelog,
            operator=operator,
            expected_version=published.version if published else None,
        )
        return published_row, document, diff, True

    async def delete_draft(self, model_id: int) -> None:
        row = await self._require_draft(model_id)
        await self._store.delete_draft(row.id)

    # -- 指标 -------------------------------------------------------------

    async def list_metrics(
        self, datasource_id: int, model_id: int | None = None
    ) -> list[MetricRow]:
        target = model_id
        if target is None:
            published = await self._store.published(datasource_id)
            if published is None:
                return []
            target = published.id
        return await self._store.metrics(target)

    async def add_metric(self, payload: MetricCreate) -> MetricRow:
        """新增指标：只允许聚合片段；写入草稿，发布后才生效。"""
        document = await self._draft_document(payload.datasource_id)
        if any(metric.code == payload.code for metric in document.metrics):
            raise _conflict("指标编码已存在", code=payload.code)
        metric = self._metric_from_payload(payload, document)
        updated = document.model_copy(update={"metrics": [*document.metrics, metric]})
        return await self._save_metric_draft(payload.datasource_id, updated, metric)

    async def update_metric(
        self, datasource_id: int, code: str, payload: MetricCreate
    ) -> MetricRow:
        document = await self._draft_document(datasource_id)
        if payload.code != code:
            raise _invalid("不允许修改指标编码，请新增后停用旧指标")
        metric = self._metric_from_payload(payload, document)
        if not any(item.code == code for item in document.metrics):
            raise ApiError(404, "INVALID_ARGUMENT", "指标不存在")
        metrics = [metric if item.code == code else item for item in document.metrics]
        updated = document.model_copy(update={"metrics": metrics})
        return await self._save_metric_draft(datasource_id, updated, metric)

    async def delete_metric(self, datasource_id: int, code: str) -> None:
        document = await self._draft_document(datasource_id)
        if not any(item.code == code for item in document.metrics):
            raise ApiError(404, "INVALID_ARGUMENT", "指标不存在")
        updated = document.model_copy(
            update={"metrics": [item for item in document.metrics if item.code != code]}
        )
        draft = await self._store.draft(datasource_id)
        if draft is None:  # pragma: no cover - _draft_document 已确保存在
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "草稿状态异常")
        await self._store.save_draft(
            draft.id, updated.model_dump(mode="json"), updated.metrics
        )

    def _metric_from_payload(
        self, payload: MetricCreate, document: MdlDocument
    ) -> MdlMetric:
        try:
            validate_metric_expr(payload.expr)
        except ValueError as exc:
            raise _invalid("指标表达式不合规", [str(exc)]) from exc
        tables = {entity.table for entity in document.entities}
        unknown = sorted(set(payload.depends_tables) - tables)
        if unknown:
            raise _invalid("指标依赖了未声明的实体表", [f"未声明：{unknown}"])
        return MdlMetric(
            code=payload.code,
            name=payload.name,
            definition=payload.definition,
            expr=payload.expr,
            depends_tables=payload.depends_tables,
            unit=payload.unit,
        )

    async def _save_metric_draft(
        self, datasource_id: int, document: MdlDocument, metric: MdlMetric
    ) -> MetricRow:
        try:
            validate_mdl(document)
        except ValueError as exc:
            raise _invalid("MDL 校验未通过", [str(exc)]) from exc
        draft = await self._store.draft(datasource_id)
        if draft is None:  # pragma: no cover
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "草稿状态异常")
        await self._store.save_draft(
            draft.id, document.model_dump(mode="json"), document.metrics
        )
        rows = await self._store.metrics(draft.id)
        for row in rows:
            if row.code == metric.code:
                return row
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "指标写入后读取失败")

    # -- Join 路径 --------------------------------------------------------

    async def list_join_paths(
        self, datasource_id: int, model_id: int | None = None
    ) -> list[JoinPathRow]:
        target = model_id
        if target is None:
            published = await self._store.published(datasource_id)
            if published is None:
                return []
            target = published.id
        return await self._store.join_paths(target)

    async def add_join_path(self, payload: JoinPathCreate) -> JoinPathRow:
        document = await self._draft_document(payload.datasource_id)
        draft = await self._store.draft(payload.datasource_id)
        if draft is None:  # pragma: no cover
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "草稿状态异常")
        self._check_join_tables(payload, document)
        existing = await self._store.join_paths(draft.id)
        if any(
            row.left_table == payload.left_table
            and row.left_column == payload.left_column
            and row.right_table == payload.right_table
            and row.right_column == payload.right_column
            for row in existing
        ):
            raise _conflict(
                "该 Join 路径已存在",
                table=f"{payload.left_table}->{payload.right_table}",
            )
        paths = [
            JoinPathCreate(
                datasource_id=payload.datasource_id,
                left_table=row.left_table,
                left_column=row.left_column,
                right_table=row.right_table,
                right_column=row.right_column,
                join_type=row.join_type,  # type: ignore[arg-type]
                priority=row.priority,
                note=row.note,
            )
            for row in existing
        ]
        paths.append(payload)
        await self._store.save_join_paths(draft.id, paths)
        rows = await self._store.join_paths(draft.id)
        for row in rows:
            if (
                row.left_table == payload.left_table
                and row.left_column == payload.left_column
                and row.right_table == payload.right_table
                and row.right_column == payload.right_column
            ):
                return row
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "Join 路径写入后读取失败")

    async def delete_join_path(self, datasource_id: int, path_id: int) -> None:
        draft = await self._require_draft_of(datasource_id)
        await self._store.remove_join_path(draft.id, path_id)

    def _check_join_tables(self, payload: JoinPathCreate, document: MdlDocument) -> None:
        tables = {entity.table for entity in document.entities}
        missing = sorted({payload.left_table, payload.right_table} - tables)
        if missing:
            raise _invalid("Join 路径必须落在已声明实体表上", [f"未声明：{missing}"])

    async def _validate_join_paths(
        self, model_id: int, document: MdlDocument
    ) -> list[JoinPathCreate]:
        rows = await self._store.join_paths(model_id)
        paths = [
            JoinPathCreate(
                datasource_id=0,
                left_table=row.left_table,
                left_column=row.left_column,
                right_table=row.right_table,
                right_column=row.right_column,
                join_type=row.join_type,  # type: ignore[arg-type]
                priority=row.priority,
                note=row.note,
            )
            for row in rows
        ]
        tables = {entity.table for entity in document.entities}
        bad = sorted(
            {
                path.left_table
                for path in paths
                if path.left_table not in tables or path.right_table not in tables
            }
        )
        if bad:
            raise _invalid("Join 路径引用了未声明实体表，不能发布", bad)
        return paths

    # -- 术语 -------------------------------------------------------------

    async def list_terms(self, datasource_id: int, keyword: str | None = None) -> list[TermRow]:
        return await self._store.terms(datasource_id, keyword)

    async def save_term(self, payload: TermCreate) -> TermRow:
        """术语写入：同义词归一 + 指向必须能在已发布 MDL 里解析到对象。"""
        try:
            word, synonyms = normalize_term(payload.word, payload.synonyms)
        except ValueError as exc:
            raise _invalid("术语不合法", [str(exc)]) from exc
        prefix = f"{payload.target_type}:"
        if not payload.target_ref.startswith(prefix):
            raise _invalid("术语指向与类型不一致", [f"应为 {prefix}xxx"])
        published = await self._store.published(payload.datasource_id)
        document = (
            MdlDocument.model_validate(published.mdl) if published else _empty_mdl()
        )
        self._check_term_target(payload.target_type, payload.target_ref, document)
        return await self._store.save_term(
            datasource_id=payload.datasource_id,
            word=word,
            synonyms=synonyms,
            target_type=payload.target_type,
            target_ref=payload.target_ref,
            status=payload.status,
        )

    def _check_term_target(
        self, target_type: str, target_ref: str, document: MdlDocument
    ) -> None:
        _, _, ref = target_ref.partition(":")
        if target_type == "metric":
            if ref not in {metric.code for metric in document.metrics}:
                raise _invalid("术语指向的指标不存在", [ref])
            return
        if target_type == "table":
            if ref not in {entity.table for entity in document.entities}:
                raise _invalid("术语指向的表未在 MDL 声明", [ref])
            return
        table = ref.split(".", 1)[0] if "." in ref else ""
        if table not in {entity.table for entity in document.entities}:
            raise _invalid("术语指向的字段所属表未在 MDL 声明", [ref])

    async def delete_term(self, datasource_id: int, word: str) -> None:
        await self._store.remove_term(datasource_id, word)

    # -- 样例 -------------------------------------------------------------

    async def list_samples(
        self, datasource_id: int, table: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        return await self._store.samples(datasource_id, table, limit)

    async def validate_sample(self, payload: SampleQaCreate) -> SampleValidation:
        published = await self._store.published(payload.datasource_id)
        if published is None:
            return SampleValidation(ok=False, errors=["该数据源还没有已发布的语义模型"])
        document = MdlDocument.model_validate(published.mdl)
        declared = {entity.table for entity in document.entities}
        errors = validate_sample_sql(payload.sql_text, declared)
        unknown = sorted(set(payload.tables) - declared)
        if unknown:
            errors.append(f"样例声明的表未在 MDL 中：{unknown}")
        return SampleValidation(
            ok=not errors,
            errors=errors,
            tables=sorted(set(payload.tables) & declared),
        )

    async def add_sample(
        self, payload: SampleQaCreate, operator: str
    ) -> dict[str, Any]:
        """导入样例前先跑一次校验：不可执行或引用未声明表的样例不进库。"""
        result = await self.validate_sample(payload)
        if not result.ok:
            raise _invalid("样例校验未通过", result.errors)
        return await self._store.add_sample(
            {
                "datasource_id": payload.datasource_id,
                "question": payload.question,
                "sql_text": payload.sql_text,
                "tables": payload.tables,
                "difficulty": payload.difficulty,
                "source": payload.source,
                "created_by": operator,
            }
        )

    # -- 生成侧读取 -------------------------------------------------------

    async def published_mdl(self, datasource_code: str) -> CachedMdl | None:
        """召回/生成读取入口：先查 30 分钟缓存，未命中再读库。"""
        cached = self._cache.get(datasource_code)
        if cached is not None:
            return cached
        row = await self._store.published_by_code(datasource_code)
        if row is None:
            return None
        value = CachedMdl(
            version=f"v{row.version}", document=MdlDocument.model_validate(row.mdl)
        )
        self._cache.put(datasource_code, value)
        return value

    async def terms_for_code(self, datasource_code: str) -> list[TermRow]:
        """术语按数据源读取；生成前做术语归一用，不缓存（条目少、要求最新）。"""
        row = await self._store.published_by_code(datasource_code)
        if row is None:
            return []
        return await self._store.terms_by_datasource(row.datasource_id)

    # -- 内部 -------------------------------------------------------------

    async def _require_draft(self, model_id: int) -> ModelDetailRow:
        row = await self._store.version(model_id)
        if row is None:
            raise ApiError(404, "INVALID_ARGUMENT", "语义模型版本不存在")
        if row.status != "draft":
            raise _conflict("只有草稿可以修改", status=row.status, version=row.version)
        return row

    async def _require_draft_of(self, datasource_id: int) -> ModelDetailRow:
        draft = await self._store.draft(datasource_id)
        if draft is None:
            raise ApiError(404, "INVALID_ARGUMENT", "没有可编辑的草稿")
        return draft

    async def _draft_document(self, datasource_id: int) -> MdlDocument:
        """取草稿 MDL；没有草稿时从生效版本自动开一份，降低「改一个指标」的成本。"""
        draft = await self._store.draft(datasource_id)
        if draft is not None:
            return MdlDocument.model_validate(draft.mdl)
        published = await self._store.published(datasource_id)
        document = (
            MdlDocument.model_validate(published.mdl) if published else _empty_mdl()
        )
        model_id = await self._store.create_draft(
            datasource_id, document.model_dump(mode="json")
        )
        await self._store.save_draft(
            model_id, document.model_dump(mode="json"), document.metrics
        )
        return document