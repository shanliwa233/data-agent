"""状态机迁移单测：主链路、三个异常分支与非法跳转。"""

from __future__ import annotations

from itertools import pairwise

import pytest

from app.pipeline.states import MAIN_FLOW, State, allowed_targets, can_transition


def test_main_flow_is_sequential() -> None:
    for source, target in pairwise(MAIN_FLOW):
        assert can_transition(source, target), f"{source.value} → {target.value}"


def test_terminal_states_have_no_outgoing() -> None:
    for terminal in (State.DONE, State.FAILED, State.DENIED):
        assert allowed_targets(terminal) == frozenset()


def test_authz_can_deny() -> None:
    assert can_transition(State.AUTHZ, State.DENIED)


def test_linking_can_clarify_and_resume() -> None:
    assert can_transition(State.LINKING, State.CLARIFY)
    assert can_transition(State.CLARIFY, State.LINKING)


def test_invalid_transition_rejected() -> None:
    assert not can_transition(State.RECEIVED, State.EXECUTING)
    assert not can_transition(State.DONE, State.GENERATING)
    assert not can_transition(State.DENIED, State.DONE)


@pytest.mark.parametrize(
    "source,target",
    [
        (State.GENERATING, State.DENIED),
        (State.EXECUTING, State.CLARIFY),
        (State.ANSWERING, State.LINKING),
    ],
)
def test_unsupported_branches(source: State, target: State) -> None:
    assert not can_transition(source, target)
