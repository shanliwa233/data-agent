"""向量存储端口：Milvus 三集合 + 内存兜底。

- collection 名固定 `schema_doc` / `example_qa` / `col_value`（C-04）；
- 过滤条件只允许 `datasource_id` 与标量字段等值，不做表达式拼接，
  避免把用户输入拼进 Milvus filter；
- Milvus 未启用、依赖缺失或连接失败时退内存实现，`mode='memory'`，
  调用方据此下调置信度（docs/03 §8 降级矩阵）。
"""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Protocol, cast

logger = logging.getLogger(__name__)

SCHEMA_DOC: Final = "schema_doc"
EXAMPLE_QA: Final = "example_qa"
COL_VALUE: Final = "col_value"
COLLECTIONS: Final[tuple[str, ...]] = (SCHEMA_DOC, EXAMPLE_QA, COL_VALUE)


@dataclass(frozen=True)
class VectorDoc:
    """一条待写入的检索文档：`payload` 只放标量与短数组，不放结果集。"""

    doc_id: str
    text: str
    vector: tuple[float, ...]
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SearchHit:
    doc_id: str
    score: float
    text: str
    payload: dict[str, Any]


class VectorStore(Protocol):
    mode: str

    async def replace(self, collection: str, docs: Sequence[VectorDoc]) -> None: ...

    async def search(
        self,
        collection: str,
        vector: Sequence[float],
        top_k: int,
        where: dict[str, Any] | None = None,
    ) -> list[SearchHit]: ...

    async def count(self, collection: str) -> int: ...

    async def close(self) -> None: ...


def cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=False))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def _matches(payload: dict[str, Any], where: dict[str, Any] | None) -> bool:
    if not where:
        return True
    for key, expected in where.items():
        actual = payload.get(key)
        if isinstance(expected, (list, tuple, set)):
            if actual not in expected:
                return False
        elif isinstance(actual, list):
            if expected not in actual:
                return False
        elif actual != expected:
            return False
    return True


class MemoryVectorStore:
    """进程内存实现：启动即建、重启重放；规模在百级文档时可接受。"""

    mode = "memory"

    def __init__(self) -> None:
        self._data: dict[str, list[VectorDoc]] = {name: [] for name in COLLECTIONS}

    async def replace(self, collection: str, docs: Sequence[VectorDoc]) -> None:
        self._data[collection] = list(docs)

    async def search(
        self,
        collection: str,
        vector: Sequence[float],
        top_k: int,
        where: dict[str, Any] | None = None,
    ) -> list[SearchHit]:
        hits = [
            SearchHit(
                doc_id=doc.doc_id,
                score=cosine(vector, doc.vector),
                text=doc.text,
                payload=doc.payload,
            )
            for doc in self._data.get(collection, [])
            if _matches(doc.payload, where)
        ]
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[:top_k]

    async def count(self, collection: str) -> int:
        return len(self._data.get(collection, []))

    async def close(self) -> None:
        self._data = {name: [] for name in COLLECTIONS}


class MilvusVectorStore:
    """Milvus 2.5 standalone 实现；只在 `VECTOR_STORE=milvus/auto` 且可连时启用。

    用 `MilvusClient` 的快捷建表：主键 `doc_id`、向量字段 `vector`、标量字段
    `datasource_id` / `payload`（JSON 字符串）。连接失败抛 `RuntimeError`，
    由工厂捕获后退内存实现。
    """

    mode = "milvus"

    def __init__(self, uri: str, dim: int) -> None:
        try:
            from pymilvus import MilvusClient  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - 依赖缺失只在部署时发生
            raise RuntimeError("pymilvus 未安装") from exc
        self._client = MilvusClient(uri=uri)
        self._dim = dim
        self._ready: set[str] = set()

    def _ensure(self, collection: str) -> None:
        if collection in self._ready:
            return
        if self._client.has_collection(collection):
            self._client.load_collection(collection)
        else:
            self._client.create_collection(
                collection_name=collection,
                dimension=self._dim,
                primary_field_name="doc_id",
                id_type="string",
                max_length=128,
                vector_field_name="vector",
                metric_type="COSINE",
                auto_id=False,
                enable_dynamic_field=True,
            )
        self._ready.add(collection)

    async def replace(self, collection: str, docs: Sequence[VectorDoc]) -> None:
        self._ensure(collection)
        self._client.delete(collection_name=collection, filter="doc_id != ''")
        if not docs:
            return
        rows = [
            {
                "doc_id": doc.doc_id,
                "vector": list(doc.vector),
                "text": doc.text,
                "datasource_id": int(doc.payload.get("datasource_id", 0)),
                "payload": json.dumps(doc.payload, ensure_ascii=False),
            }
            for doc in docs
        ]
        self._client.insert(collection_name=collection, data=rows)
        self._client.flush(collection_name=collection)

    async def search(
        self,
        collection: str,
        vector: Sequence[float],
        top_k: int,
        where: dict[str, Any] | None = None,
    ) -> list[SearchHit]:
        self._ensure(collection)
        filter_expr = ""
        if where and isinstance(where.get("datasource_id"), int):
            filter_expr = f"datasource_id == {int(where['datasource_id'])}"
        results = self._client.search(
            collection_name=collection,
            data=[list(vector)],
            limit=top_k,
            output_fields=["text", "payload"],
            filter=filter_expr,
        )
        hits: list[SearchHit] = []
        for row in results[0]:
            entity = cast(dict[str, Any], row.get("entity", {}))
            try:
                payload = json.loads(str(entity.get("payload", "{}")))
            except json.JSONDecodeError:
                payload = {}
            if not _matches(payload, where):
                continue
            hits.append(
                SearchHit(
                    doc_id=str(row.get("id", "")),
                    score=float(row.get("distance", 0.0)),
                    text=str(entity.get("text", "")),
                    payload=cast(dict[str, Any], payload),
                )
            )
        return hits

    async def count(self, collection: str) -> int:
        self._ensure(collection)
        result = self._client.query(
            collection_name=collection, filter="doc_id != ''", output_fields=["count(*)"]
        )
        if not result:
            return 0
        return int(cast(dict[str, Any], result[0]).get("count(*)", 0))

    async def close(self) -> None:
        self._client.close()


def build_vector_store(mode: str, uri: str, dim: int) -> VectorStore:
    """`auto` 尝试 Milvus，失败即退内存并打日志；`memory` 不尝试连接。"""
    normalized = mode.strip().lower() or "auto"
    if normalized == "memory":
        return MemoryVectorStore()
    try:
        return MilvusVectorStore(uri, dim)
    except Exception as exc:
        if normalized == "milvus":
            logger.warning(
                "Milvus 连接失败，降级内存索引", extra={"event": "recall.milvus_fallback"}
            )
            logger.debug("milvus init error", exc_info=exc)
            return MemoryVectorStore()
        logger.info("Milvus 不可用，使用内存索引", extra={"event": "recall.memory_mode"})
        return MemoryVectorStore()