"""编排器单测：主链路帧序、denied / failed / clarify 分支、审计与 error_code 落账。"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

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


class FakeIntent:
    def __init__(self, result: IntentResult) -> None:
        self._result = result

    def analyze(self, question: str, clarify_round: int) -> IntentResult:
        return self._result


class FakeGenerator:
    async def generate(self, ctx: QueryContext) -> GeneratedSql:
        return GeneratedSql(
            sql="SELECT gmv FROM dws_sales LIMIT 100",
            model_code="sql-v3",
            prompt_version="sql_generate@v1",
        )


class FakeGuard:
    def __init__(self, result: GuardResult) -> None:
        self._result = result

    def check(self, sql: str, guard_ctx: GuardContext) -> GuardResult:
        return self._result


class FakeExec:
    async def execute(self, ctx: QueryContext, sql: str) -> ExecResult:
        return ExecResult(
            columns=["gmv"], rows=[[100]], row_count=1, truncated=False, duration_ms=5
        )


class FakeInsight:
    def summarize(self, columns: list[str], rows: list[list[object]]) -> list[str]:
        return ["返回 1 行"]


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
