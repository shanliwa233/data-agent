"""语义层仓储：语义模型版本、指标、术语、Join 路径与样例的唯一 SQL 出口。

`semantic_model.mdl` 是口径真相；`metric` / `join_path` 是发布时由 MDL **派生**的读模型
（召回与选表用），不手工写两份。派生写入与状态流转在同一事务内完成。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.semantic import JoinPathCreate, MdlMetric

_MODEL_COLUMNS = """
    m.id, m.datasource_id, d.code AS datasource_code, m.version, m.status,
    m.changelog, m.published_by, m.published_at, m.created_at
"""

_COUNT_COLUMNS = """
    (SELECT COUNT(*) FROM t2sql.metric mc WHERE mc.semantic_model_id = m.id) AS metric_count,
    (SELECT COUNT(*) FROM t2sql.join_path jc WHERE jc.semantic_model_id = m.id) AS join_path_count
"""


@dataclass(frozen=True)
class ModelRow:
    """版本行；`mdl` 只在详情与发布路径加载。"""

    id: int
    datasource_id: int
    datasource_code: str | None
    version: int
    status: str
    changelog: str | None
    published_by: str | None
    published_at: datetime | None
    created_at: datetime
    metric_count: int = 0
    join_path_count: int = 0


@dataclass(frozen=True)
class ModelDetailRow(ModelRow):
    mdl: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MetricRow:
    id: int
    semantic_model_id: int
    code: str
    name: str
    definition: str
    expr: str
    depends_tables: list[str]
    unit: str | None
    status: int


@dataclass(frozen=True)
class TermRow:
    id: int
    datasource_id: int
    word: str
    synonyms: list[str]
    target_type: str
    target_ref: str
    status: int


@dataclass(frozen=True)
class JoinPathRow:
    id: int
    semantic_model_id: int
    left_table: str
    left_column: str
    right_table: str
    right_column: str
    join_type: str
    priority: int
    note: str | None


def _model(row: Any) -> ModelRow:
    return ModelRow(**cast(dict[str, Any], dict(row._mapping)))


async def list_semantic_datasources(session: AsyncSession) -> list[dict[str, Any]]:
    """语义页下拉：只回 id / code / name，不暴露连接与账号。"""
    rows = (
        await session.execute(
            text(
                """
                SELECT id, code, name
                FROM t2sql.datasource
                WHERE status = 1
                ORDER BY id
                """
            )
        )
    ).mappings().all()
    return [dict(row) for row in rows]


async def list_models(session: AsyncSession, datasource_id: int) -> list[ModelRow]:
    result = await session.execute(
        text(
            f"""
            SELECT {_MODEL_COLUMNS}, {_COUNT_COLUMNS}
            FROM t2sql.semantic_model m
            JOIN t2sql.datasource d ON d.id = m.datasource_id
            WHERE m.datasource_id = :datasource_id
            ORDER BY m.version DESC
            """
        ),
        {"datasource_id": datasource_id},
    )
    return [_model(row) for row in result.fetchall()]


async def get_model(session: AsyncSession, model_id: int) -> ModelDetailRow | None:
    result = await session.execute(
        text(
            f"""
            SELECT {_MODEL_COLUMNS}, {_COUNT_COLUMNS}, m.mdl
            FROM t2sql.semantic_model m
            JOIN t2sql.datasource d ON d.id = m.datasource_id
            WHERE m.id = :id
            """
        ),
        {"id": model_id},
    )
    row = result.first()
    if row is None:
        return None
    mapping = cast(dict[str, Any], dict(row._mapping))
    mdl = mapping.pop("mdl")
    if isinstance(mdl, str):
        mdl = json.loads(mdl)
    return ModelDetailRow(**mapping, mdl=cast(dict[str, Any], mdl))


async def get_draft(session: AsyncSession, datasource_id: int) -> ModelDetailRow | None:
    """取该数据源当前草稿：一个数据源同时只允许一个草稿，避免并行改口径。"""
    result = await session.execute(
        text(
            f"""
            SELECT {_MODEL_COLUMNS}, {_COUNT_COLUMNS}, m.mdl
            FROM t2sql.semantic_model m
            JOIN t2sql.datasource d ON d.id = m.datasource_id
            WHERE m.datasource_id = :datasource_id AND m.status = 'draft'
            ORDER BY m.version DESC
            LIMIT 1
            """
        ),
        {"datasource_id": datasource_id},
    )
    row = result.first()
    if row is None:
        return None
    mapping = cast(dict[str, Any], dict(row._mapping))
    mdl = mapping.pop("mdl")
    if isinstance(mdl, str):
        mdl = json.loads(mdl)
    return ModelDetailRow(**mapping, mdl=cast(dict[str, Any], mdl))


async def get_published(session: AsyncSession, datasource_id: int) -> ModelDetailRow | None:
    """取当前生效版本；召回与生成只认这一份。"""
    result = await session.execute(
        text(
            f"""
            SELECT {_MODEL_COLUMNS}, {_COUNT_COLUMNS}, m.mdl
            FROM t2sql.semantic_model m
            JOIN t2sql.datasource d ON d.id = m.datasource_id
            WHERE m.datasource_id = :datasource_id AND m.status = 'published'
            ORDER BY m.version DESC
            LIMIT 1
            """
        ),
        {"datasource_id": datasource_id},
    )
    row = result.first()
    if row is None:
        return None
    mapping = cast(dict[str, Any], dict(row._mapping))
    mdl = mapping.pop("mdl")
    if isinstance(mdl, str):
        mdl = json.loads(mdl)
    return ModelDetailRow(**mapping, mdl=cast(dict[str, Any], mdl))


async def next_version(session: AsyncSession, datasource_id: int) -> int:
    result = await session.execute(
        text(
            """
            SELECT COALESCE(MAX(version), 0) + 1
            FROM t2sql.semantic_model
            WHERE datasource_id = :datasource_id
            """
        ),
        {"datasource_id": datasource_id},
    )
    return int(result.scalar_one())


async def create_model(
    session: AsyncSession,
    *,
    datasource_id: int,
    version: int,
    mdl: dict[str, Any],
) -> int:
    result = await session.execute(
        text(
            """
            INSERT INTO t2sql.semantic_model (datasource_id, version, status, mdl)
            VALUES (:datasource_id, :version, 'draft', CAST(:mdl AS jsonb))
            RETURNING id
            """
        ),
        {
            "datasource_id": datasource_id,
            "version": version,
            "mdl": json.dumps(mdl, ensure_ascii=False),
        },
    )
    return int(result.scalar_one())


async def update_model_mdl(
    session: AsyncSession, model_id: int, mdl: dict[str, Any], changelog: str | None = None
) -> None:
    await session.execute(
        text(
            """
            UPDATE t2sql.semantic_model
            SET mdl = CAST(:mdl AS jsonb), changelog = COALESCE(:changelog, changelog)
            WHERE id = :id AND status = 'draft'
            """
        ),
        {
            "id": model_id,
            "mdl": json.dumps(mdl, ensure_ascii=False),
            "changelog": changelog,
        },
    )


async def publish_model(
    session: AsyncSession, model_id: int, *, operator: str, changelog: str
) -> None:
    """归档同数据源其他生效版本，再把本条置为 published（同一事务）。"""
    await session.execute(
        text(
            """
            UPDATE t2sql.semantic_model
            SET status = 'archived'
            WHERE id <> :id
              AND status = 'published'
              AND datasource_id = (SELECT datasource_id FROM t2sql.semantic_model WHERE id = :id)
            """
        ),
        {"id": model_id},
    )
    await session.execute(
        text(
            """
            UPDATE t2sql.semantic_model
            SET status = 'published', changelog = :changelog, published_by = :operator,
                published_at = now()
            WHERE id = :id AND status = 'draft'
            """
        ),
        {"id": model_id, "changelog": changelog, "operator": operator},
    )


async def replace_metrics(
    session: AsyncSession, model_id: int, metrics: list[MdlMetric]
) -> None:
    """按 MDL 重写派生指标行；发布与草稿编辑都走这里，保证只有一份口径。"""
    await session.execute(
        text("DELETE FROM t2sql.metric WHERE semantic_model_id = :id"), {"id": model_id}
    )
    if not metrics:
        return
    await session.execute(
        text(
            """
            INSERT INTO t2sql.metric (
                semantic_model_id, code, name, definition, expr, depends_tables, unit, status
            ) VALUES (
                :model_id, :code, :name, :definition, :expr, :depends_tables, :unit, 1
            )
            """
        ),
        [
            {
                "model_id": model_id,
                "code": metric.code,
                "name": metric.name,
                "definition": metric.definition,
                "expr": metric.expr,
                "depends_tables": metric.depends_tables,
                "unit": metric.unit,
            }
            for metric in metrics
        ],
    )


async def replace_join_paths(
    session: AsyncSession, model_id: int, paths: list[JoinPathCreate]
) -> None:
    await session.execute(
        text("DELETE FROM t2sql.join_path WHERE semantic_model_id = :id"), {"id": model_id}
    )
    if not paths:
        return
    await session.execute(
        text(
            """
            INSERT INTO t2sql.join_path (
                semantic_model_id, left_table, left_column, right_table, right_column,
                join_type, priority, note
            ) VALUES (
                :model_id, :left_table, :left_column, :right_table, :right_column,
                :join_type, :priority, :note
            )
            """
        ),
        [
            {
                "model_id": model_id,
                "left_table": path.left_table,
                "left_column": path.left_column,
                "right_table": path.right_table,
                "right_column": path.right_column,
                "join_type": path.join_type,
                "priority": path.priority,
                "note": path.note,
            }
            for path in paths
        ],
    )


async def list_metrics(session: AsyncSession, model_id: int) -> list[MetricRow]:
    result = await session.execute(
        text(
            """
            SELECT id, semantic_model_id, code, name, definition, expr, depends_tables, unit, status
            FROM t2sql.metric
            WHERE semantic_model_id = :id
            ORDER BY code
            """
        ),
        {"id": model_id},
    )
    return [MetricRow(**cast(dict[str, Any], dict(row._mapping))) for row in result.fetchall()]


async def list_join_paths(session: AsyncSession, model_id: int) -> list[JoinPathRow]:
    result = await session.execute(
        text(
            """
            SELECT id, semantic_model_id, left_table, left_column, right_table, right_column,
                   join_type, priority, note
            FROM t2sql.join_path
            WHERE semantic_model_id = :id
            ORDER BY priority, left_table, right_table
            """
        ),
        {"id": model_id},
    )
    return [JoinPathRow(**cast(dict[str, Any], dict(row._mapping))) for row in result.fetchall()]


async def delete_join_path(session: AsyncSession, model_id: int, path_id: int) -> None:
    await session.execute(
        text("DELETE FROM t2sql.join_path WHERE semantic_model_id = :id AND id = :path_id"),
        {"id": model_id, "path_id": path_id},
    )


async def list_effective_join_paths(
    session: AsyncSession, datasource_id: int
) -> list[JoinPathRow]:
    """取最近一版有 Join 路径的模型：发布链路上历史版本可能未带路径。"""
    result = await session.execute(
        text(
            """
            SELECT jp.id, jp.semantic_model_id, jp.left_table, jp.left_column,
                   jp.right_table, jp.right_column, jp.join_type, jp.priority, jp.note
            FROM t2sql.join_path jp
            JOIN t2sql.semantic_model m ON m.id = jp.semantic_model_id
            WHERE jp.semantic_model_id = (
                SELECT jp2.semantic_model_id
                FROM t2sql.join_path jp2
                JOIN t2sql.semantic_model m2 ON m2.id = jp2.semantic_model_id
                WHERE m2.datasource_id = :datasource_id
                ORDER BY m2.version DESC
                LIMIT 1
            )
            ORDER BY jp.priority, jp.left_table, jp.right_table
            """
        ),
        {"datasource_id": datasource_id},
    )
    return [JoinPathRow(**cast(dict[str, Any], dict(row._mapping))) for row in result.fetchall()]


async def list_terms(
    session: AsyncSession, datasource_id: int, keyword: str | None = None
) -> list[TermRow]:
    """术语列表：按标准词与同义词模糊匹配，供「按表/按词」检索。"""
    result = await session.execute(
        text(
            """
            SELECT id, datasource_id, word, synonyms, target_type, target_ref, status
            FROM t2sql.term
            WHERE datasource_id = :datasource_id
              AND (
                CAST(:keyword AS text) IS NULL OR word ILIKE :pattern
                OR EXISTS (SELECT 1 FROM unnest(synonyms) AS s WHERE s ILIKE :pattern)
                OR target_ref ILIKE :pattern
              )
            ORDER BY word
            """
        ),
        {
            "datasource_id": datasource_id,
            "keyword": keyword,
            "pattern": f"%{keyword}%" if keyword else None,
        },
    )
    return [TermRow(**cast(dict[str, Any], dict(row._mapping))) for row in result.fetchall()]


async def upsert_term(
    session: AsyncSession,
    *,
    datasource_id: int,
    word: str,
    synonyms: list[str],
    target_type: str,
    target_ref: str,
    status: int,
) -> TermRow:
    result = await session.execute(
        text(
            """
            INSERT INTO t2sql.term (datasource_id, word, synonyms, target_type, target_ref, status)
            VALUES (:datasource_id, :word, :synonyms, :target_type, :target_ref, :status)
            ON CONFLICT (datasource_id, word) DO UPDATE
            SET synonyms = EXCLUDED.synonyms,
                target_type = EXCLUDED.target_type,
                target_ref = EXCLUDED.target_ref,
                status = EXCLUDED.status
            RETURNING id, datasource_id, word, synonyms, target_type, target_ref, status
            """
        ),
        {
            "datasource_id": datasource_id,
            "word": word,
            "synonyms": synonyms,
            "target_type": target_type,
            "target_ref": target_ref,
            "status": status,
        },
    )
    return TermRow(**cast(dict[str, Any], dict(result.mappings().one())))


async def delete_term(session: AsyncSession, datasource_id: int, word: str) -> None:
    await session.execute(
        text("DELETE FROM t2sql.term WHERE datasource_id = :datasource_id AND word = :word"),
        {"datasource_id": datasource_id, "word": word},
    )


async def sync_terms_from_synonyms(
    session: AsyncSession, datasource_id: int, synonyms: list[tuple[str, str]]
) -> None:
    """把 MDL 同义词同步为术语行（只补不删：人工维护的口语词不能被发布覆盖掉）。"""
    if not synonyms:
        return
    await session.execute(
        text(
            """
            INSERT INTO t2sql.term (datasource_id, word, synonyms, target_type, target_ref, status)
            VALUES (
                :datasource_id, :word,
                ARRAY[]::text[],
                split_part(:target, ':', 1),
                :target,
                1
            )
            ON CONFLICT (datasource_id, word) DO UPDATE
            SET target_type = EXCLUDED.target_type, target_ref = EXCLUDED.target_ref
            """
        ),
        [
            {"datasource_id": datasource_id, "word": word, "target": target}
            for word, target in synonyms
        ],
    )


async def list_samples(
    session: AsyncSession,
    datasource_id: int,
    table: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                """
                SELECT id, datasource_id, question, sql_text, tables, difficulty, source,
                       enabled, created_by, created_at
                FROM t2sql.sample_qa
                WHERE datasource_id = :datasource_id
                  AND (CAST(:table_name AS text) IS NULL
                       OR CAST(:table_name AS text) = ANY(tables))
                ORDER BY id DESC
                LIMIT :limit
                """
            ),
            {"datasource_id": datasource_id, "table_name": table, "limit": limit},
        )
    ).mappings().all()
    return [dict(row) for row in rows]


async def insert_sample(
    session: AsyncSession, payload: dict[str, Any]
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """
                INSERT INTO t2sql.sample_qa (
                    datasource_id, question, sql_text, tables, difficulty, source,
                    enabled, created_by
                ) VALUES (
                    :datasource_id, :question, :sql_text, :tables, :difficulty, :source,
                    true, :created_by
                )
                RETURNING id, datasource_id, question, sql_text, tables, difficulty, source,
                          enabled, created_by, created_at
                """
            ),
            payload,
        )
    ).mappings().one()
    return dict(row)


async def insert_audit_event(
    session: AsyncSession, event_id: str, payload: dict[str, Any]
) -> None:
    """语义发布审计与状态流转同事务写 outbox（红线 8）。"""
    await session.execute(
        text(
            """
            INSERT INTO t2sql.audit_outbox (event_id, payload, status)
            VALUES (:event_id, CAST(:payload AS jsonb), 'pending')
            ON CONFLICT (event_id) DO NOTHING
            """
        ),
        {"event_id": event_id, "payload": json.dumps(payload, ensure_ascii=False)},
    )


class DbSemanticStore:
    """把上面的仓储函数组装成**事务级**操作，供服务层调用。

    每个方法自带 session 与 commit：发布要「状态流转 + 指标/Join 派生 + 术语同步 + 审计」
    同事务，拆开就会出现「发了版但审计没留痕」。
    """

    def __init__(self, session_factory: Any) -> None:
        self._factory = session_factory

    async def datasource_code(self, datasource_id: int) -> str:
        async with self._factory() as session:
            result = await session.execute(
                text("SELECT code FROM t2sql.datasource WHERE id = :id"),
                {"id": datasource_id},
            )
            code = result.scalar_one_or_none()
        if code is None:
            raise LookupError(f"数据源不存在：{datasource_id}")
        return str(code)

    async def list_versions(self, datasource_id: int) -> list[ModelRow]:
        async with self._factory() as session:
            return await list_models(session, datasource_id)

    async def datasources(self) -> list[dict[str, Any]]:
        async with self._factory() as session:
            return await list_semantic_datasources(session)

    async def version(self, model_id: int) -> ModelDetailRow | None:
        async with self._factory() as session:
            return await get_model(session, model_id)

    async def draft(self, datasource_id: int) -> ModelDetailRow | None:
        async with self._factory() as session:
            return await get_draft(session, datasource_id)

    async def published(self, datasource_id: int) -> ModelDetailRow | None:
        async with self._factory() as session:
            return await get_published(session, datasource_id)

    async def published_by_code(self, datasource_code: str) -> ModelDetailRow | None:
        async with self._factory() as session:
            result = await session.execute(
                text("SELECT id FROM t2sql.datasource WHERE code = :code"),
                {"code": datasource_code},
            )
            datasource_id = result.scalar_one_or_none()
            if datasource_id is None:
                return None
            return await get_published(session, int(datasource_id))

    async def create_draft(self, datasource_id: int, mdl: dict[str, Any]) -> int:
        async with self._factory() as session:
            version = await next_version(session, datasource_id)
            model_id = await create_model(
                session, datasource_id=datasource_id, version=version, mdl=mdl
            )
            await session.commit()
        return model_id

    async def save_draft(
        self,
        model_id: int,
        mdl: dict[str, Any],
        metrics: list[MdlMetric],
        changelog: str | None = None,
    ) -> None:
        async with self._factory() as session:
            await update_model_mdl(session, model_id, mdl, changelog)
            await replace_metrics(session, model_id, metrics)
            await session.commit()

    async def delete_draft(self, model_id: int) -> None:
        async with self._factory() as session:
            await session.execute(
                text("DELETE FROM t2sql.metric WHERE semantic_model_id = :id"), {"id": model_id}
            )
            await session.execute(
                text("DELETE FROM t2sql.join_path WHERE semantic_model_id = :id"),
                {"id": model_id},
            )
            await session.execute(
                text("DELETE FROM t2sql.semantic_model WHERE id = :id AND status = 'draft'"),
                {"id": model_id},
            )
            await session.commit()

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
        async with self._factory() as session:
            await publish_model(session, model_id, operator=operator, changelog=changelog)
            await replace_metrics(session, model_id, metrics)
            await replace_join_paths(session, model_id, join_paths)
            await sync_terms_from_synonyms(session, datasource_id, synonyms)
            await insert_audit_event(session, str(audit_payload["event_id"]), audit_payload)
            await session.commit()

    async def metrics(self, model_id: int) -> list[MetricRow]:
        async with self._factory() as session:
            return await list_metrics(session, model_id)

    async def join_paths(self, model_id: int) -> list[JoinPathRow]:
        async with self._factory() as session:
            return await list_join_paths(session, model_id)

    async def save_join_paths(self, model_id: int, paths: list[JoinPathCreate]) -> None:
        async with self._factory() as session:
            await replace_join_paths(session, model_id, paths)
            await session.commit()

    async def remove_join_path(self, model_id: int, path_id: int) -> None:
        async with self._factory() as session:
            await delete_join_path(session, model_id, path_id)
            await session.commit()

    async def terms_by_datasource(self, datasource_id: int) -> list[TermRow]:
        async with self._factory() as session:
            return await list_terms(session, datasource_id)

    async def terms(self, datasource_id: int, keyword: str | None = None) -> list[TermRow]:
        async with self._factory() as session:
            return await list_terms(session, datasource_id, keyword)

    async def save_term(self, **kwargs: Any) -> TermRow:
        async with self._factory() as session:
            row = await upsert_term(session, **kwargs)
            await session.commit()
        return row

    async def remove_term(self, datasource_id: int, word: str) -> None:
        async with self._factory() as session:
            await delete_term(session, datasource_id, word)
            await session.commit()

    async def samples(
        self, datasource_id: int, table: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        async with self._factory() as session:
            return await list_samples(session, datasource_id, table, limit)

    async def add_sample(self, payload: dict[str, Any]) -> dict[str, Any]:
        async with self._factory() as session:
            row = await insert_sample(session, payload)
            await session.commit()
        return row