"""服务入口：装配中间件、路由与统一异常；W3 接入问数流水线与审计 relay。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api import oauth, webhooks
from app.api.v1 import ask as ask_api
from app.api.v1 import audit as audit_api
from app.api.v1 import badcases as badcases_api
from app.api.v1 import dashboards as dashboards_api
from app.api.v1 import datasources as datasources_api
from app.api.v1 import eval as eval_api
from app.api.v1 import exports as exports_api
from app.api.v1 import feedback as feedback_api
from app.api.v1 import knowledge as knowledge_api
from app.api.v1 import me as me_api
from app.api.v1 import mini as mini_api
from app.api.v1 import models as models_api
from app.api.v1 import observability as observability_api
from app.api.v1 import prompts as prompts_api
from app.api.v1 import recall as recall_api
from app.api.v1 import releases as releases_api
from app.api.v1 import semantic as semantic_api
from app.api.v1 import stats as stats_api
from app.clients.audit_events import AuditEventsClient
from app.clients.authz import AuthzClient
from app.clients.llm import LlmClient
from app.core.config import Settings, get_settings
from app.core.db import build_engine, build_sessionmaker
from app.core.errors import ApiError, error_response
from app.core.kms import LocalKms
from app.core.logging import setup_logging
from app.core.metrics import (
    set_audit_pending,
    set_audit_reconcile_diff,
    set_audit_relay_lag,
)
from app.core.middleware import AuthMiddleware, TraceMiddleware
from app.core.security import JwtVerifier
from app.core.telemetry import setup_logs, setup_telemetry
from app.repositories.models import sync_model_config
from app.repositories.prompts import ensure_prompt_seed
from app.repositories.semantic import DbSemanticStore
from app.retrieval.embedding import build_embedder
from app.retrieval.service import RecallEngine
from app.retrieval.vector_store import build_vector_store
from app.services.ask_service import AskService
from app.services.audit_relay import AuditRelay
from app.services.badcase import BadcaseService
from app.services.dashboard import DashboardService
from app.services.datasources import DatasourceService
from app.services.eval_service import EvalService
from app.services.export import ExportService
from app.services.feedback import FeedbackService
from app.services.mdl_seed import ensure_semantic_seed
from app.services.model_registry import ModelConfig, ModelRegistry, default_models
from app.services.reconcile import (
    daily_report_exists,
    day_window,
    delivery_gaps,
    outbox_event_counts,
    patrol_outbox,
    reconcile_day,
    save_report,
)
from app.services.semantic_service import SemanticService
from app.services.stats import StatsService

logger = logging.getLogger(__name__)

_RELAY_INTERVAL_S = 5
#: 积压/延迟巡检间隔（P2-23）：远小于告警 for 时长，避免「告警到点但指标还没刷」
_PATROL_INTERVAL_S = 300
#: 僵尸问数巡检间隔：一分钟一次足够，代价是一条全内存扫描（活跃 entry 只有个位数）
_STALE_SWEEP_INTERVAL_S = 60


async def _seed_defaults(
    factory: async_sessionmaker[AsyncSession],
    models: list[ModelConfig],
    semantic: SemanticService,
    store: DbSemanticStore,
) -> None:
    """幂等灌入 6 个模板 v1、两条模型注册与 MDL v1；已有记录不覆盖身份字段以外的值。"""
    async with factory() as session:
        await ensure_prompt_seed(session, created_by="system")
        await sync_model_config(session, models)
        await session.commit()
    await ensure_semantic_seed(factory, semantic, store)


def create_app(settings: Settings | None = None, verifier: JwtVerifier | None = None) -> FastAPI:
    resolved = settings or get_settings()
    setup_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """启动装配连接池、鉴权客户端与问数服务；关闭时按序释放，避免连接泄漏。"""
        setup_telemetry(
            resolved.otel_exporter_otlp_endpoint,
            resolved.otel_trace_sample_ratio,
            resolved.otel_deployment_environment,
        )
        setup_logs(
            resolved.otel_exporter_otlp_endpoint,
            resolved.otel_deployment_environment,
        )
        engine = build_engine(resolved)
        app.state.engine = engine
        app.state.sessionmaker = build_sessionmaker(engine)
        authz = AuthzClient(resolved)
        app.state.authz = authz
        kms = LocalKms()
        app.state.kms = kms
        app.state.datasource_service = DatasourceService(app.state.sessionmaker, kms)
        app.state.stats_service = StatsService(app.state.sessionmaker)
        app.state.feedback_service = FeedbackService(app.state.sessionmaker)
        app.state.badcase_service = BadcaseService(app.state.sessionmaker)
        semantic_store = DbSemanticStore(app.state.sessionmaker)
        semantic = SemanticService(semantic_store)
        app.state.semantic_service = semantic
        app.state.semantic_store = semantic_store

        registry_models = default_models(
            base_url=resolved.llm_base_url,
            provider=resolved.llm_provider,
            primary_model=resolved.llm_primary_model,
            lite_model=resolved.llm_lite_model,
        )
        registry = ModelRegistry(registry_models)
        llm = LlmClient(kms=kms, default_base_url=resolved.llm_base_url)
        embedder = build_embedder(
            resolved.embedding_base_url,
            resolved.embedding_model,
            resolved.embedding_dim,
            kms,
            resolved.embedding_secret_ref,
        )
        vector_store = build_vector_store(
            resolved.vector_store, resolved.milvus_uri, resolved.embedding_dim
        )
        recall_engine = RecallEngine(
            app.state.sessionmaker,
            embedder,
            vector_store,
            kms,
            index_ttl_seconds=resolved.recall_index_ttl_seconds,
            direct_threshold=resolved.recall_direct_threshold,
            clarify_threshold=resolved.recall_clarify_threshold,
        )
        app.state.recall_engine = recall_engine
        app.state.ask_service = AskService(
            app.state.sessionmaker, authz, kms, llm, registry, semantic, recall_engine
        )
        app.state.eval_service = EvalService(
            app.state.sessionmaker, app.state.ask_service, kms
        )
        app.state.dashboard_service = DashboardService(
            app.state.sessionmaker, authz, resolved, kms
        )
        app.state.export_service = ExportService(
            app.state.sessionmaker, authz, resolved, kms
        )
        audit_client = AuditEventsClient(
            resolved.authz_api, resolved.internal_service_token.get_secret_value()
        )
        relay = AuditRelay(app.state.sessionmaker, audit_client)
        app.state.audit_relay = relay

        try:
            await _seed_defaults(
                app.state.sessionmaker, registry_models, semantic, semantic_store
            )
        except Exception:
            logger.warning("prompt/model seed skipped", extra={"event": "seed.skipped"})

        async def relay_loop() -> None:
            while True:
                await asyncio.sleep(_RELAY_INTERVAL_S)
                try:
                    await relay.drain_once()
                except Exception:
                    logger.warning("audit relay drain failed", extra={"event": "relay.error"})

        async def observability_loop() -> None:
            """P2-23：5 分钟巡检积压/延迟 + 每日全量对账落报表（差异非 0 冻结并告警）。

            巡检独立于 `/metrics` 抓取节奏：Prometheus 15s 没抓到，也不能让积压指标
            停在旧值上；每日对账按（day, scope）唯一，重启补跑不会写重复行。
            """
            from zoneinfo import ZoneInfo

            shanghai = ZoneInfo("Asia/Shanghai")
            while True:
                try:
                    async with app.state.sessionmaker() as session:
                        snapshot = await patrol_outbox(session)
                        set_audit_pending(snapshot.pending)
                        set_audit_relay_lag(snapshot.lag_seconds)
                        await save_report(
                            session,
                            day=datetime.now(shanghai).date(),
                            scope="patrol",
                            patrol=snapshot,
                        )
                except Exception:
                    logger.warning(
                        "audit patrol failed", extra={"event": "audit.patrol.error"}
                    )
                try:
                    now = datetime.now(shanghai)
                    target = (now - timedelta(days=1)).date()
                    async with app.state.sessionmaker() as session:
                        if now.hour >= 0 and not await daily_report_exists(session, target):
                            result = await reconcile_day(session, target)
                            start, end = day_window(target)
                            counts = await outbox_event_counts(session, start, end)
                            stats = await audit_client.fetch_stats(day=target.isoformat())
                            gaps = delivery_gaps(counts, stats["events"])
                            frozen = await save_report(
                                session,
                                day=target,
                                scope="daily",
                                result=result,
                                event_counts=counts,
                                delivery=gaps,
                                audit_unavailable=bool(stats.get("unavailable")),
                            )
                            set_audit_reconcile_diff(result.total_diff)
                            if frozen:
                                logger.error(
                                    "audit reconcile mismatch, report frozen",
                                    extra={
                                        "event": "audit.reconcile.mismatch",
                                        "total_diff": result.total_diff,
                                    },
                                )
                except Exception:
                    logger.warning(
                        "audit reconcile failed", extra={"event": "audit.reconcile.error"}
                    )
                await asyncio.sleep(_PATROL_INTERVAL_S)

        async def stale_sweep_loop() -> None:
            """W12：挂起问数兜底巡检（见 `AskService.reap_stale`）。

            流水线自己有 90s 硬超时，但计时器靠事件循环推进；事件循环被同步调用
            卡住时，超时也不会响。这一层按 entry 年龄兜底收口，保证
            `query_log` 不会长期停在 `received`，并发槽也不会永远不释放。
            """
            while True:
                try:
                    await app.state.ask_service.reap_stale()
                except Exception:
                    logger.warning("stale sweep failed", extra={"event": "ask.sweep.error"})
                await asyncio.sleep(_STALE_SWEEP_INTERVAL_S)

        relay_task = asyncio.create_task(relay_loop())
        observability_task = asyncio.create_task(observability_loop())
        stale_task = asyncio.create_task(stale_sweep_loop())
        app.state.dashboard_service.start()
        logger.info("insightql 依赖装配完成", extra={"event": "app.startup"})
        try:
            yield
        finally:
            relay_task.cancel()
            observability_task.cancel()
            stale_task.cancel()
            await app.state.dashboard_service.stop()
            await app.state.export_service.close()
            await app.state.eval_service.close()
            await app.state.ask_service.close()
            await llm.aclose()
            await embedder.aclose()
            await vector_store.close()
            await audit_client.aclose()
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
        # Last-Event-ID 是 SSE 断线重连回放必需的头，漏掉它预检会直接 400。
        allow_headers=[
            "Authorization",
            "Content-Type",
            "traceparent",
            "X-Webhook-Token",
            "Last-Event-ID",
        ],
    )
    app.add_middleware(TraceMiddleware)

    app.include_router(oauth.router)
    app.include_router(datasources_api.router)
    app.include_router(ask_api.router)
    app.include_router(semantic_api.router)
    app.include_router(knowledge_api.router)
    app.include_router(recall_api.router)
    app.include_router(prompts_api.router)
    app.include_router(models_api.router)
    app.include_router(me_api.router)
    app.include_router(mini_api.router)
    app.include_router(stats_api.router)
    app.include_router(feedback_api.router)
    app.include_router(badcases_api.router)
    app.include_router(audit_api.router)
    app.include_router(observability_api.router)
    app.include_router(dashboards_api.router)
    app.include_router(dashboards_api.subs_router)
    app.include_router(exports_api.router)
    app.include_router(eval_api.router)
    app.include_router(releases_api.router)
    app.include_router(webhooks.router)

    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, exc: Exception) -> JSONResponse:
        trace_id = getattr(request.state, "trace_id", "-")
        if isinstance(exc, ApiError):
            # 403 需带 policy_hash，前端据此展示「申请权限」入口（docs/02 §2.2）。
            return error_response(
                exc.status_code, exc.code, exc.message, trace_id, details=exc.details
            )
        return error_response(503, "UPSTREAM_UNAVAILABLE", "服务暂不可用，请稍后重试", trace_id)

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        # 未预期异常收敛为统一 503：不回显堆栈、SQL、内部地址（红线 11 / P0-31）。
        trace_id = getattr(request.state, "trace_id", "-")
        logger.error(
            "unhandled exception",
            extra={
                "event": "unhandled.error",
                "trace_id": trace_id,
                "error_code": "UPSTREAM_UNAVAILABLE",
            },
        )
        return error_response(503, "UPSTREAM_UNAVAILABLE", "服务暂不可用，请稍后重试", trace_id)

    @app.get("/", include_in_schema=False)
    def index() -> RedirectResponse:
        """docs/03 §6.6：访问 8080 即进入登录，不允许本地账号表单。"""
        return RedirectResponse(url="/oauth/login", status_code=302)

    @app.get("/healthz", tags=["ops"], summary="存活探针")
    def healthz() -> dict[str, str]:
        return {"service": resolved.service_name, "status": "ok"}

    @app.get("/metrics", include_in_schema=False)
    async def prometheus_metrics() -> Response:
        """Prometheus 抓取口；outbox 积压每次现查，避免缓存过期误导告警。"""
        try:
            async with app.state.sessionmaker() as session:
                pending = await session.scalar(
                    text("SELECT count(*) FROM t2sql.audit_outbox WHERE status = 'pending'")
                )
                lag = await session.scalar(
                    text(
                        "SELECT COALESCE(EXTRACT(EPOCH FROM now() - min(created_at)), 0) "
                        "FROM t2sql.audit_outbox WHERE status = 'pending'"
                    )
                )
            set_audit_pending(int(pending or 0))
            set_audit_relay_lag(float(lag or 0))
        except Exception:
            logger.warning("metrics outbox count failed", extra={"event": "metrics.db_error"})
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    logger.info("insightql app 启动完成", extra={"event": "app.start"})
    return app


app = create_app()
