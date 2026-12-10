"""trace 与鉴权中间件：/api/v1/** 统一 401 入口，未登录不进业务代码。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from anyio import to_thread
from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.propagate import extract
from opentelemetry.trace import SpanKind
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import ApiError, error_response
from app.core.security import JwtVerifier
from app.core.telemetry import get_tracer

#: 唯一不需要 Bearer 的业务路径：小程序登录本身就是「换令牌」，还没令牌可带
_PUBLIC_API_PATHS = frozenset(
    {"/api/v1/openapi.json", "/api/v1/mp/login", "/api/v1/mp/refresh"}
)


@dataclass(frozen=True)
class AuthContext:
    """已验签的调用者上下文；sub 是唯一用户标识，业务库只存它。"""

    sub: str
    scopes: tuple[str, ...]
    token: str = ""
    claims: dict[str, Any] = field(default_factory=dict)


class TraceMiddleware:
    """W3C trace 根节点：为每个 HTTP 请求起一个 server span，后续业务 span 都挂在它下面。

    必须是纯 ASGI 中间件：`BaseHTTPMiddleware` 会把下游放进独立 task，contextvars 断链，
    七个业务 span 会各自变成根 span，Tempo 里就看不到一次问数的瀑布图。
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._tracer = get_tracer()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        parent = extract(dict(scope.get("headers") or []))
        span = self._tracer.start_span(
            "t2sql.http",
            context=parent,
            kind=SpanKind.SERVER,
            attributes={
                "http.request.method": scope.get("method", ""),
                "url.path": scope.get("path", ""),
            },
        )
        trace_id = format(span.get_span_context().trace_id, "032x")
        scope.setdefault("state", {})["trace_id"] = trace_id
        token = otel_context.attach(trace.set_span_in_context(span))

        async def send_with_trace(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (name, value)
                    for name, value in (message.get("headers") or [])
                    if name.lower() != b"x-trace-id"
                ]
                headers.append((b"x-trace-id", trace_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_trace)
        finally:
            otel_context.detach(token)
            span.end()


class AuthMiddleware:
    """Bearer 验签中间件。只做「是谁」，不做「能干什么」（权限走 batch-check）。

    必须是纯 ASGI 中间件：`BaseHTTPMiddleware` 会把下游放进独立 task，
    contextvars 断链，业务 span 全部退化成根 span，Tempo 里看不到一次问数的瀑布图
    （观测可用性和鉴权同样是硬要求，不能为了少写几行代码牺牲链路）。
    """

    def __init__(self, app: ASGIApp, verifier: JwtVerifier) -> None:
        self.app = app
        self._verifier = verifier

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if not path.startswith("/api/v1") or path in _PUBLIC_API_PATHS:
            await self.app(scope, receive, send)
            return

        state = scope.setdefault("state", {})
        trace_id = state.get("trace_id") or uuid.uuid4().hex
        headers = {name.lower(): value for name, value in (scope.get("headers") or [])}
        authorization = headers.get(b"authorization", b"").decode("latin-1")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            await error_response(401, "AUTH_REQUIRED", "未登录或令牌缺失", trace_id)(
                scope, receive, send
            )
            return

        try:
            claims = await to_thread.run_sync(self._verifier.verify, token)
        except ApiError as exc:
            await error_response(exc.status_code, exc.code, exc.message, trace_id)(
                scope, receive, send
            )
            return

        raw_scope = claims.get("scope", "")
        scopes = tuple(scope for scope in str(raw_scope).split() if scope)
        state["auth"] = AuthContext(
            sub=str(claims["sub"]), scopes=scopes, token=token, claims=claims
        )
        await self.app(scope, receive, send)
