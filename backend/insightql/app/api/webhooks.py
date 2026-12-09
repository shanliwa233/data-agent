"""认证中心事件订阅：收到 `policy.changed` / `role.changed` 立即清空鉴权缓存。

路径按契约放在 `/webhooks`（不在 /api/v1 下，走共享密钥而不是用户令牌）。
"""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Header, Request
from pydantic import BaseModel, Field

from app.clients.authz import AuthzClient
from app.core.config import Settings
from app.core.errors import ApiError

router = APIRouter(tags=["webhooks"])


class WebhookEvent(BaseModel):
    """认证中心推送的事件：只关心类型与 app，不消费业务载荷。"""

    event: str = Field(description="事件类型：policy.changed / role.changed / user.disabled")
    app: str | None = Field(default=None, description="受影响应用编码")
    policy_hash: str | None = None


@router.post("/webhooks", summary="接收认证中心事件并失效鉴权缓存")
async def receive_event(
    payload: WebhookEvent,
    request: Request,
    x_webhook_token: str = Header(default=""),
) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    if settings.webhook_token and not hmac.compare_digest(x_webhook_token, settings.webhook_token):
        raise ApiError(403, "AUTHZ_DENIED", "事件订阅校验失败")
    authz: AuthzClient | None = getattr(request.app.state, "authz", None)
    if authz is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "鉴权客户端未初始化")
    if payload.event in {"policy.changed", "role.changed"}:
        cleared = authz.invalidate(payload.app)
        return {"event": payload.event, "cleared": cleared}
    return {"event": payload.event, "cleared": 0}
