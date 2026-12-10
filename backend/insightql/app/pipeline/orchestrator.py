"""编排状态机：按固定主链路推进，异常分支落 `clarify / failed / denied`。

任一节点失败都必须落计时、`error_code` 与事件帧，**不允许静默 catch**：
- `ApiError` 按业务码映射到 `denied` / `failed`；
- 未预期异常收敛为 `UPSTREAM_UNAVAILABLE`，不回显堆栈；
- 权限拒绝走 `data.deny`，Guard 拦截走 `sql.blocked`，终态走 `data.query`。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from time import perf_counter
from typing import Any, Final

from app.core.errors import ApiError
from app.core.metrics import observe_sql_exec
from app.core.telemetry import traced
from app.pipeline.context import QueryContext
from app.pipeline.ports import (
    AuditPort,
    AuthzPort,
    ExecPort,
    GeneratedSql,
    GuardPort,
    InsightPort,
    IntentPort,
    RecallPort,
    RepairRequest,
    SqlGenPort,
    WindowPort,
)
from app.pipeline.states import (
    SPAN_AUTHZ,
    SPAN_EXEC,
    SPAN_GENERATE,
    SPAN_GUARD,
    SPAN_INSIGHT,
    SPAN_SCHEMA_LINK,
    TERMINAL_STATES,
    State,
)
from app.services.guard import GuardContext

logger = logging.getLogger(__name__)

SpanHook = Callable[[str, str | None, str | None], None]

#: 自修正上限：Guard 拦截或执行预检失败后最多重生成 2 次（docs/02 §6.5）。
MAX_FIX_ATTEMPTS = 2

#: 单次问数整链路硬超时的默认值（秒）；真实值由 `Settings.ask_timeout_seconds` 注入。
DEFAULT_PIPELINE_TIMEOUT_S: Final = 90.0

#: 超时终态的错误码：与 `UPSTREAM_UNAVAILABLE`（上游真坏）区分，看板上分开统计。
ASK_TIMEOUT_CODE: Final = "ASK_TIMEOUT"
ASK_TIMEOUT_MESSAGE: Final = "查询超时，请缩小时间范围或稍后重试"

#: 修正耗尽后的三个可能原因：给用户可执行的方向，而不是「查询失败」四个字。
FIX_HINTS: tuple[str, ...] = (
    "时间范围过大：补充或收窄 dt 条件",
    "口径不存在：确认指标是否已在语义层登记",
    "字段无权限：当前账号可见列不含该字段，可在历史记录页申请权限",
)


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
    #: 覆盖区间前置校验；测试桩件可以不给，缺省即跳过校验。
    window: WindowPort | None = None


class Orchestrator:
    """一次问数的状态推进器；上下文与事件日志在 `QueryContext` 内。"""

    def __init__(
        self,
        ctx: QueryContext,
        ports: Ports,
        span_hook: SpanHook | None = None,
        timeout_s: float = DEFAULT_PIPELINE_TIMEOUT_S,
    ) -> None:
        self._ctx = ctx
        self._ports = ports
        self._span_hook = span_hook or (lambda _span, _step, _code: None)
        self._timeout_s = timeout_s

    async def run(self) -> QueryContext:
        """首次受理：先鉴权，再推进主链路；澄清分支会提前停在 `clarify`。

        整条主链路带**硬超时**：W11 现场遇到过一次问数挂起 8 分钟无终态
        （`query_log` 停在 `received`、指标不增、并发槽不释放），只靠下游各自
        的超时挡不住——模型重试、连池等待都可能叠加。超时按 `ASK_TIMEOUT` 收口，
        与「上游真的不可用」区分开，便于看板上把慢和坏分开统计。
        """
        try:
            await self._authz()
            if self._ctx.state in {State.DENIED, State.FAILED}:
                return self._ctx
            async with asyncio.timeout(self._timeout_s):
                await self._flow()
        except TimeoutError:
            await self._fail_timeout()
        except ApiError as exc:
            await self._fail_from_api(exc)
        except Exception as exc:
            logger.error(
                "pipeline unexpected error",
                extra={
                    "event": "pipeline.error",
                    "trace_id": self._ctx.trace_id,
                    "error": str(exc)[:200],
                },
                # 只留一句 str(exc) 根本定位不到行；堆栈只进 Loki，不回给用户。
                exc_info=True,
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
            async with asyncio.timeout(self._timeout_s):
                await self._flow()
        except TimeoutError:
            await self._fail_timeout()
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
        await self._precheck_window()
        await self._generate()
        if not await self._guard_with_fix():
            return
        await self._execute_with_fix()
        if self._ctx.state is State.FAILED:
            return
        await self._answer()

    # -- 节点 -------------------------------------------------------------

    @traced(SPAN_AUTHZ)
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
        (
            self._ctx.allowed_tables,
            self._ctx.allowed_columns,
        ) = await self._ports.recall.visible_schema(scope)
        self._transition(State.LINKING)

    @traced(SPAN_SCHEMA_LINK)
    async def _intent_and_recall(self) -> None:
        started = perf_counter()
        scope = self._ctx.scope
        if scope is None:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "数据范围缺失")
        intent = self._ports.intent.analyze(self._effective_question(), self._ctx.clarify_round)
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
            # 前端按 `string[]` 渲染并原样回传补充文本，这里只给可读标签，不带 id。
            self._transition(State.CLARIFY)
            labels: list[str] = []
            for item in recall.candidates or []:
                label = item.get("label") if isinstance(item, dict) else item
                text = str(label or "").strip()
                if text:
                    labels.append(text)
            self._ctx.events.append(
                "clarify",
                {
                    "question": "你更想看哪张表的数据？",
                    "options": labels,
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

    async def _precheck_window(self) -> None:
        """生成前校验数据覆盖区间：这段时间数仓没数据就不烧模型、不跑注定 0 行的 SQL。

        与 Guard 拦截的区别在于「原因不在 SQL 本身」：语法、权限、扫描量都合规，
        只是这段时间没有数据（或没有同比基数）。这类问题必须以可读的 422 收口，
        否则用户只会看到一张空表，反复改问句也改不对。
        """
        port = self._ports.window
        if port is None:
            return
        started = perf_counter()
        await port.check(self._effective_question(), self._ctx.datasource_code or "")
        # 不新增 `step_ms` 键：那是固定 5 键的口径（docs/02 §62），校验耗时只进日志，
        # 真要看看板就按 `ask.window_check` 事件统计，别为了一个探针改动对外口径。
        logger.debug(
            "window precheck done",
            extra={
                "event": "ask.window_check",
                "duration_ms": int((perf_counter() - started) * 1000),
                "trace_id": self._ctx.trace_id,
            },
        )

    @traced(SPAN_GENERATE)
    async def _generate(self) -> None:
        self._transition(State.GENERATING)
        started = perf_counter()
        generated = await self._ports.generator.generate(self._ctx)
        self._apply_generated(generated)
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

    def _apply_generated(self, generated: GeneratedSql) -> None:
        """把模型产出写回上下文；首次生成与自修正走同一条回填路径，避免字段漏写。"""
        from app.core.fingerprint import sql_fingerprint

        self._ctx.sql_text = generated.sql
        self._ctx.model_code = generated.model_code
        self._ctx.prompt_version = generated.prompt_version
        self._ctx.tokens_in = generated.tokens_in
        self._ctx.tokens_out = generated.tokens_out
        self._ctx.cost = generated.cost
        self._ctx.sql_fingerprint = sql_fingerprint(generated.sql)

    @traced(SPAN_GUARD)
    async def _guard_once(self) -> bool:
        """跑一次 Guard 并把结果落到上下文；通过时推进到 `executing`。"""
        started = perf_counter()
        recall = self._ctx.recall
        scope = self._ctx.scope
        if recall is None or scope is None:
            await self._fail(State.FAILED, "UPSTREAM_UNAVAILABLE", "召回上下文缺失")
            return False
        guard_ctx = GuardContext(
            allowed_tables=self._ctx.allowed_tables
            or [table.name for table in recall.tables],
            allowed_columns=self._ctx.allowed_columns
            or [column.name for table in recall.tables for column in table.columns],
            deny_columns=list(scope.deny_columns),
            row_filter=scope.row_filter,
            max_rows=self._ctx.datasource_max_rows or 5000,
            dialect=self._ctx.datasource_dialect,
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
                "fix_attempts": self._ctx.guard_retries,
                "filters_applied": result.filters_applied,
            },
        )
        if result.passed:
            self._transition(State.EXECUTING)
        return result.passed

    async def _guard_with_fix(self) -> bool:
        """Guard 拦截即回灌 `sql_fix` 修正，最多 2 次；仍失败记 `sql.blocked` 并终态。"""
        for attempt in range(MAX_FIX_ATTEMPTS + 1):
            if await self._guard_once():
                return True
            if self._ctx.state is State.FAILED:
                return False
            if attempt >= MAX_FIX_ATTEMPTS:
                break
            rule = self._ctx.guard.rule if self._ctx.guard else "unknown"
            if not await self._try_repair(
                "GUARD_BLOCK", f"未通过安全校验：{rule}", attempt + 1
            ):
                break

        rule = self._ctx.guard.rule if self._ctx.guard else "unknown"
        await self._ports.audit.record_blocked(self._ctx, rule or "unknown")
        self._ctx.audit_recorded = True
        await self._fail(
            State.FAILED,
            "SQL_REJECTED",
            "语句未通过安全校验",
            details={
                "rule": rule,
                "fix_attempts": self._ctx.guard_retries,
                "hints": list(FIX_HINTS),
            },
        )
        return False

    @traced(SPAN_EXEC)
    async def _execute(self) -> None:
        sql = self._ctx.guard.cleaned_sql if self._ctx.guard else (self._ctx.sql_text or "")
        result = await self._ports.executor.execute(self._ctx, sql)
        observe_sql_exec(self._ctx.datasource_code, result.duration_ms / 1000.0)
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

    async def _execute_with_fix(self) -> None:
        """执行预检失败属「SQL 自身有问题」，回灌修正；连接类故障直接上抛，不浪费重试。"""
        for attempt in range(MAX_FIX_ATTEMPTS + 1):
            try:
                await self._execute()
                return
            except ApiError as exc:
                if exc.code != "SQL_REJECTED":
                    raise
                if attempt >= MAX_FIX_ATTEMPTS:
                    raise ApiError(
                        422,
                        "SQL_REJECTED",
                        "查询未能通过预检，请补充时间范围或收敛查询条件",
                        details={
                            "fix_attempts": self._ctx.guard_retries,
                            "hints": list(FIX_HINTS),
                        },
                    ) from exc
                if not await self._try_repair("SQL_REJECTED", exc.message, attempt + 1):
                    raise
                if not await self._guard_once():
                    rule = self._ctx.guard.rule if self._ctx.guard else "unknown"
                    await self._ports.audit.record_blocked(self._ctx, rule or "unknown")
                    self._ctx.audit_recorded = True
                    await self._fail(
                        State.FAILED,
                        "SQL_REJECTED",
                        "语句未通过安全校验",
                        details={"rule": rule, "hints": list(FIX_HINTS)},
                    )
                    return

    async def _try_repair(self, code: str, message: str, attempt: int) -> bool:
        """重生成一版 SQL；模型不可用或模板渲染失败时不中断主链路，交由上层判失败。"""
        if self._ctx.state is State.EXECUTING:
            self._transition(State.GUARDING)
        self._transition(State.GENERATING)
        started = perf_counter()
        request = RepairRequest(
            sql=self._ctx.sql_text or "",
            error_code=code,
            error_message=message,
            attempt=attempt,
        )
        try:
            generated = await self._ports.generator.repair(self._ctx, request)
        except ApiError as exc:
            logger.warning(
                "sql fix unavailable",
                extra={
                    "event": "guard.retry",
                    "trace_id": self._ctx.trace_id,
                    "attempt": attempt,
                    "error_code": exc.code,
                    "error": exc.message,
                },
            )
            return False
        except Exception as exc:
            logger.warning(
                "sql fix failed",
                extra={
                    "event": "guard.retry",
                    "trace_id": self._ctx.trace_id,
                    "attempt": attempt,
                    "error": str(exc),
                },
            )
            return False

        self._ctx.guard_retries += 1
        self._apply_generated(generated)
        self._ctx.record_step("generate", int((perf_counter() - started) * 1000))
        self._ctx.events.append(
            "generate",
            {
                "model": generated.model_code,
                "sql_fingerprint": self._ctx.sql_fingerprint,
                "mdl_version": self._ctx.mdl_version,
                "repair_attempt": attempt,
                "reason": code,
                "duration_ms": self._ctx.step_ms.get("generate", 0),
            },
        )
        logger.info(
            "guard.retry",
            extra={
                "event": "guard.retry",
                "trace_id": self._ctx.trace_id,
                "sub": self._ctx.sub,
                "attempt": attempt,
                "reason": code,
                "sql_fingerprint": self._ctx.sql_fingerprint,
            },
        )
        self._transition(State.GUARDING)
        return True

    @traced(SPAN_INSIGHT)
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
        self._ctx.chart = self._choose_chart(result.columns, result.rows)
        if result.row_count == 0:
            # 0 行不是错误，但也不能只丢一张空表：说清「大概率是哪一类原因」，
            # 用户才知道该放宽时间、换口径，还是去申请权限。
            self._ctx.empty_hint = self._empty_hint()
        self._ctx.events.append(
            "insight", {"bullets": self._ctx.bullets, "chart": self._ctx.chart}
        )

        self._ctx.events.append(
            "done",
            {
                "query_id": self._ctx.query_id,
                "row_count": result.row_count,
                "columns": result.columns,
                "rows": result.rows,
                "truncated": result.truncated,
                "chart": self._ctx.chart,
                "empty_hint": self._ctx.empty_hint,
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

    def _choose_chart(
        self, columns: list[str], rows: list[list[object]]
    ) -> dict[str, Any]:
        """图表选型失败降级纯表格：洞察与图表都不能拖垮结果返回。"""
        try:
            return self._ports.insight.chart(columns, rows)
        except Exception as exc:
            logger.warning(
                "chart selection failed",
                extra={"trace_id": self._ctx.trace_id, "error": str(exc)},
            )
            return {"type": "table", "x": None, "y": None, "reason": "选型失败，降级表格"}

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

    async def _fail_timeout(self) -> None:
        """整条链路超时：留终态、留审计、留错误码，别让用户对着转圈等。"""
        if self._ctx.state in TERMINAL_STATES:
            # 超时与收尾撞在一起（例如 answer 已落 done）：保留业务结果，不回退状态。
            return
        elapsed_ms = self._ctx.elapsed_ms()
        logger.error(
            "pipeline timed out",
            extra={
                "event": "pipeline.timeout",
                "trace_id": self._ctx.trace_id,
                "query_id": self._ctx.query_id,
                "elapsed_ms": elapsed_ms,
                "timeout_s": self._timeout_s,
                "last_state": self._ctx.state.value,
            },
        )
        self._transition(State.FAILED)
        self._ctx.error_code = ASK_TIMEOUT_CODE
        self._ctx.error_message = ASK_TIMEOUT_MESSAGE
        await self._ports.audit.record_terminal(
            self._ctx, status="timeout", error_code=ASK_TIMEOUT_CODE
        )
        self._ctx.audit_recorded = True
        self._emit_error(
            ASK_TIMEOUT_CODE,
            ASK_TIMEOUT_MESSAGE,
            {"elapsed_ms": elapsed_ms, "timeout_s": self._timeout_s},
        )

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

    def _empty_hint(self) -> str:
        """0 行结果的解释：先给最可能的一类，再给可执行动作，不暴露 SQL 与表名。"""
        guard = self._ctx.guard
        if guard is not None and guard.filters_applied:
            return (
                "查询能跑通但没有命中任何数据。你的数据范围限制（行级条件）已生效，"
                "可能是它把数据全部过滤掉了；换个统计范围或找管理员确认可见范围。"
            )
        return (
            "查询能跑通，但这段条件下没有数据。常见原因：筛选条件过窄"
            "（例如把某个维度字段限定成了空值）、所选维度在这张汇总表里没有记录、"
            "或这段时间本来就没有数据。可以放宽时间范围或换个口径再问。"
        )

    def _transition(self, target: State) -> None:
        current = self._ctx.state
        from app.pipeline.states import can_transition

        if not can_transition(current, target):
            raise RuntimeError(f"非法状态迁移：{current.value} → {target.value}")
        self._ctx.state = target
