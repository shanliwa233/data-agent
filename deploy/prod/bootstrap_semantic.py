"""部署后一次性引导：同步数据源 Schema → 重建召回索引。

在 insightql 容器内执行（复用容器里的依赖与 KMS 环境）：

    docker compose exec -T insightql /app/.venv/bin/python - live_dw \
        < deploy/prod/bootstrap_semantic.py

为什么要单独跑：`datasource` 行由 SQL 直接插入，绕过了 `POST /datasources` 的
同步逻辑，`datasource_table/column` 快照是空的；而召回索引（表列 + 术语 + 样例
+ 低基数列取值）完全由这份快照驱动，不补这一步，问数会因为「没有 schema 上下文」
退回瞎猜，重建索引则直接 422。
"""

from __future__ import annotations

import asyncio
import sys

from app.core.config import get_settings
from app.core.db import build_engine, build_sessionmaker
from app.core.kms import LocalKms
from app.repositories import datasources as ds_repo
from app.retrieval.embedding import build_embedder
from app.retrieval.service import RecallEngine
from app.retrieval.vector_store import build_vector_store
from app.services.datasources import DatasourceService

CODE = sys.argv[1] if len(sys.argv) > 1 else "live_dw"


async def main() -> int:
    settings = get_settings()
    engine = build_engine(settings)
    factory = build_sessionmaker(engine)
    kms = LocalKms()
    store = None
    try:
        async with factory() as session:
            row = await ds_repo.get_by_code(session, CODE)
        if row is None:
            print(f"[sync] 数据源 {CODE} 不存在，先执行 ./deploy.sh migrate", flush=True)
            return 2

        diff = await DatasourceService(factory, kms).sync(row.id)
        print(
            f"[sync] 表 {diff.total_tables} / 列 {diff.total_columns}"
            f"（新增 {len(diff.added_tables)}，变更 {len(diff.changed_tables)}）",
            flush=True,
        )

        embedder = build_embedder(
            settings.embedding_base_url,
            settings.embedding_model,
            settings.embedding_dim,
            kms,
            settings.embedding_secret_ref,
        )
        store = build_vector_store(
            settings.vector_store, settings.milvus_uri, settings.embedding_dim
        )
        recall = RecallEngine(
            factory,
            embedder,
            store,
            kms,
            index_ttl_seconds=settings.recall_index_ttl_seconds,
            direct_threshold=settings.recall_direct_threshold,
            clarify_threshold=settings.recall_clarify_threshold,
        )
        stats = await recall.rebuild(CODE)
        print(
            f"[recall] 表 {stats.tables} 列 {stats.columns} 术语 {stats.terms}"
            f" 样例 {stats.examples} 列值 {stats.values} · "
            f"embedder={stats.embedder} store={stats.vector_store} "
            f"mdl=v{stats.mdl_version} {stats.duration_ms}ms",
            flush=True,
        )
        return 0
    finally:
        if store is not None:
            await store.close()
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))