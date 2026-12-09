"""服务入口：装配中间件、路由与统一异常；W2 已接入数据源与 Schema 同步。"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

from app.api import oauth, webhooks
from app.api.v1 import datasources as datasources_api
from app.api.v1 import me as me_api
from app.api.v1 import stats as stats_api
from app.clients.authz import AuthzClient
from app.core.config import Settings, get_settings
from app.core.db import build_engine, build_sessionmaker
from app.core.errors import ApiError, error_response
from app.core.kms import LocalKms
from app.core.middleware import AuthMiddleware, TraceMiddleware
from app.core.security import JwtVerifier
from app.services.datasources import DatasourceService
from app.services.stats import StatsService

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, verifier: JwtVerifier | None = None) -> FastAPI:
    resolved = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """启动装配连接池与鉴权客户端；关闭时按序释放，避免连接泄漏。"""
        engine = build_engine(resolved)
        app.state.engine = engine
        app.state.sessionmaker = build_sessionmaker(engine)
        authz = AuthzClient(resolved)
        app.state.authz = authz
        app.state.datasource_service = DatasourceService(app.state.sessionmaker, LocalKms())
        app.state.stats_service = StatsService(app.state.sessionmaker)
        logger.info("insightql 依赖装配完成", extra={"event": "app.startup"})
        try:
            yield
        finally:
            await authz.aclose()
            await engine.dispose()

    app = FastAPI(
        title="InsightQL API",
        version="0.1.0",
        openapi_url="/api/v1/openapi.json",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = resolved

    # 测试可注入验签器，避免为跑路由去连认证中心；生产始终走真实 JWKS。
    verifier = verifier or JwtVerifier(resolved)
    # 后添加者在外层：Trace 最外层保证 401 也带 trace_id。
    app.add_middleware(AuthMiddleware, verifier=verifier)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "traceparent", "X-Webhook-Token"],
    )
    app.add_middleware(TraceMiddleware)

    app.include_router(oauth.router)
    app.include_router(datasources_api.router)
    app.include_router(me_api.router)
    app.include_router(stats_api.router)
    app.include_router(webhooks.router)

    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, exc: Exception) -> JSONResponse:
        trace_id = getattr(request.state, "trace_id", "-")
        if isinstance(exc, ApiError):
            # 403 需带 policy_hash，前端据此展示「申请权限」入口（docs/02 §2.2）。
            return error_response(
                exc.status_code, exc.code, exc.message, trace_id, details=exc.details
            )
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
