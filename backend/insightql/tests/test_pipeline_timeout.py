"""W12 挂起问数收口单测：整链路硬超时 + 外围僵尸巡检 + 并发槽不重复扣减。"""

from __future__ import annotations

import asyncio
import time

from app.pipeline.context import QueryContext
from app.pipeline.orchestrator import ASK_TIMEOUT_CODE, Orchestrator
from app.pipeline.states import State
from app.services.ask_service import ActiveQuery, AskService
from tests.test_orchestrator import FakeAudit, _ctx, _ports


class SlowGenerator:
    """一直不返回的生成端口：模拟「模型侧无响应且没抛错」。"""

    async def generate(self, ctx: QueryContext) -> object:  # pragma: no cover - 不会走完
        await asyncio.sleep(3600)
        raise AssertionError("不应到这里")

    async def repair(self, ctx: QueryContext, request: object) -> object:  # pragma: no cover
        await asyncio.sleep(3600)
        raise AssertionError("不应到这里")


def test_pipeline_times_out_with_terminal_state() -> None:
    """整链路超时：状态落 failed、错误码 ASK_TIMEOUT、审计写 timeout、补一帧 error。"""
    audit = FakeAudit()
    ports = _ports(audit, generator=SlowGenerator())
    ctx = asyncio.run(Orchestrator(_ctx(), ports, timeout_s=0.05).run())

    assert ctx.state is State.FAILED
    assert ctx.error_code == ASK_TIMEOUT_CODE
    assert audit.events == [("terminal", "timeout", ASK_TIMEOUT_CODE)]
    assert ctx.audit_recorded is True
    last = ctx.events.replay_after(0)[-1]
    assert last.event == "error"
    assert last.payload["code"] == ASK_TIMEOUT_CODE
    assert last.payload["details"]["timeout_s"] == 0.05
    # 超时也必须留下耗时数据，否则 P95 只统计「成功的慢」
    assert ctx.elapsed_ms() >= 0


def _fake_service(audit: FakeAudit) -> AskService:
    """只装巡检需要的三个字段：活跃表、审计端口、并发计数。"""
    service = object.__new__(AskService)
    service._active = {}
    service._finished = {}
    service._active_by_sub = {}
    service._ports = _ports(audit)
    return service


def _entry(state: State, age_seconds: float) -> ActiveQuery:
    ctx = _ctx()
    ctx.state = state
    ctx._started = time.perf_counter() - age_seconds
    return ActiveQuery(ctx=ctx, orchestrator=Orchestrator(ctx, _ports(FakeAudit())))


def test_reap_stale_closes_orphan_query() -> None:
    """僵尸问数（非终态、超龄）被收成 timeout 终态，并释放并发槽。"""
    audit = FakeAudit()
    service = _fake_service(audit)
    entry = _entry(State.GENERATING, age_seconds=600)
    service._active["q-1"] = entry
    service._active_by_sub["sub_10231"] = 1

    reaped = asyncio.run(service.reap_stale())

    assert reaped == ["q-1"]
    assert entry.ctx.state is State.FAILED
    assert entry.ctx.error_code == ASK_TIMEOUT_CODE
    assert audit.events == [("terminal", "timeout", ASK_TIMEOUT_CODE)]
    assert "q-1" not in service._active
    assert "q-1" in service._finished
    assert service._active_by_sub.get("sub_10231", 0) == 0
    assert entry.ctx.events.replay_after(0)[-1].event == "error"


def test_reap_stale_skips_clarify_and_fresh_queries() -> None:
    """澄清挂起是合法等待用户，新鲜的问数也不该被动；只有超龄非终态才收。"""
    audit = FakeAudit()
    service = _fake_service(audit)
    waiting = _entry(State.CLARIFY, age_seconds=600)
    fresh = _entry(State.GENERATING, age_seconds=5)
    done = _entry(State.DONE, age_seconds=600)
    service._active.update({"q-clarify": waiting, "q-fresh": fresh, "q-done": done})

    assert asyncio.run(service.reap_stale()) == []
    assert waiting.ctx.state is State.CLARIFY
    assert fresh.ctx.state is State.GENERATING
    assert audit.events == []


def test_release_is_idempotent() -> None:
    """巡检先收、任务回调后到：重复 release 不能把并发计数扣穿。"""
    service = _fake_service(FakeAudit())
    entry = _entry(State.DONE, age_seconds=1)
    service._active["q-1"] = entry
    service._active_by_sub["sub_10231"] = 2

    service._release("sub_10231", "q-1")
    service._release("sub_10231", "q-1")

    assert service._active_by_sub["sub_10231"] == 1
