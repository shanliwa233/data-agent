"""服务入口：装配中间件、路由与统一异常；P0 只有 BFF 会话端点，业务流水线在 W3 接入。"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

from app.api import oauth
from app.core.config import Settings, get_settings
from app.core.errors import ApiError, error_response
from app.core.middleware import AuthMiddleware, TraceMiddleware
from app.core.security import JwtVerifier

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or get_settings()
    app = FastAPI(
        title="InsightQL API",
        version="0.1.0",
        openapi_url="/api/v1/openapi.json",
        docs_url=None,
        redoc_url=None,
    )
    app.state.settings = resolved

    verifier = JwtVerifier(resolved)
    # 后添加者在外层：Trace 最外层保证 401 也带 trace_id。
    app.add_middleware(AuthMiddleware, verifier=verifier)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "traceparent"],
    )
    app.add_middleware(TraceMiddleware)

    app.include_router(oauth.router)

    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, exc: Exception) -> JSONResponse:
        trace_id = getattr(request.state, "trace_id", "-")
        if isinstance(exc, ApiError):
            return error_response(exc.status_code, exc.code, exc.message, trace_id)
        return error_response(500, "INVALID_ARGUMENT", "服务内部错误", trace_id)

    @app.get("/", include_in_schema=False)
    def index() -> RedirectResponse:
        """docs/03 §6.6：访问 8080 即进入登录，不允许本地账号表单。"""
        return RedirectResponse(url="/oauth/login", status_code=302)

    @app.get("/healthz", tags=["ops"], summary="存活探针")
    def healthz() -> dict[str, str]:
        return {"service": resolved.service_name, "status": "ok"}

    logger.info("insightql app 启动完成", extra={"event": "app.start"})
    return app


app = create_app()
