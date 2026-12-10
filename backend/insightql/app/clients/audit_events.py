"""审计事件投递客户端：平台 outbox → 认证中心 `/api/v1/audit/events`。

批量上报；认证中心按 `event_id` 幂等去重。平台不直发 Kafka、不写 Loki（红线 8）。

两件事在这里做，不往上推：

1. **服务身份**：审计入口只认 `X-Service-Token`，平台后台任务没有用户令牌；
2. **字段归一化**：outbox 里的 payload 是业务口径（`status` / `error_code` / `datasource`），
   审计库要的是取证口径（`result` / `reason` / `object`），在出口处一次映射清楚，
   免得下游再猜字段含义。
"""

from __future__ import annotations

from typing import Any, Final

import httpx

from app.core.errors import ApiError

_HTTP_TIMEOUT_S: Final = 5.0

#: 业务状态 → 审计结论（审计表 result 列只有 8 字符，统一用这四个词）
_RESULT_MAP: Final[dict[str, str]] = {
    "success": "success",
    "succeeded": "success",
    "ok": "success",
    "done": "success",
    "failed": "failed",
    "failure": "failed",
    "error": "failed",
    "denied": "denied",
    "blocked": "blocked",
}


def _normalize(row: dict[str, Any]) -> dict[str, Any]:
    """把 outbox 一行摊平成审计库的一条事件；缺什么就留空，不编造。"""
    raw_result = str(row.get("result") or row.get("status") or "").lower()
    result = _RESULT_MAP.get(raw_result, "failed" if raw_result else "success")
    object_value = row.get("object") or row.get("resource") or row.get("datasource") or row.get("query_id")
    reason = row.get("reason") or row.get("error_code")
    ts = row.get("occurred_at") or row.get("ts") or row.get("created_at")
    return {
        "event_id": row.get("event_id"),
        "app": row.get("app") or "text2sql",
        "event": row.get("event"),
        "subject": row.get("subject") or row.get("sub"),
        "object": None if object_value is None else str(object_value),
        "result": result,
        "reason": None if reason is None else str(reason),
        "trace_id": row.get("trace_id"),
        "policy_hash": row.get("policy_hash"),
        "ts": ts,
        "ip": row.get("ip"),
        "ua": row.get("ua"),
    }


class AuditEventsClient:
    """对认证中心审计入口的唯一出口；失败抛 `ApiError(503)`，由 relay 退避重试。"""

    def __init__(
        self,
        base_url: str,
        service_token: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._token = service_token
        self._client = httpx.AsyncClient(
            timeout=_HTTP_TIMEOUT_S,
            transport=transport,
            headers={"X-Service-Token": service_token} if service_token else {},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def report_batch(self, events: list[dict[str, Any]]) -> None:
        """批量上报；200/202/207/409 都视为已受理，传输与 5xx 才抛错交回退避。"""
        payload = {"events": [_normalize(row) for row in events]}
        try:
            response = await self._client.post(f"{self._base}/audit/events", json=payload)
        except httpx.HTTPError as exc:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心暂不可用") from exc
        if response.status_code not in {200, 202, 207, 409}:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心拒绝了审计事件")

    async def fetch_stats(self, app: str = "text2sql", day: str | None = None) -> dict[str, Any]:
        """取审计库当日按事件聚合的条数，供每日对账；失败返回空，由对账侧记差异。"""
        params = {"app": app}
        if day:
            params["day"] = day
        try:
            response = await self._client.get(f"{self._base}/audit/stats", params=params)
        except httpx.HTTPError:
            return {"total": 0, "events": {}, "unavailable": True}
        if response.status_code != 200:
            return {"total": 0, "events": {}, "unavailable": True}
        body = response.json()
        events = body.get("events")
        return {
            "total": int(body.get("total") or 0),
            "events": events if isinstance(events, dict) else {},
            "unavailable": False,
        }