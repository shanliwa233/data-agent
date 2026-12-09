#!/usr/bin/env python3
"""W6 召回索引全量重建：把 schema_doc / example_qa / col_value 三集合重写一遍。

与 API `POST /api/v1/recall/rebuild` 同一入口（RecallEngine.rebuild），
用于发版前刷新索引、术语扩充后回归。默认 datasource=live_dw。

注意：默认 embedding 未配置 HTTP 端点时走 local-hash，报告里的 embedder 字段会标明；
生产必须配置 EMBEDDING_BASE_URL 后再执行。

用法：
    python scripts/dev/w6-recall-rebuild.py
    python scripts/dev/w6-recall-rebuild.py --datasource live_dw
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend" / "insightql"))

from app.core.config import get_settings  # noqa: E402
from app.core.db import build_engine, build_sessionmaker  # noqa: E402
from app.core.kms import LocalKms  # noqa: E402
from app.retrieval.embedding import build_embedder  # noqa: E402
from app.retrieval.service import RecallEngine  # noqa: E402
from app.retrieval.vector_store import build_vector_store  # noqa: E402
from app.repositories.semantic import DbSemanticStore  # noqa: E402
from app.services.mdl_seed import ensure_semantic_seed  # noqa: E402
from app.services.semantic_service import SemanticService  # noqa: E402


async def main(code: str) -> int:
    settings = get_settings()
    engine = build_engine(settings)
    factory = build_sessionmaker(engine)
    store = build_vector_store(settings.vector_store, settings.milvus_uri, settings.embedding_dim)
    embedder = build_embedder(
        settings.embedding_base_url,
        settings.embedding_model,
        settings.embedding_dim,
        LocalKms(),
        settings.embedding_secret_ref,
    )
    try:
        sem_store = DbSemanticStore(factory)
        await ensure_semantic_seed(factory, SemanticService(sem_store), sem_store)
        recall = RecallEngine(
            factory,
            embedder,
            store,
            LocalKms(),
            index_ttl_seconds=settings.recall_index_ttl_seconds,
            direct_threshold=settings.recall_direct_threshold,
            clarify_threshold=settings.recall_clarify_threshold,
        )
        stats = await recall.rebuild(code)
        print(json.dumps(stats.__dict__, ensure_ascii=False, indent=2))
        print(
            f"重建完成：{stats.tables} 表 / {stats.columns} 列 / {stats.terms} 术语 / "
            f"{stats.examples} 样例 / {stats.values} 值；embedder={stats.embedder}"
        )
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--datasource", default="live_dw")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.datasource)))