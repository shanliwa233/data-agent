"""W12 诊断脚本：给一个问题，打出流水线实际看到的表与列。

`column_miss` 到底是「模型选错列」还是「语义层压根没把需要的表/列喂进去」，
必须看召回结果，否则改 Prompt 就是猜。用法（在 `backend/insightql` 下）：

    .\.venv\Scripts\python.exe ..\..\scripts\dev\_probe-recall.py "昨天加购件数最多的 5 个场次是哪些？"

只读：不写库、不调模型。
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path

import httpx

from app.clients.authz import DataScope
from app.core.config import get_settings
from app.core.db import build_engine, build_sessionmaker
from app.core.kms import LocalKms
from app.retrieval.embedding import build_embedder
from app.retrieval.service import RecallEngine
from app.retrieval.vector_store import build_vector_store

API = "http://localhost:8080"


def _login() -> str:
    path = Path(__file__).with_name("w9-api-smoke.py")
    spec = importlib.util.spec_from_file_location("w9_smoke", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.login()


async def main(question: str) -> None:
    settings = get_settings()
    engine = build_engine(settings)
    sessionmaker = build_sessionmaker(engine)
    kms = LocalKms()
    recall_engine = RecallEngine(
        sessionmaker,
        build_embedder(
            settings.embedding_base_url,
            settings.embedding_model,
            settings.embedding_dim,
            kms,
            settings.embedding_secret_ref,
        ),
        build_vector_store(settings.vector_store, settings.milvus_uri, settings.embedding_dim),
        kms,
        index_ttl_seconds=settings.recall_index_ttl_seconds,
        direct_threshold=settings.recall_direct_threshold,
        clarify_threshold=settings.recall_clarify_threshold,
    )
    token = _login()
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(
            f"{API}/api/v1/datasources/1/scope",
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        payload = resp.json()
    scope = DataScope(
        datasource="live_dw",
        tables=payload.get("tables", ["*"]),
        row_filter=payload.get("row_filter"),
        deny_columns=payload.get("deny_columns", []),
        mask_columns=payload.get("mask_columns", {}),
        policy_hash=payload.get("policy_hash", ""),
        expires_in=payload.get("expires_in", 60),
    )
    recall = await recall_engine.link(question, scope)
    print(f"问题：{question}")
    print(f"召回 {recall.table_count} 张表 / {recall.column_count} 个列")
    for table in recall.tables:
        names = ", ".join(column.name for column in table.columns)
        print(f"- {table.name}（{table.comment}）: {names}")
    print(f"指标：{[m.code for m in recall.metrics]}")
    await engine.dispose()


if __name__ == "__main__":
    q = sys.argv[1] if len(sys.argv) > 1 else "昨天加购件数最多的 5 个场次是哪些？"
    asyncio.run(main(q))