"""trace 与鉴权中间件：/api/v1/** 统一 401 入口，未登录不进业务代码。"""

from __future__ import annotations

import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from anyio import to_thread
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from app.core.errors import ApiError, error_response
from app.core.security import JwtVerifier

_TRACE_PARENT = re.compile(r"^[0-9a-f]{2}-([0-9a-f]{32})-[0-9a-f]{16}-[0-9a-f]{2}$")
_PUBLIC_API_PATHS = frozenset({"/api/v1/openapi.json"})


@dataclass(frozen=True)
class AuthContext:
    """已验签的调用者上下文；sub 是唯一用户标识，业务库只存它。"""

    sub: str
    scopes: tuple[str, ...]
    token: str = ""
    claims: dict[str, Any] = field(default_factory=dict)


class TraceMiddleware(BaseHTTPMiddleware):
    """透传/生成 W3C traceparent，响应回写 X-Trace-Id，日志字段统一 trace_id。"""

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        header = request.headers.get("traceparent", "")
        matched = _TRACE_PARENT.match(header)
        trace_id = matched.group(1) if matched else uuid.uuid4().hex
        request.state.trace_id = trace_id
        response = await call_next(request)
        response.headers["X-Trace-Id"] = trace_id
        return response


class AuthMiddleware(BaseHTTPMiddleware):
    """Bearer 验签中间件。只做「是谁」，不做「能干什么」（权限走 batch-check）。"""

    def __init__(self, app: ASGIApp, verifier: JwtVerifier) -> None:
        super().__init__(app)
        self._verifier = verifier

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        if not path.startswith("/api/v1") or path in _PUBLIC_API_PATHS:
            return await call_next(request)

        trace_id = getattr(request.state, "trace_id", uuid.uuid4().hex)
        authorization = request.headers.get("authorization", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            return error_response(401, "AUTH_REQUIRED", "未登录或令牌缺失", trace_id)

        try:
            claims = await to_thread.run_sync(self._verifier.verify, token)
        except ApiError as exc:
            return error_response(exc.status_code, exc.code, exc.message, trace_id)

        raw_scope = claims.get("scope", "")
        scopes = tuple(scope for scope in str(raw_scope).split() if scope)
        request.state.auth = AuthContext(
            sub=str(claims["sub"]), scopes=scopes, token=token, claims=claims
        )
        return await call_next(request)
