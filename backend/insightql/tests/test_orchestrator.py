"""编排器单测：主链路帧序、denied / failed / clarify 分支、审计与 error_code 落账。"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from app.clients.authz import DataScope
from app.core.errors import ApiError
from app.pipeline.context import QueryContext
from app.pipeline.orchestrator import Orchestrator, Ports
from app.pipeline.ports import GeneratedSql
from app.pipeline.states import State
from app.services.executor import ExecResult
from app.services.guard import GuardContext, GuardResult
from app.services.intent import IntentResult
from app.services.recall import RecallContext, RecallTable


def _scope() -> DataScope:
    return DataScope(
        datasource="live_dw",
        tables=["*"],
        row_filter="region = '华东'",
        deny_columns=[],
        mask_columns={},
        policy_hash="ph123456",
        expires_in=60,
    )


def _recall() -> RecallContext:
    return RecallContext(
        tables=[RecallTable(name="dws_sales", comment="销售额", score=1.0, columns=[])],
        row_filter="region = '华东'",
        deny_columns=[],
        mask_columns={},
        policy_hash="ph123456",
    )


@dataclass
class FakeAudit:
    events: list[tuple[str, str, str | None]] = field(default_factory=list)

    async def record_terminal(
        self, ctx: QueryContext, *, status: str, error_code: str | None
    ) -> None:
        self.events.append(("terminal", status, error_code))

    async def record_deny(self, ctx: QueryContext, reason: str) -> None:
        self.events.append(("deny", reason, "AUTHZ_DENIED"))

    async def record_blocked(self, ctx: QueryContext, rule: str) -> None:
        self.events.append(("blocked", rule, "GUARD_BLOCK"))


class FakeAuthz:
    def __init__(self, allow: bool = True, raise_error: ApiError | None = None) -> None:
        self._allow = allow
        self._raise = raise_error

    async def check_ask(self, sub: str, token: str) -> tuple[bool, str]:
        if self._raise is not None:
            raise self._raise
        return self._allow, "ph123456"

    async def data_scope(self, sub: str, datasource: str, token: str) -> DataScope:
        return _scope()


class FakeRecall:
    async def recall(
        self, question: str, scope: DataScope, clarify_round: int = 0
    ) -> RecallContext:
        return _recall()

    async def visible_schema(self, scope: DataScope) -> tuple[list[str], list[str]]:
        recall = _recall()
        return (
            [table.name for table in recall.tables],
            [column.name for table in recall.tables for column in table.columns],
        )


class FakeIntent:
    def __init__(self, result: IntentResult) -> None:
        self._result = result

    def analyze(self, question: str, clarify_round: int) -> IntentResult:
        return self._result


class FakeGenerator:
    def __init__(self, repairs: list[str] | None = None) -> None:
        self._repairs = list(repairs) if repairs else []
        self.repair_calls: list[tuple[int, str]] = []

    async def generate(self, ctx: QueryContext) -> GeneratedSql:
        return GeneratedSql(
            sql="SELECT gmv FROM dws_sales LIMIT 100",
            model_code="sql-v3",
            prompt_version="sql_generate@v2",
        )

    async def repair(self, ctx: QueryContext, request: Any) -> GeneratedSql:
        self.repair_calls.append((request.attempt, request.error_code))
        sql = self._repairs.pop(0) if self._repairs else "SELECT gmv FROM dws_sales LIMIT 100"
        return GeneratedSql(
            sql=sql,
            model_code="sql-v3",
            prompt_version="sql_fix@v2",
        )


class FakeGuard:
    def __init__(self, *results: GuardResult) -> None:
        self._results = list(results)

    def check(self, sql: str, guard_ctx: GuardContext) -> GuardResult:
        if len(self._results) > 1:
            return self._results.pop(0)
        return self._results[0]


class FakeExec:
    def __init__(
        self, failures: list[ApiError] | None = None, empty: bool = False
    ) -> None:
        self._failures = list(failures) if failures else []
        self._empty = empty

    async def execute(self, ctx: QueryContext, sql: str) -> ExecResult:
        if self._failures:
            raise self._failures.pop(0)
        if self._empty:
            return ExecResult(
                columns=["gmv"], rows=[], row_count=0, truncated=False, duration_ms=5
            )
        return ExecResult(
            columns=["gmv"], rows=[[100]], row_count=1, truncated=False, duration_ms=5
        )


class FakeInsight:
    def summarize(self, columns: list[str], rows: list[list[object]]) -> list[str]:
        return ["返回 1 行"]

    def chart(self, columns: list[str], rows: list[list[object]]) -> dict[str, object]:
        return {"type": "kpi", "x": None, "y": "gmv", "reason": "单值结果"}


def _ctx() -> QueryContext:
    return QueryContext(
        query_id="q-1",
        trace_id="trace-1",
        sub="sub_10231",
        token="tok",
        question="近 7 天销售额",
        datasource_code="live_dw",
    )


def _ports(audit: FakeAudit, **overrides: object) -> Ports:
    base: dict[str, object] = {
        "authz": FakeAuthz(),
        "recall": FakeRecall(),
        "intent": FakeIntent(
            IntentResult(slots={"time_range": "近 7 天", "dimension": None, "metric": "销售额"})
        ),
        "generator": FakeGenerator(),
        "guard": FakeGuard(GuardResult(passed=True, rule=None, cleaned_sql="SELECT 1")),
        "executor": FakeExec(),
        "insight": FakeInsight(),
        "audit": audit,
    }
    base.update(overrides)
    return Ports(**base)  # type: ignore[arg-type]


def test_happy_path_emits_frames_in_order() -> None:
    audit = FakeAudit()
    orchestrator = Orchestrator(_ctx(), _ports(audit))
    ctx = asyncio.run(orchestrator.run())

    assert ctx.state is State.DONE
    events = [frame.event for frame in ctx.events.replay_after(0)]
    assert events == ["recall", "generate", "guard", "execute", "insight", "done"]
    assert ctx.result is not None
    assert ctx.result.row_count == 1
    assert audit.events == [("terminal", "success", None)]
    assert ctx.error_code is None
    done = ctx.events.replay_after(0)[-1]
    assert done.payload["chart"]["type"] == "kpi"


def test_empty_result_gets_readable_hint() -> None:
    """0 行不是错误，但 done 帧必须带上可读解释，页面上才不会只留一张空表。"""
    audit = FakeAudit()
    orchestrator = Orchestrator(_ctx(), _ports(audit, executor=FakeExec(empty=True)))
    ctx = asyncio.run(orchestrator.run())

    assert ctx.state is State.DONE
    assert ctx.result is not None
    assert ctx.result.row_count == 0
    assert ctx.empty_hint and "没有数据" in ctx.empty_hint
    assert ctx.events.replay_after(0)[-1].payload["empty_hint"] == ctx.empty_hint


def test_empty_result_with_row_filters_blames_scope() -> None:
    """行级权限生效时，0 行要先提示「可能是可见范围挡住」，而不是让用户调口径。"""
    audit = FakeAudit()
    guard = FakeGuard(
        GuardResult(passed=True, rule=None, cleaned_sql="SELECT 1", filters_applied=2)
    )
    orchestrator = Orchestrator(
        _ctx(), _ports(audit, executor=FakeExec(empty=True), guard=guard)
    )
    ctx = asyncio.run(orchestrator.run())

    assert ctx.state is State.DONE
    assert ctx.empty_hint and "数据范围" in ctx.empty_hint


def test_non_empty_result_has_no_hint() -> None:
    audit = FakeAudit()
    orchestrator = Orchestrator(_ctx(), _ports(audit))
    ctx = asyncio.run(orchestrator.run())

    assert ctx.empty_hint is None
    assert ctx.events.replay_after(0)[-1].payload["empty_hint"] is None


def test_denied_branch_records_deny_and_error_frame() -> None:
    audit = FakeAudit()
    ports = _ports(audit, authz=FakeAuthz(allow=False))
    ctx = asyncio.run(Orchestrator(_ctx(), ports).run())

    assert ctx.state is State.DENIED
    assert ctx.error_code == "AUTHZ_DENIED"
    assert audit.events[0][0] == "deny"
    last = ctx.events.replay_after(0)[-1]
    assert last.event == "error"
    assert last.payload["code"] == "AUTHZ_DENIED"


def test_guard_blocked_fails_with_rule_and_audit() -> None:
    audit = FakeAudit()
    guard = FakeGuard(GuardResult(passed=False, rule="FORBIDDEN_STATEMENT", cleaned_sql=""))
    ports = _ports(audit, guard=guard)
    ctx = asyncio.run(Orchestrator(_ctx(), ports).run())

    assert ctx.state is State.FAILED
    assert ctx.error_code == "SQL_REJECTED"
    assert audit.events[0][0] == "blocked"
    guard_frame = next(f for f in ctx.events.replay_after(0) if f.event == "guard")
    assert guard_frame.payload["passed"] is False
    error_frame = next(f for f in ctx.events.replay_after(0) if f.event == "error")
    assert len(error_frame.payload["details"]["hints"]) == 3
    assert error_frame.payload["details"]["fix_attempts"] == 2


def test_guard_block_then_fix_succeeds() -> None:
    """第一次被拦 → 回灌 sql_fix 一次 → 第二次通过，主链路继续到 DONE。"""
    audit = FakeAudit()
    blocked = GuardResult(passed=False, rule="STAR_COLUMN", cleaned_sql="")
    passed = GuardResult(passed=True, rule=None, cleaned_sql="SELECT gmv FROM dws_sales LIMIT 100")
    generator = FakeGenerator(repairs=["SELECT gmv FROM dws_sales LIMIT 100"])
    ports = _ports(audit, guard=FakeGuard(blocked, passed), generator=generator)
    ctx = asyncio.run(Orchestrator(_ctx(), ports).run())

    assert ctx.state is State.DONE
    assert ctx.guard_retries == 1
    assert generator.repair_calls == [(1, "GUARD_BLOCK")]
    assert [f.event for f in ctx.events.replay_after(0)].count("guard") == 2


def test_execute_rejected_then_fix_succeeds() -> None:
    """执行预检失败（SQL_REJECTED）属 SQL 自身问题，修正一次后应成功。"""
    audit = FakeAudit()
    generator = FakeGenerator(
        repairs=["SELECT gmv FROM dws_sales WHERE dt >= '2026-12-01' LIMIT 100"]
    )
    executor = FakeExec(failures=[ApiError(422, "SQL_REJECTED", "EXPLAIN 失败")])
    ports = _ports(audit, generator=generator, executor=executor)
    ctx = asyncio.run(Orchestrator(_ctx(), ports).run())

    assert ctx.state is State.DONE
    assert generator.repair_calls == [(1, "SQL_REJECTED")]
    assert ctx.guard_retries == 1


def test_execute_upstream_error_not_retried() -> None:
    """连接类故障不进入修正循环，直接按 UPSTREAM_UNAVAILABLE 终态。"""
    audit = FakeAudit()
    generator = FakeGenerator()
    executor = FakeExec(failures=[ApiError(503, "UPSTREAM_UNAVAILABLE", "数据源不可用")])
    ports = _ports(audit, generator=generator, executor=executor)
    ctx = asyncio.run(Orchestrator(_ctx(), ports).run())

    assert ctx.state is State.FAILED
    assert ctx.error_code == "UPSTREAM_UNAVAILABLE"
    assert generator.repair_calls == []


def test_upstream_failure_fails_without_silent_catch() -> None:
    audit = FakeAudit()
    error = ApiError(503, "UPSTREAM_UNAVAILABLE", "模型不可用")
    ports = _ports(audit, authz=FakeAuthz(raise_error=error))
    ctx = asyncio.run(Orchestrator(_ctx(), ports).run())

    assert ctx.state is State.FAILED
    assert ctx.error_code == "UPSTREAM_UNAVAILABLE"
    assert any(event[0] == "terminal" for event in audit.events)


def test_clarify_stops_then_resumes_to_done() -> None:
    audit = FakeAudit()
    pending = IntentResult(
        slots={"time_range": None, "dimension": None, "metric": None},
        missing=["time_range"],
        candidates=["近 7 天"],
        needs_clarify=True,
    )
    resolved = IntentResult(
        slots={"time_range": "近 7 天", "dimension": None, "metric": None},
        missing=[],
        needs_clarify=False,
    )
    intent = FakeIntent(pending)
    ports = _ports(audit, intent=intent)
    orchestrator = Orchestrator(_ctx(), ports)
    ctx = asyncio.run(orchestrator.run())
    assert ctx.state is State.CLARIFY
    clarify_frame = next(f for f in ctx.events.replay_after(0) if f.event == "clarify")
    assert clarify_frame.payload["options"] == ["近 7 天"]

    intent._result = resolved
    ctx = asyncio.run(orchestrator.resume("近 7 天", None))
    assert ctx.state is State.DONE
    assert ctx.clarify_round == 1


def test_pipeline_emits_fixed_spans() -> None:
    """7 个固定 span 中的编排段必须真实上报，名字不随表名或用户变化。"""
    from opentelemetry import trace
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from app.core.telemetry import setup_telemetry

    setup_telemetry("")
    provider = trace.get_tracer_provider()
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))  # type: ignore[attr-defined]

    audit = FakeAudit()
    ctx = asyncio.run(Orchestrator(_ctx(), _ports(audit)).run())

    assert ctx.state is State.DONE
    names = {span.name for span in exporter.get_finished_spans()}
    assert {
        "t2sql.authz",
        "t2sql.schema_link",
        "t2sql.generate",
        "t2sql.guard",
        "t2sql.exec",
        "t2sql.insight",
    } <= names
