"""认证中心鉴权客户端：权限点批量校验 + 数据范围，带 TTL ≤60s 的本地缓存。

红线 12：缓存 TTL 不超过 60s，且收到 `policy.changed` 必须主动失效；
红线 4：拿不到 `row_filter` / `policy_hash` 就拒绝执行，不降级成「无过滤」。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Final

import httpx

from app.core.config import Settings
from app.core.errors import ApiError

_HTTP_TIMEOUT_S: Final = 5.0


@dataclass(frozen=True)
class DataScope:
    """一次授权快照；`policy_hash` 缺失即视为授权失败。"""

    datasource: str
    tables: list[str]
    row_filter: str | None
    deny_columns: list[str]
    mask_columns: dict[str, str]
    policy_hash: str
    expires_in: int
    deny_tables: list[str] = field(default_factory=list)


@dataclass
class _CacheEntry:
    expires_at: float
    value: DataScope


@dataclass
class ScopeCache:
    """进程内缓存：单实例 P0 足够；多实例时改 Redis，键格式保持一致。"""

    ttl_seconds: int
    store: dict[tuple[str, str, str], _CacheEntry] = field(default_factory=dict)

    def get(self, key: tuple[str, str, str]) -> DataScope | None:
        entry = self.store.get(key)
        if entry is None:
            return None
        if entry.expires_at <= time.monotonic():
            self.store.pop(key, None)
            return None
        return entry.value

    def put(self, key: tuple[str, str, str], value: DataScope) -> None:
        self.store[key] = _CacheEntry(expires_at=time.monotonic() + self.ttl_seconds, value=value)

    def invalidate_all(self) -> int:
        count = len(self.store)
        self.store.clear()
        return count

    def invalidate_subject(self, sub: str) -> int:
        keys = [key for key in self.store if key[0] == sub]
        for key in keys:
            self.store.pop(key, None)
        return len(keys)


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"} if token else {}


def _require_str(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心返回缺少必要字段")
    return value


def _parse_scope(payload: dict[str, Any], datasource: str) -> DataScope:
    tables_raw = payload.get("tables")
    deny_raw = payload.get("deny_columns")
    mask_raw = payload.get("mask_columns")
    if not isinstance(tables_raw, list) or not isinstance(deny_raw, list):
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心返回的数据范围结构不正确")
    mask: dict[str, str] = {}
    if isinstance(mask_raw, dict):
        mask = {str(key): str(value) for key, value in mask_raw.items()}
    row_filter = payload.get("row_filter")
    deny_tables_raw = payload.get("deny_tables")
    deny_tables = (
        [str(item) for item in deny_tables_raw] if isinstance(deny_tables_raw, list) else []
    )
    return DataScope(
        datasource=datasource,
        tables=[str(item) for item in tables_raw],
        row_filter=str(row_filter) if isinstance(row_filter, str) and row_filter else None,
        deny_columns=[str(item) for item in deny_raw],
        mask_columns=mask,
        policy_hash=_require_str(payload, "policy_hash"),
        expires_in=int(payload.get("expires_in") or payload.get("ttl") or 60),
        deny_tables=deny_tables,
    )


class AuthzClient:
    """对认证中心的唯一出口；平台不自己算行级条件。"""

    def __init__(
        self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._base = settings.authz_api.rstrip("/")
        self._app = "text2sql"
        self._service_token = settings.internal_service_token.get_secret_value()
        self._cache = ScopeCache(ttl_seconds=min(settings.authz_cache_ttl, 60))
        self._client = httpx.AsyncClient(timeout=_HTTP_TIMEOUT_S, transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def batch_check(
        self, sub: str, checks: list[str], token: str = ""
    ) -> tuple[list[bool], str]:
        """一次网络往返校验多个权限点；失败即 503，不做「默认放行」。

        带上调用者自己的令牌：认证中心只允许校验令牌主体，平台不能替他人鉴权。
        """
        payload = {"sub": sub, "app": self._app, "checks": checks}
        try:
            response = await self._client.post(
                f"{self._base}/authz/batch-check", json=payload, headers=_bearer(token)
            )
        except httpx.HTTPError as exc:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心暂不可用，请稍后重试") from exc
        if response.status_code != 200:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心拒绝了鉴权请求")
        body = response.json()
        results = body.get("results")
        if not isinstance(results, list) or len(results) != len(checks):
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心返回的鉴权结果不完整")
        policy_hash = str(body.get("policy_hash") or "")
        return [bool(item) for item in results], policy_hash

    async def data_scope(
        self, sub: str, datasource: str, token: str = "", *, as_service: bool = False
    ) -> DataScope:
        """取数据范围：命中缓存直接返回；上游失败时只用未过期缓存，过期即拒绝。

        `as_service=True` 用于后台任务（看板订阅、导出）：没有用户令牌，改带
        `X-Service-Token` + `sub`，认证中心校验服务令牌后才替该用户求值。

        注意 `sub` 只在服务身份时才传：认证中心看到 `sub` 就只认服务令牌，
        用户令牌路径多传一个 `sub` 会被判成「替他人取范围」直接 403。
        """
        key = (sub, self._app, datasource)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        params = {"app": self._app, "datasource": datasource}
        if as_service:
            params["sub"] = sub
            headers = {"X-Service-Token": self._service_token}
        else:
            headers = _bearer(token)
        try:
            response = await self._client.get(
                f"{self._base}/data-scope", params=params, headers=headers
            )
        except httpx.HTTPError as exc:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心暂不可用，请稍后重试") from exc
        if response.status_code == 403:
            raise ApiError(403, "AUTHZ_DENIED", "当前账号没有该数据源的数据权限")
        if response.status_code != 200:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心拒绝了数据范围请求")
        scope = _parse_scope(response.json(), datasource)
        self._cache.put(key, scope)
        return scope

    def invalidate(self, app: str | None = None) -> int:
        """`policy.changed` / `role.changed` 到达时按应用全量失效，不做增量猜测。"""
        if app is None or app == self._app:
            return self._cache.invalidate_all()
        return 0

    @property
    def cached_entries(self) -> int:
        return len(self._cache.store)
