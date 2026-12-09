"""审计事件投递客户端：平台 outbox → 认证中心 `/api/v1/audit/events`。

批量上报；认证中心按 `event_id` 幂等去重。平台不直发 Kafka、不写 Loki（红线 8）。
"""

from __future__ import annotations

from typing import Any, Final

import httpx

_HTTP_TIMEOUT_S: Final = 5.0


class AuditEventsClient:
    """对认证中心审计入口的唯一出口；失败抛 `ApiError(503)`，由 relay 退避重试。"""

    def __init__(self, base_url: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._base = base_url.rstrip("/")
        self._client = httpx.AsyncClient(timeout=_HTTP_TIMEOUT_S, transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def report_batch(self, events: list[dict[str, Any]]) -> None:
        """批量上报；409/202 都视为已受理，传输与 5xx 才抛错交回退避。"""
        try:
            response = await self._client.post(
                f"{self._base}/audit/events", json={"events": events}
            )
        except httpx.HTTPError as exc:
            from app.core.errors import ApiError

            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心暂不可用") from exc
        if response.status_code not in {200, 202, 207, 409}:
            from app.core.errors import ApiError

            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心拒绝了审计事件")
