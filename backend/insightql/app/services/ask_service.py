"""问数装配服务：把端口适配器接成真实流水线，管理受理、续跑与 SSE 回放。

- 受理即落 `query_log`（received），终态同事务回填并写审计 outbox；
- 流水线在后台任务推进，POST /ask 立即返回 `query_id` 与流式地址；
- SSE 先回放 `seq > Last-Event-ID` 的已落帧，再订阅新帧，断线不重跑流水线。
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.authz import AuthzClient, DataScope
from app.clients.llm import LlmClient
from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.fingerprint import sql_fingerprint
from app.core.kms import LocalKms
from app.core.metrics import record_ask, record_ask_duration, record_deny, record_tokens
from app.core.permissions import PERMISSION_CHAT_ASK
from app.core.telemetry import annotate_llm, current_trace_id, span
from app.pipeline.context import QueryContext
from app.pipeline.events import EventFrame, EventLog
from app.pipeline.orchestrator import (
    ASK_TIMEOUT_CODE,
    ASK_TIMEOUT_MESSAGE,
    Orchestrator,
    Ports,
)
from app.pipeline.ports import GeneratedSql, RepairRequest
from app.pipeline.states import SPAN_PROMPT_RENDER, State
from app.repositories import datasources as ds_repo
from app.repositories import mini as mini_repo
from app.repositories import queries as query_repo
from app.repositories.datasources import DatasourceRow
from app.repositories.semantic import TermRow
from app.retrieval.service import RecallEngine
from app.schemas.ask import QueryResultOut
from app.services import intent as intent_service
from app.services.data_window import DataWindowService
from app.services.executor import ExecResult, ReadOnlyExecutor
from app.services.guard import GuardContext, GuardResult
from app.services.guard import check as guard_check
from app.services.insight import choose_chart
from app.services.insight import summarize as insight_summarize
from app.services.model_registry import ModelConfig, ModelRegistry
from app.services.mp_card import build_card
from app.services.prompt_service import PromptService
from app.services.prompt_variables import (
    fix_variables,
    generate_variables,
    history_block,
)
from app.services.recall import RecallContext
from app.services.result_cache import ResultCache
from app.services.semantic_service import SemanticService

logger = logging.getLogger(__name__)

#: 已终态 entry 的保留条数：够覆盖「一次问数 + 前端重连」，又不至于长期占内存
_FINISHED_CAPACITY = 500

_FENCE_REPLACEMENT = str.maketrans({"`": ""})


def _strip_fence(text: str) -> str:
    """去掉模型偶尔带出的 markdown 代码围栏；不改动 SQL 关键字与字面量。"""
    cleaned = text.translate(_FENCE_REPLACEMENT).strip()
    if cleaned.lower().startswith("sql"):
        cleaned = cleaned[3:].strip()
    return cleaned


def _estimate_cost(model: ModelConfig, tokens_in: int, tokens_out: int) -> float:
    """按模型注册价（每千 token）估算成本，元；未配置单价记 0，不臆造价格。"""
    price_in = float(model.params.get("price_in_per_1k", 0) or 0)
    price_out = float(model.params.get("price_out_per_1k", 0) or 0)
    return round(tokens_in / 1000 * price_in + tokens_out / 1000 * price_out, 6)


def _term_hints(question: str, terms: list[TermRow]) -> tuple[list[str], bool]:
    """术语归一：命中标准词或同义词就给出指向，命中指标则影响模型路由（走主模型）。"""
    lowered = question.lower()
    hints: list[str] = []
    hit_metric = False
    for term in terms:
        if term.status != 1:
            continue
        words = [term.word, *term.synonyms]
        if not any(word and word.lower() in lowered for word in words):
            continue
        hints.append(f"{term.word} → {term.target_ref}")
        if term.target_type == "metric":
            hit_metric = True
    return hints, hit_metric


@dataclass
class ActiveQuery:
    ctx: QueryContext
    orchestrator: Orchestrator
    task: asyncio.Task[QueryContext] | None = None


#: 单用户并发问数上限（P0-31）；超出受理即 429，不在队列里堆积。
MAX_CONCURRENT_PER_SUB: Final = 3


# -- 端口适配器 ------------------------------------------------------------


class _AuthzAdapter:
    def __init__(self, authz: AuthzClient) -> None:
        self._authz = authz

    async def check_ask(self, sub: str, token: str) -> tuple[bool, str]:
        results, policy_hash = await self._authz.batch_check(
            sub, [PERMISSION_CHAT_ASK], token
        )
        return results[0], policy_hash

    async def data_scope(self, sub: str, datasource_code: str, token: str) -> DataScope:
        return await self._authz.data_scope(sub, datasource_code, token)


class _RecallAdapter:
    def __init__(self, engine: RecallEngine) -> None:
        self._engine = engine

    async def recall(
        self, question: str, scope: DataScope, clarify_round: int = 0
    ) -> RecallContext:
        return await self._engine.link(question, scope, clarify_round)

    async def visible_schema(self, scope: DataScope) -> tuple[list[str], list[str]]:
        return await self._engine.visible_schema(scope)


class _IntentAdapter:
    def analyze(self, question: str, clarify_round: int) -> Any:
        return intent_service.analyze(question, clarify_round)


class _GeneratorAdapter:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        registry: ModelRegistry,
        prompts: PromptService,
        llm: LlmClient,
        semantic: SemanticService,
    ) -> None:
        self._session_factory = session_factory
        self._registry = registry
        self._prompts = prompts
        self._llm = llm
        self._semantic = semantic

    async def generate(self, ctx: QueryContext) -> GeneratedSql:
        return await self._compose(ctx, repair=None)

    async def repair(self, ctx: QueryContext, request: RepairRequest) -> GeneratedSql:
        return await self._compose(ctx, repair=request)

    async def _compose(
        self, ctx: QueryContext, repair: RepairRequest | None
    ) -> GeneratedSql:
        """生成与自修正共用一条装配路径：同上下文、同模型路由、同成本口径。"""
        if ctx.recall is None or ctx.scope is None:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "召回上下文缺失")
        datasource_code = ctx.datasource_code or ""
        mdl = await self._semantic.published_mdl(datasource_code)
        terms = await self._semantic.terms_for_code(datasource_code)
        hints, hit_metric = _term_hints(ctx.question, terms)
        ctx.mdl_version = mdl.version if mdl else None

        model = self._registry.route(
            ctx.recall.table_count, ctx.recall.column_count, hit_metric=hit_metric
        )
        history = history_block(ctx.question, ctx.clarify_answer)
        document = mdl.document if mdl else None
        if repair is None:
            code = "sql_generate"
            variables = generate_variables(
                question=ctx.question,
                dialect=ctx.datasource_dialect,
                recall=ctx.recall,
                scope=ctx.scope,
                document=document,
                term_hints=hints,
                history=history,
            )
        else:
            code = "sql_fix"
            variables = fix_variables(
                question=ctx.question,
                dialect=ctx.datasource_dialect,
                sql=repair.sql,
                error_code=repair.error_code,
                error_message=repair.error_message,
                attempt=repair.attempt,
                recall=ctx.recall,
                scope=ctx.scope,
                document=document,
                term_hints=hints,
                history=history,
            )
        with span(SPAN_PROMPT_RENDER, **{"t2sql.prompt_code": code}):
            rendered = await self._prompts.render(code, variables, ctx.sub)
        completion = await self._complete_with_fallback(model, rendered.text, ctx)
        return GeneratedSql(
            sql=_strip_fence(completion.text),
            model_code=completion.model_code,
            prompt_version=rendered.version,
            tokens_in=completion.tokens_in,
            tokens_out=completion.tokens_out,
            cost=_estimate_cost(model, completion.tokens_in, completion.tokens_out),
        )

    async def _complete_with_fallback(
        self, model: ModelConfig, prompt: str, ctx: QueryContext
    ) -> Any:
        try:
            completion = await self._llm.complete(model, prompt, ctx.sub, ctx.query_id)
        except ApiError as exc:
            # 失败也要记账：模型已经烧掉的推理 token 同样是成本，
            # 不写回上下文的话 `query_log.tokens_*` 在失败记录上永远是空。
            self._absorb_usage(ctx, model, exc)
            fallback = self._registry.fallback(model)
            if fallback is None:
                raise
            completion = await self._llm.complete(
                fallback, prompt, ctx.sub, ctx.query_id, degraded=True
            )
            annotate_llm(
                provider=fallback.provider,
                model_name=fallback.model_name,
                tokens_in=completion.tokens_in,
                tokens_out=completion.tokens_out,
                subject=ctx.sub,
                session_id=ctx.query_id,
                degraded=True,
                prompt=prompt,
                completion=completion.text,
                reasoning_tokens=completion.reasoning_tokens,
            )
            return completion
        annotate_llm(
            provider=model.provider,
            model_name=model.model_name,
            tokens_in=completion.tokens_in,
            tokens_out=completion.tokens_out,
            subject=ctx.sub,
            session_id=ctx.query_id,
            prompt=prompt,
            completion=completion.text,
            reasoning_tokens=completion.reasoning_tokens,
        )
        return completion

    @staticmethod
    def _absorb_usage(ctx: QueryContext, model: ModelConfig, exc: ApiError) -> None:
        """把失败调用带回的用量累加到上下文，供 `record_terminal` 与成本看板取用。"""
        usage = exc.details or {}
        tokens_in = int(usage.get("tokens_in", 0) or 0)
        tokens_out = int(usage.get("tokens_out", 0) or 0)
        if not (tokens_in or tokens_out):
            return
        # 失败终态的 `query_log.model_code` 也要有值，否则「谁烧的 token」无从归因。
        ctx.model_code = ctx.model_code or model.code
        ctx.tokens_in = (ctx.tokens_in or 0) + tokens_in
        ctx.tokens_out = (ctx.tokens_out or 0) + tokens_out
        ctx.cost = round((ctx.cost or 0.0) + _estimate_cost(model, tokens_in, tokens_out), 6)
        record_tokens(model.code, tokens_in, tokens_out)


class _GuardAdapter:
    def check(self, sql: str, guard_ctx: GuardContext) -> GuardResult:
        return guard_check(sql, guard_ctx)


class _ExecAdapter:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        executor: ReadOnlyExecutor,
        cache: ResultCache | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._executor = executor
        self._cache = cache

    async def execute(self, ctx: QueryContext, sql: str) -> ExecResult:
        async with self._session_factory() as session:
            datasource = await ds_repo.get_by_code(session, ctx.datasource_code or "")
        if datasource is None:
            raise ApiError(404, "INVALID_ARGUMENT", "数据源不存在")
        mask_columns = dict(ctx.scope.mask_columns) if ctx.scope else {}
        key = ResultCache.key(
            ctx.datasource_code,
            sql_fingerprint(sql),
            ctx.scope.policy_hash if ctx.scope else None,
        )
        if self._cache is not None:
            cached = self._cache.get(key)
            if cached is not None:
                ctx.cache_hit = True
                ctx.events.append(
                    "exec",
                    {"cache_hit": True, "rows": cached.row_count, "duration_ms": 0},
                )
                return cached
        result = await self._executor.execute(datasource, sql, mask_columns)
        if self._cache is not None and not result.truncated:
            self._cache.put(key, result)
        return result


class _InsightAdapter:
    def summarize(self, columns: list[str], rows: list[list[Any]]) -> list[str]:
        return insight_summarize(columns, rows)

    def chart(self, columns: list[str], rows: list[list[Any]]) -> dict[str, Any]:
        return choose_chart(columns, rows).to_dict()


class _WindowAdapter:
    """覆盖区间校验适配器：把纯校验服务包成编排器端口（失败即 422）。"""

    def __init__(self, service: DataWindowService) -> None:
        self._service = service

    async def check(self, question: str, datasource_code: str) -> None:
        await self._service.check(question, datasource_code)


class _AuditAdapter:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def record_terminal(
        self, ctx: QueryContext, *, status: str, error_code: str | None
    ) -> None:
        if ctx.query_log_id is None:
            return
        async with self._session_factory() as session:
            await query_repo.finalize_query_log(
                session,
                ctx.query_log_id,
                status=status,
                error_code=error_code,
                sql_text=ctx.sql_text,
                sql_fingerprint=ctx.sql_fingerprint,
                rows_returned=ctx.result.row_count if ctx.result else None,
                duration_ms=ctx.elapsed_ms(),
                step_ms=ctx.step_ms,
                prompt_version=ctx.prompt_version,
                model_code=ctx.model_code,
                policy_hash=ctx.scope.policy_hash if ctx.scope else None,
                tokens_in=ctx.tokens_in,
                tokens_out=ctx.tokens_out,
                cost=ctx.cost,
                mdl_version=ctx.mdl_version,
            )
            tables = [table.name for table in ctx.recall.tables] if ctx.recall else []
            await query_repo.insert_audit_event(
                session,
                uuid.uuid4().hex,
                {
                    "event": "data.query",
                    "subject": ctx.sub,
                    "datasource": ctx.datasource_code,
                    "tables": tables,
                    "sql_fingerprint": ctx.sql_fingerprint,
                    "rows_returned": ctx.result.row_count if ctx.result else 0,
                    "policy_hash": ctx.scope.policy_hash if ctx.scope else None,
                    "mdl_version": ctx.mdl_version,
                    "guard_retries": ctx.guard_retries,
                    "trace_id": ctx.trace_id,
                    "status": status,
                    "occurred_at": datetime.now(UTC).isoformat(),
                },
            )
            if status == "success" and ctx.result is not None and ctx.result.rows:
                # 小程序结果卡要能按 query_id 回看，但全量结果集从不落库：这里只存裁剪快照。
                card = build_card(
                    columns=ctx.result.columns,
                    rows=ctx.result.rows,
                    chart=ctx.chart,
                    bullets=ctx.bullets,
                    total_rows=ctx.result.row_count,
                    truncated=ctx.result.truncated,
                )
                await mini_repo.save_snapshot(
                    session,
                    query_id=ctx.query_id,
                    query_log_id=ctx.query_log_id,
                    subject_id=ctx.sub,
                    question=ctx.question,
                    headline=card.headline,
                    columns=card.columns,
                    rows=card.rows,
                    chart=card.chart,
                    total_rows=card.total_rows,
                )
            await session.commit()
            record_ask(status, ctx.datasource_code)
            record_ask_duration(ctx.elapsed_ms() / 1000, status)
            record_tokens(ctx.model_code, ctx.tokens_in, ctx.tokens_out)
            if status == "denied":
                record_deny(error_code or "AUTHZ_DENIED")

    async def record_deny(self, ctx: QueryContext, reason: str) -> None:
        if ctx.query_log_id is not None:
            async with self._session_factory() as session:
                await query_repo.finalize_query_log(
                    session,
                    ctx.query_log_id,
                    status="denied",
                    error_code="AUTHZ_DENIED",
                    sql_text=None,
                    sql_fingerprint=None,
                    rows_returned=None,
                    duration_ms=ctx.elapsed_ms(),
                    step_ms=ctx.step_ms,
                    prompt_version=None,
                    model_code=None,
                    policy_hash=ctx.scope.policy_hash if ctx.scope else None,
                    mdl_version=ctx.mdl_version,
                )
                await query_repo.insert_audit_event(
                    session,
                    uuid.uuid4().hex,
                    {
                        "event": "data.deny",
                        "subject": ctx.sub,
                        "resource": ctx.datasource_code,
                        "reason": reason,
                        "policy_hash": ctx.scope.policy_hash if ctx.scope else None,
                        "trace_id": ctx.trace_id,
                        "occurred_at": datetime.now(UTC).isoformat(),
                    },
                )
                await session.commit()
        record_ask("denied", ctx.datasource_code)
        record_ask_duration(ctx.elapsed_ms() / 1000, "denied")
        record_deny(reason)

    async def record_blocked(self, ctx: QueryContext, rule: str) -> None:
        if ctx.query_log_id is None:
            return
        async with self._session_factory() as session:
            await query_repo.finalize_query_log(
                session,
                ctx.query_log_id,
                status="failed",
                error_code="GUARD_BLOCK",
                sql_text=ctx.sql_text,
                sql_fingerprint=ctx.sql_fingerprint,
                rows_returned=None,
                duration_ms=ctx.elapsed_ms(),
                step_ms=ctx.step_ms,
                prompt_version=ctx.prompt_version,
                model_code=ctx.model_code,
                policy_hash=ctx.scope.policy_hash if ctx.scope else None,
                tokens_in=ctx.tokens_in,
                tokens_out=ctx.tokens_out,
                cost=ctx.cost,
                mdl_version=ctx.mdl_version,
            )
            await query_repo.insert_audit_event(
                session,
                uuid.uuid4().hex,
                {
                    "event": "sql.blocked",
                    "subject": ctx.sub,
                    "sql_fingerprint": ctx.sql_fingerprint,
                    "rule": rule,
                    "trace_id": ctx.trace_id,
                    "occurred_at": datetime.now(UTC).isoformat(),
                },
            )
            await session.commit()
            record_ask("failed", ctx.datasource_code)
            record_ask_duration(ctx.elapsed_ms() / 1000, "failed")


# -- 服务 ------------------------------------------------------------------


class AskService:
    """问数用例集合：受理、续跑、流式回放、结果只读视图。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        authz: AuthzClient,
        kms: LocalKms,
        llm: LlmClient,
        registry: ModelRegistry,
        semantic: SemanticService,
        recall_engine: RecallEngine,
    ) -> None:
        self._session_factory = session_factory
        self._prompts = PromptService(session_factory)
        self._executor = ReadOnlyExecutor(kms)
        self._result_cache = ResultCache(ttl_seconds=get_settings().result_cache_ttl)
        self._window = DataWindowService(session_factory, self._executor)
        self._ports = Ports(
            authz=_AuthzAdapter(authz),
            recall=_RecallAdapter(recall_engine),
            intent=_IntentAdapter(),
            generator=_GeneratorAdapter(session_factory, registry, self._prompts, llm, semantic),
            guard=_GuardAdapter(),
            executor=_ExecAdapter(session_factory, self._executor, self._result_cache),
            insight=_InsightAdapter(),
            audit=_AuditAdapter(session_factory),
            window=_WindowAdapter(self._window),
        )
        self._active: dict[str, ActiveQuery] = {}
        self._active_by_sub: dict[str, int] = {}
        #: 已终态的 entry 按 FIFO 保留，供断线/迟到客户端回放事件（不占并发槽）
        self._finished: dict[str, ActiveQuery] = {}

    async def close(self) -> None:
        """关闭只读连接池；后台任务不在此强杀，由事件循环收尾。"""
        await self._executor.dispose_all()

    async def resolve_datasource(self, code: str | None) -> DatasourceRow:
        async with self._session_factory() as session:
            if code:
                row = await ds_repo.get_by_code(session, code)
                if row is None:
                    raise ApiError(404, "INVALID_ARGUMENT", "数据源不存在")
                return row
            rows = await ds_repo.list_datasources(session)
        enabled = [row for row in rows if row.status == 1]
        if not enabled:
            raise ApiError(422, "INVALID_ARGUMENT", "暂无可问数的数据源")
        return enabled[0]

    async def ask(
        self, sub: str, token: str, question: str, datasource_code: str | None
    ) -> ActiveQuery:
        datasource = await self.resolve_datasource(datasource_code)
        self._acquire(sub)
        query_id = uuid.uuid4().hex
        # 与链路同源：拿不到 OTel 上下文（例如脚本直调服务层）才退化成独立 uuid
        trace_id = current_trace_id() or uuid.uuid4().hex
        ctx = QueryContext(
            query_id=query_id,
            trace_id=trace_id,
            sub=sub,
            token=token,
            question=question,
            datasource_id=datasource.id,
            datasource_code=datasource.code,
            datasource_dialect=datasource.db_type or "mysql",
        )
        async with self._session_factory() as session:
            ctx.query_log_id = await query_repo.insert_query_log(
                session,
                trace_id=trace_id,
                subject_id=sub,
                datasource_id=datasource.id,
                question=question,
                status="received",
                policy_hash=None,
                public_id=query_id,
            )
            ctx.datasource_max_rows = datasource.max_rows
            await session.commit()

        orchestrator = Orchestrator(
            ctx, self._ports, timeout_s=get_settings().ask_timeout_seconds
        )
        entry = ActiveQuery(ctx=ctx, orchestrator=orchestrator)
        self._active[query_id] = entry
        entry.task = asyncio.create_task(self._run_query(entry))
        entry.task.add_done_callback(lambda task: self._on_task_done(sub, query_id, task))
        return entry

    async def _run_query(
        self, entry: ActiveQuery, answer: str | None = None, option_id: str | None = None
    ) -> None:
        """一次问数的父 span：让七个业务 span 串在同一棵树上，而不是七个根 span。"""
        with span("t2sql.ask", **{"t2sql.query_id": entry.ctx.query_id}):
            if answer is None:
                await entry.orchestrator.run()
            else:
                await entry.orchestrator.resume(answer, option_id)

    def _acquire(self, sub: str) -> None:
        active = self._active_by_sub.get(sub, 0)
        if active >= MAX_CONCURRENT_PER_SUB:
            raise ApiError(429, "RATE_LIMITED", "当前并发查询已达上限，请稍后再试")
        self._active_by_sub[sub] = active + 1

    def _on_task_done(self, sub: str, query_id: str, task: asyncio.Task[Any]) -> None:
        """终态与澄清挂起都释放执行槽；entry 保留，供 `/clarify` 续跑。

        任务抛异常时必须留一条日志：否则 entry 被回收，前端只会看到
        `/stream` 404「查询不存在」，现场什么都没有，只能靠猜。
        """
        entry = self._active.get(query_id)
        if task.cancelled() or task.exception() is not None:
            exc = task.exception()
            if exc is not None:
                logger.error(
                    "ask task crashed",
                    exc_info=exc,
                    extra={
                        "event": "ask.task.crash",
                        "query_id": query_id,
                        "trace_id": entry.ctx.trace_id if entry else None,
                        "error_code": getattr(exc, "code", None),
                    },
                )
            self._release(sub, query_id)
            return
        if entry is not None and entry.ctx.state.value == "clarify":
            # 挂起态不占用并发槽，否则用户不回答会把后续问数永久挡在 429 外。
            count = self._active_by_sub.get(sub, 0)
            if count > 0:
                self._active_by_sub[sub] = count - 1
            return
        self._release(sub, query_id)

    def _release(self, sub: str, query_id: str) -> None:
        """释放执行槽，但把 entry 挪进「最近完成」缓存。

        终态一到就丢 entry，会让「先受理、再连流」的客户端拿到 404 —— 流水线快失败时
        必然发生（几毫秒就走完），前端看起来像「一片空白」。所以这里只回收并发槽，
        事件日志按 FIFO 限长保留，供 `Last-Event-ID` 回放。
        """
        entry = self._active.pop(query_id, None)
        if entry is None:
            # 已收口（巡检先收、回调后到，或反之）：绝不重复扣并发槽，否则槽位会漏减到 0 以下。
            return
        if entry is not None:
            self._finished[query_id] = entry
            while len(self._finished) > _FINISHED_CAPACITY:
                self._finished.pop(next(iter(self._finished)))
        count = self._active_by_sub.get(sub, 0)
        if count > 0:
            self._active_by_sub[sub] = count - 1

    def get(self, query_id: str) -> ActiveQuery:
        entry = self._active.get(query_id) or self._finished.get(query_id)
        if entry is None:
            raise ApiError(404, "INVALID_ARGUMENT", "查询不存在或已过期")
        return entry

    async def reap_stale(self) -> list[str]:
        """兜底巡检：把「超时机制本身没兜住」的僵尸问数收成 `timeout` 终态。

        流水线自带整链路硬超时，但仍有两种漏网：事件循环被同步调用卡住、
        进程被暂停后恢复（任务还活着，计时器也活着）。所以外围再按
        `query_log.created_at` 的年龄巡检一次：取消任务 → 回填终态与审计 →
        补一帧 error → 释放并发槽。**只动非终态、非澄清挂起的 entry**：
        澄清挂起是合法等待用户，不能被当成僵尸。
        """
        limit_ms = get_settings().ask_stale_seconds * 1000
        stuck = [
            (query_id, entry)
            for query_id, entry in list(self._active.items())
            if entry.ctx.state.value not in {"done", "failed", "denied", "clarify"}
            and entry.ctx.elapsed_ms() > limit_ms
        ]
        reaped: list[str] = []
        for query_id, entry in stuck:
            ctx = entry.ctx
            if entry.task is not None and not entry.task.done():
                entry.task.cancel()
            if not ctx.audit_recorded:
                try:
                    await self._ports.audit.record_terminal(
                        ctx, status="timeout", error_code=ASK_TIMEOUT_CODE
                    )
                    ctx.audit_recorded = True
                except Exception:
                    logger.error(
                        "reap: 回填终态失败",
                        exc_info=True,
                        extra={"event": "ask.reap.error", "query_id": query_id},
                    )
            # 直接赋状态，不走 `_transition`：任务被取消时可能停在任意中间态，
            # 这里要的是「无论如何都要收口」，不是状态机的合法路径。
            ctx.state = State.FAILED
            ctx.error_code = ASK_TIMEOUT_CODE
            ctx.error_message = ASK_TIMEOUT_MESSAGE
            ctx.error_details = {"reaped": True, "elapsed_ms": ctx.elapsed_ms()}
            ctx.events.append(
                "error",
                {
                    "code": ASK_TIMEOUT_CODE,
                    "message": ASK_TIMEOUT_MESSAGE,
                    "trace_id": ctx.trace_id,
                    "details": ctx.error_details,
                },
            )
            ctx.events.close()
            self._release(ctx.sub, query_id)
            reaped.append(query_id)
        if reaped:
            logger.error(
                "巡检回收僵尸问数",
                extra={"event": "ask.reaped", "count": len(reaped), "query_ids": reaped[:20]},
            )
        return reaped

    async def clarify(
        self, query_id: str, answer: str, option_id: str | None
    ) -> ActiveQuery:
        entry = self.get(query_id)
        if entry.ctx.state.value != "clarify":
            raise ApiError(409, "SEMANTIC_VERSION_CONFLICT", "当前状态不可提交澄清答案")
        self._acquire(entry.ctx.sub)
        entry.task = asyncio.create_task(self._run_query(entry, answer, option_id))
        entry.task.add_done_callback(
            lambda task: self._on_task_done(entry.ctx.sub, query_id, task)
        )
        return entry

    async def stream(
        self, query_id: str, last_event_id: int
    ) -> AsyncIterator[EventFrame]:
        entry = self.get(query_id)
        log: EventLog = entry.ctx.events
        for frame in log.replay_after(last_event_id):
            yield frame
        if entry.ctx.state.value in {"done", "failed", "denied"}:
            return
        queue = log.subscribe()
        try:
            while True:
                item = await queue.get()
                if item is EventLog.CLOSE_SENTINEL:
                    break
                yield item  # type: ignore[misc]
        finally:
            log.unsubscribe(queue)

    def query_result(self, query_id: str) -> QueryResultOut:
        entry = self.get(query_id)
        ctx = entry.ctx
        result = ctx.result
        error = None
        if ctx.error_code:
            error = {
                "code": ctx.error_code,
                "message": ctx.error_message or "",
                "trace_id": ctx.trace_id,
                "details": ctx.error_details,
            }
        return QueryResultOut(
            query_id=query_id,
            status=ctx.state.value,
            columns=result.columns if result else [],
            rows=result.rows if result else [],
            row_count=result.row_count if result else 0,
            elapsed_ms=ctx.elapsed_ms(),
            sql_text=ctx.sql_text,
            error=error,
            cache_hit=ctx.cache_hit,
            empty_hint=ctx.empty_hint,
        )

    async def history_list(
        self,
        sub: str,
        limit: int = 20,
        before_id: int | None = None,
        *,
        statuses: list[str] | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> list[dict[str, Any]]:
        """历史列表：按主体过滤，按主键倒序游标分页；筛选条件见 `list_query_logs`。"""
        async with self._session_factory() as session:
            return await query_repo.list_query_logs(
                session,
                subject_id=sub,
                limit=limit,
                before_id=before_id,
                statuses=statuses,
                from_date=from_date,
                to_date=to_date,
            )

    async def history_detail(self, sub: str, query_id: str) -> dict[str, Any]:
        """历史详情回放：优先内存中的在跑/刚结束上下文，否则落库记录。

        旧会话不重跑 SQL；单元格值不在 P0 落库（结果快照持久化属 P1），
        回放展示 SQL、指纹、policy_hash、耗时与行数。
        """
        entry = self._active.get(query_id)
        if entry is not None:
            ctx = entry.ctx
            error: dict[str, Any] | None = None
            if ctx.error_code:
                error = {
                    "code": ctx.error_code,
                    "message": ctx.error_message or "",
                    "trace_id": ctx.trace_id,
                    "details": ctx.error_details,
                }
            return {
                "query_id": query_id,
                "public_id": query_id,
                "question": ctx.question,
                "status": ctx.state.value,
                "columns": ctx.result.columns if ctx.result else [],
                "rows": ctx.result.rows if ctx.result else [],
                "row_count": ctx.result.row_count if ctx.result else 0,
                "elapsed_ms": ctx.elapsed_ms(),
                "sql_text": ctx.sql_text,
                "sql_fingerprint": ctx.sql_fingerprint,
                "policy_hash": ctx.scope.policy_hash if ctx.scope else None,
                "tokens_in": ctx.tokens_in,
                "tokens_out": ctx.tokens_out,
                "cost": ctx.cost,
                "model_code": ctx.model_code,
                "mdl_version": ctx.mdl_version,
                "step_ms": ctx.step_ms,
                "error": error,
            }

        # 前端拿的是 SSE 下发的 `uuid.hex`，历史列表给的是数字主键，两种都得能回查
        ref_kind, ref_key = query_repo.resolve_query_ref(query_id)
        async with self._session_factory() as session:
            if ref_kind == "id":
                row = await query_repo.get_query_log(
                    session, query_id=int(ref_key), subject_id=sub
                )
            else:
                row = await query_repo.get_query_log_by_public_id(
                    session, public_id=ref_key, subject_id=sub
                )
        if row is None:
            raise ApiError(404, "QUERY_NOT_FOUND", "记录不存在")
        persisted_error: dict[str, Any] | None = None
        if row["error_code"]:
            persisted_error = {
                "code": row["error_code"],
                "message": "查询未成功，详见失败原因码",
                "trace_id": row["trace_id"],
                "details": None,
            }
        return {
            "query_id": str(row["id"]),
            "public_id": str(row["public_id"]) if row.get("public_id") else None,
            "question": row["question"],
            "status": row["status"],
            "columns": [],
            "rows": [],
            # 失败/取消的记录没有结果集，rows_returned 为 NULL；这里必须落成 0，
            # 否则 int 型响应字段会在校验阶段抛错，把「一条失败历史」变成 503。
            "row_count": row["rows_returned"] or 0,
            "elapsed_ms": row["duration_ms"] or 0,
            "sql_text": row["sql_text"],
            "sql_fingerprint": row["sql_fingerprint"],
            "policy_hash": row["policy_hash"],
            "tokens_in": row["tokens_in"],
            "tokens_out": row["tokens_out"],
            "cost": row["cost"],
            "model_code": row["model_code"],
            "mdl_version": row["mdl_version"],
            "step_ms": row["step_ms"] or {},
            "error": persisted_error,
        }
