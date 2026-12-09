"""Embedding 端口：HTTP（bge-m3，OpenAI 兼容）与本地哈希兜底。

设计约束：
- 向量只用于召回，不进 `query_log`，不落日志（红线 11）；
- 端点、模型名、维度只从配置读；Key 只从 KMS 引用解析，代码不内置密钥；
- HTTP 失败不静默返回空向量：由上层决定「降级关键词」还是「失败」，
  上层必须把 `mode` 变化记进召回结果，让置信度随之下调。
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from itertools import pairwise
from typing import Final, Protocol

import httpx

from app.core.errors import ApiError
from app.core.kms import LocalKms

_TOKEN_RE: Final = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]")
_DEFAULT_DIM: Final = 512
_HTTP_TIMEOUT_S: Final = 10.0


class Embedder(Protocol):
    """文本向量化端口；`mode` 会写进召回状态，便于判断是否降级。"""

    mode: str
    dim: int

    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...

    async def aclose(self) -> None: ...


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [value / norm for value in vector]


def _features(text: str) -> list[str]:
    """中文按字 + 二元组，英文按词与下划线片段；大小写不敏感。"""
    tokens = _TOKEN_RE.findall(text.lower())
    bigrams = [f"{first}{second}" for first, second in pairwise(tokens)]
    return tokens + bigrams


class HashEmbedder:
    """本地确定性向量：blake2b 哈希到固定桶，带符号累加后 L2 归一。

    只用于没有 Embedding 服务时把链路跑通；检索质量等同「词面相似度」，
    不能拿它冒充语义召回，召回结果会带 `embedder=local-hash`。
    """

    mode = "local-hash"

    def __init__(self, dim: int = _DEFAULT_DIM) -> None:
        if dim < 64:
            raise ValueError("哈希向量维度不得小于 64")
        self.dim = dim

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        for feature in _features(text):
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[bucket] += sign
        return _normalize(vector)

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    async def aclose(self) -> None:
        return None


class HttpEmbedder:
    """OpenAI 兼容 `/embeddings` 客户端（bge-m3 / qwen embedding 均可）。"""

    mode = "http"

    def __init__(
        self,
        base_url: str,
        model: str,
        dim: int,
        kms: LocalKms | None = None,
        secret_ref: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not base_url:
            raise ValueError("Embedding 端点不能为空")
        self._base = base_url.rstrip("/")
        self._model = model
        self.dim = dim
        self._kms = kms
        self._secret_ref = secret_ref
        self._client = httpx.AsyncClient(timeout=_HTTP_TIMEOUT_S, transport=transport)

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if not self._secret_ref:
            return headers
        if self._kms is None:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "Embedding 凭据解析器未初始化")
        headers["Authorization"] = f"Bearer {self._kms.resolve_secret(self._secret_ref)}"
        return headers

    async def aclose(self) -> None:
        await self._client.aclose()

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            response = await self._client.post(
                f"{self._base}/embeddings",
                json={"model": self._model, "input": list(texts)},
                headers=self._headers(),
            )
        except httpx.HTTPError as exc:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "Embedding 服务暂不可用") from exc
        if response.status_code not in {200, 201}:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "Embedding 服务返回异常")
        try:
            rows = sorted(response.json()["data"], key=lambda item: int(item["index"]))
            vectors = [
                _normalize([float(value) for value in row["embedding"]]) for row in rows
            ]
        except (KeyError, TypeError, ValueError) as exc:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "Embedding 返回结构不正确") from exc
        if len(vectors) != len(texts):
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "Embedding 返回条数与输入不一致")
        for vector in vectors:
            if len(vector) != self.dim:
                raise ApiError(
                    503,
                    "UPSTREAM_UNAVAILABLE",
                    "Embedding 维度与配置不一致，请检查 EMBEDDING_DIM",
                )
        return vectors


def build_embedder(
    base_url: str,
    model: str,
    dim: int,
    kms: LocalKms | None = None,
    secret_ref: str | None = None,
) -> Embedder:
    """端点为空即本地哈希兜底；有端点走 HTTP，失败由调用方降级。"""
    if base_url.strip():
        return HttpEmbedder(base_url.strip(), model, dim, kms, secret_ref)
    return HashEmbedder(dim)