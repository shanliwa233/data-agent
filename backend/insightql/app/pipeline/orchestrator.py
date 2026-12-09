"""编排状态机：按固定主链路推进，异常分支落 `clarify / failed / denied`。

任一节点失败都必须落计时、`error_code` 与事件帧，**不允许静默 catch**：
- `ApiError` 按业务码映射到 `denied` / `failed`；
- 未预期异常收敛为 `UPSTREAM_UNAVAILABLE`，不回显堆栈；
- 权限拒绝走 `data.deny`，Guard 拦截走 `sql.blocked`，终态走 `data.query`。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from time import perf_counter
from typing import Any

from app.core.errors import ApiError
from app.pipeline.context import QueryContext
from app.pipeline.ports import (
    AuditPort,
    AuthzPort,
    ExecPort,
    GuardPort,
    InsightPort,
    IntentPort,
    RecallPort,
    SqlGenPort,
)
from app.pipeline.states import TERMINAL_STATES, State
from app.services.guard import GuardContext

logger = logging.getLogger(__name__)

SpanHook = Callable[[str, str | None, str | None], None]


@dataclass(frozen=True)
class Ports:
    """编排器依赖束：真实装配在 `services.ask_service`，测试注入桩件。"""

    authz: AuthzPort
    recall: RecallPort
    intent: IntentPort
    generator: SqlGenPort
    guard: GuardPort
    executor: ExecPort
    insight: InsightPort
    audit: AuditPort


class Orchestrator:
    """一次问数的状态推进器；上下文与事件日志在 `QueryContext` 内。"""

    def __init__(
        self,
        ctx: QueryContext,
        ports: Ports,
        span_hook: SpanHook | None = None,
    ) -> None:
        self._ctx = ctx
        self._ports = ports
        self._span_hook = span_hook or (lambda _span, _step, _code: None)

    async def run(self) -> QueryContext:
        """首次受理：先鉴权，再推进主链路；澄清分支会提前停在 `clarify`。"""
        try:
            await self._authz()
            if self._ctx.state in {State.DENIED, State.FAILED}:
                return self._ctx
            await self._flow()
        except ApiError as exc:
            await self._fail_from_api(exc)
        except Exception as exc:
            logger.error(
                "pipeline unexpected error",
                extra={
                    "event": "pipeline.error",
                    "trace_id": self._ctx.trace_id,
                    "error": str(exc),
                },
            )
            await self._fail_unexpected()
        finally:
            # 澄清分支不关闭日志，续跑同一轮还要追加帧；终态才关闭广播。
            if self._ctx.state in TERMINAL_STATES:
                self._ctx.events.close()
        return self._ctx

    async def resume(self, answer: str, option_id: str | None) -> QueryContext:
        """澄清答案续跑同一轮：轮次 +1，从意图/召回继续，不重放权限点。"""
        self._ctx.clarify_round += 1
        self._ctx.clarify_answer = answer or option_id or ""
        self._transition(State.LINKING)
        try:
            await self._flow()
        except ApiError as exc:
            await self._fail_from_api(exc)
        except Exception as exc:
            logger.error(
                "pipeline resume error",
                extra={
                    "event": "pipeline.error",
                    "trace_id": self._ctx.trace_id,
                    "error": str(exc),
                },
            )
            await self._fail_unexpected()
        finally:
            if self._ctx.state in TERMINAL_STATES:
                self._ctx.events.close()
        return self._ctx

    async def _flow(self) -> None:
        if self._ctx.state in {State.DENIED, State.FAILED}:
            return
        await self._intent_and_recall()
        if self._ctx.state is State.CLARIFY:
            return
        await self._generate()
        await self._guard()
        if self._ctx.state is State.FAILED:
            return
        await self._execute()
        await self._answer()

    # -- 节点 -------------------------------------------------------------

    async def _authz(self) -> None:
        self._transition(State.AUTHZ)
        allowed, policy_hash = await self._ports.authz.check_ask(
            self._ctx.sub, self._ctx.token
        )
        if not allowed:
            await self._deny("缺少问数权限", policy_hash)
            return
        scope = await self._ports.authz.data_scope(
            self._ctx.sub, self._ctx.datasource_code or "", self._ctx.token
        )
        if not scope.tables:
            await self._deny("当前账号在该数据源上没有可见表", scope.policy_hash)
            return
        self._ctx.scope = scope
        self._transition(State.LINKING)

    async def _intent_and_recall(self) -> None:
        started = perf_counter()
        scope = self._ctx.scope
        if scope is None:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "数据范围缺失")
        intent = self._ports.intent.analyze(self._ctx.question, self._ctx.clarify_round)
        self._ctx.intent = intent
        if intent.needs_clarify:
            self._transition(State.CLARIFY)
            self._ctx.events.append(
                "clarify",
                {
                    "question": intent.clarify_question,
                    "options": intent.candidates,
                    "missing": intent.missing,
                    "round": self._ctx.clarify_round + 1,
                },
            )
            return

        recall = await self._ports.recall.recall(
            self._effective_question(), scope, self._ctx.clarify_round
        )
        self._ctx.recall = recall
        step_ms = int((perf_counter() - started) * 1000)
        self._ctx.record_step("recall", step_ms)
        self._ctx.events.append(
            "recall",
            {
                "tables": [table.name for table in recall.tables],
                "terms": [
                    column.name
                    for table in recall.tables
                    for column in table.columns
                ],
                "metrics": [metric.code for metric in recall.metrics],
                "examples": len(recall.examples),
                "values": len(recall.values),
                "confidence": recall.confidence,
                "low_confidence": recall.low_confidence,
                "second_recall": recall.second_recall,
                "modes": recall.modes,
                "duration_ms": step_ms,
            },
        )
        if recall.need_clarify:
            # 置信度 < 0.5：先反问，不带着猜测去生成（docs/02 §5.4）。
            self._transition(State.CLARIFY)
            self._ctx.events.append(
                "clarify",
                {
                    "question": "你更想看哪张表的数据？",
                    "options": recall.candidates,
                    "missing": ["table"],
                    "confidence": recall.confidence,
                    "round": self._ctx.clarify_round + 1,
                },
            )

    def _effective_question(self) -> str:
        """澄清续跑时把用户补充拼进检索文本；原问题仍按首次原文落库。"""
        if not self._ctx.clarify_answer:
            return self._ctx.question
        return f"{self._ctx.question}（补充：{self._ctx.clarify_answer}）"

    async def _generate(self) -> None:
        self._transition(State.GENERATING)
        started = perf_counter()
        generated = await self._ports.generator.generate(self._ctx)
        self._ctx.sql_text = generated.sql
        self._ctx.model_code = generated.model_code
        self._ctx.prompt_version = generated.prompt_version
        self._ctx.tokens_in = generated.tokens_in
        self._ctx.tokens_out = generated.tokens_out
        self._ctx.cost = generated.cost
        from app.core.fingerprint import sql_fingerprint

        self._ctx.sql_fingerprint = sql_fingerprint(generated.sql)
        self._ctx.record_step("generate", int((perf_counter() - started) * 1000))
        self._ctx.events.append(
            "generate",
            {
                "model": generated.model_code,
                "sql_fingerprint": self._ctx.sql_fingerprint,
                "mdl_version": self._ctx.mdl_version,
                "duration_ms": self._ctx.step_ms.get("generate", 0),
            },
        )
        self._transition(State.GUARDING)

    async def _guard(self) -> None:
        started = perf_counter()
        recall = self._ctx.recall
        scope = self._ctx.scope
        if recall is None or scope is None:
            await self._fail(State.FAILED, "UPSTREAM_UNAVAILABLE", "召回上下文缺失")
            return
        guard_ctx = GuardContext(
            allowed_tables=[table.name for table in recall.tables],
            allowed_columns=[column.name for table in recall.tables for column in table.columns],
            deny_columns=list(scope.deny_columns),
            row_filter=scope.row_filter,
            max_rows=self._ctx.datasource_max_rows or 5000,
        )
        result = self._ports.guard.check(self._ctx.sql_text or "", guard_ctx)
        self._ctx.guard = result
        self._ctx.record_step("guard", int((perf_counter() - started) * 1000))
        self._ctx.events.append(
            "guard",
            {
                "passed": result.passed,
                "rule": result.rule,
                "retry_count": result.retry_count,
            },
        )
        if not result.passed:
            await self._ports.audit.record_blocked(self._ctx, result.rule or "unknown")
            self._ctx.audit_recorded = True
            await self._fail(
                State.FAILED,
                "SQL_REJECTED",
                "语句未通过安全校验",
                details={"rule": result.rule},
            )
            return
        self._transition(State.EXECUTING)

    async def _execute(self) -> None:
        sql = self._ctx.guard.cleaned_sql if self._ctx.guard else (self._ctx.sql_text or "")
        result = await self._ports.executor.execute(self._ctx, sql)
        self._ctx.result = result
        self._ctx.record_step("execute", result.duration_ms)
        self._ctx.events.append(
            "execute",
            {
                "row_count": result.row_count,
                "truncated": result.truncated,
                "duration_ms": result.duration_ms,
            },
        )
        self._transition(State.ANSWERING)

    async def _answer(self) -> None:
        result = self._ctx.result
        if result is None:
            await self._fail(State.FAILED, "UPSTREAM_UNAVAILABLE", "执行结果缺失")
            return
        try:
            self._ctx.bullets = self._ports.insight.summarize(
                result.columns, result.rows
            )
        except Exception as exc:
            logger.warning(
                "insight failed",
                extra={"trace_id": self._ctx.trace_id, "error": str(exc)},
            )
            self._ctx.bullets = []
        self._ctx.events.append("insight", {"bullets": self._ctx.bullets})

        self._ctx.events.append(
            "done",
            {
                "query_id": self._ctx.query_id,
                "row_count": result.row_count,
                "columns": result.columns,
                "rows": result.rows,
                "truncated": result.truncated,
            },
        )
        self._transition(State.DONE)
        await self._ports.audit.record_terminal(self._ctx, status="success", error_code=None)

    # -- 分支与收尾 -------------------------------------------------------

    async def _deny(self, reason: str, policy_hash: str) -> None:
        self._transition(State.DENIED)
        self._ctx.error_code = "AUTHZ_DENIED"
        self._ctx.error_message = reason
        self._ctx.error_details = {"policy_hash": policy_hash}
        await self._ports.audit.record_deny(self._ctx, reason)
        self._ctx.audit_recorded = True
        self._emit_error("AUTHZ_DENIED", reason, {"policy_hash": policy_hash})

    async def _fail(
        self,
        state: State,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        self._transition(state)
        self._ctx.error_code = code
        self._ctx.error_message = message
        self._ctx.error_details = details or {}
        self._span_hook("t2sql.guard", "guard", code)
        self._emit_error(code, message, self._ctx.error_details)

    async def _fail_from_api(self, exc: ApiError) -> None:
        state = State.DENIED if exc.code == "AUTHZ_DENIED" else State.FAILED
        self._transition(state)
        self._ctx.error_code = exc.code
        self._ctx.error_message = exc.message
        self._ctx.error_details = exc.details
        await self._ports.audit.record_terminal(
            self._ctx, status=state.value, error_code=exc.code
        )
        self._ctx.audit_recorded = True
        self._emit_error(exc.code, exc.message, exc.details)

    async def _fail_unexpected(self) -> None:
        self._transition(State.FAILED)
        self._ctx.error_code = "UPSTREAM_UNAVAILABLE"
        self._ctx.error_message = "服务暂不可用，请稍后重试"
        await self._ports.audit.record_terminal(
            self._ctx, status="failed", error_code="UPSTREAM_UNAVAILABLE"
        )
        self._ctx.audit_recorded = True
        self._emit_error("UPSTREAM_UNAVAILABLE", self._ctx.error_message, {})

    def _emit_error(self, code: str, message: str, details: dict[str, Any]) -> None:
        self._ctx.events.append(
            "error",
            {
                "code": code,
                "message": message,
                "trace_id": self._ctx.trace_id,
                "details": details,
            },
        )

    def _transition(self, target: State) -> None:
        current = self._ctx.state
        from app.pipeline.states import can_transition

        if not can_transition(current, target):
            raise RuntimeError(f"非法状态迁移：{current.value} → {target.value}")
        self._ctx.state = target
