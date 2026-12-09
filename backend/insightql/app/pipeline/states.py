"""编排状态机：状态、合法迁移、SSE 阶段与 step_ms 键（docs/02 §1.4、AGENTS §5）。

状态机主链路：
``received → authz → linking → generating → guarding → executing → answering → done``
异常分支：``clarify``（待澄清）、``failed``（失败终态）、``denied``（权限拒绝终态）。

观测口径四套说法的映射见 `docs/04-开发计划/00-总览与口径裁定.md` §3.2，
本模块只持有状态、迁移与阶段常量，不写节点业务逻辑。
"""

from __future__ import annotations

from enum import Enum


class State(str, Enum):
    """流水线状态；对外枚举值与 OpenAPI `QueryResult.status` 一致。"""

    RECEIVED = "received"
    AUTHZ = "authz"
    LINKING = "linking"
    GENERATING = "generating"
    GUARDING = "guarding"
    EXECUTING = "executing"
    ANSWERING = "answering"
    DONE = "done"
    CLARIFY = "clarify"
    FAILED = "failed"
    DENIED = "denied"


#: 主链路顺序，用于编排器按节点推进与测试断言。
MAIN_FLOW: tuple[State, ...] = (
    State.RECEIVED,
    State.AUTHZ,
    State.LINKING,
    State.GENERATING,
    State.GUARDING,
    State.EXECUTING,
    State.ANSWERING,
    State.DONE,
)

#: 终态：进入后流水线不再推进。
TERMINAL_STATES: frozenset[State] = frozenset(
    {State.DONE, State.FAILED, State.DENIED}
)

#: 合法迁移表。`clarify` 是可恢复分支：澄清答案提交后回到 `linking` 继续同一轮。
_TRANSITIONS: dict[State, frozenset[State]] = {
    State.RECEIVED: frozenset({State.AUTHZ, State.DENIED, State.FAILED}),
    State.AUTHZ: frozenset({State.LINKING, State.DENIED, State.FAILED}),
    State.LINKING: frozenset(
        {State.GENERATING, State.CLARIFY, State.DENIED, State.FAILED}
    ),
    State.GENERATING: frozenset({State.GUARDING, State.FAILED}),
    State.GUARDING: frozenset({State.EXECUTING, State.GENERATING, State.FAILED}),
    State.EXECUTING: frozenset({State.ANSWERING, State.GUARDING, State.FAILED}),
    State.ANSWERING: frozenset({State.DONE, State.FAILED}),
    State.CLARIFY: frozenset({State.LINKING, State.FAILED, State.DENIED}),
    State.DONE: frozenset(),
    State.FAILED: frozenset(),
    State.DENIED: frozenset(),
}


def can_transition(source: State, target: State) -> bool:
    """判定迁移是否合法；非法跳转属于编排缺陷，不是可预期的业务分支。"""
    return target in _TRANSITIONS.get(source, frozenset())


def allowed_targets(source: State) -> frozenset[State]:
    """返回源状态允许迁移到的状态集（测试与调试用）。"""
    return _TRANSITIONS.get(source, frozenset())


class Stage(str, Enum):
    """SSE 事件阶段（C-07）：6 个正序事件 + `error`。"""

    RECALL = "recall"
    GENERATE = "generate"
    GUARD = "guard"
    EXECUTE = "execute"
    INSIGHT = "insight"
    DONE = "done"
    ERROR = "error"


#: `query_log.step_ms` 固定 5 个键（DDL 注释口径，不新增自造键）。
STEP_MS_KEYS: frozenset[str] = frozenset(
    {"decode", "recall", "generate", "guard", "execute"}
)

#: 7 个固定 span 名（docs/03 §8.3），状态节点失败时必须落到对应 span 与 error_code。
SPAN_AUTHZ = "t2sql.authz"
SPAN_SCHEMA_LINK = "t2sql.schema_link"
SPAN_PROMPT_RENDER = "t2sql.prompt_render"
SPAN_GENERATE = "t2sql.generate"
SPAN_GUARD = "t2sql.guard"
SPAN_EXEC = "t2sql.exec"
SPAN_INSIGHT = "t2sql.insight"
