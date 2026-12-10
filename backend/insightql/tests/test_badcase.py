"""Badcase 状态机与超期判定（P2-11）单元测试。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.core.errors import ApiError
from app.services.badcase import is_overdue, next_status, validate_transition

CREATED = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)


def test_next_status_is_single_step_chain() -> None:
    assert next_status("d0") == "d1"
    assert next_status("d1") == "d2"
    assert next_status("d2") == "d3"
    assert next_status("d3") == "closed"
    assert next_status("closed") is None


def test_forward_one_step_is_allowed() -> None:
    validate_transition("d0", "d1")
    validate_transition("d3", "closed")


@pytest.mark.parametrize(
    ("current", "target", "allowed"),
    [
        ("d0", "d2", "d1"),  # 跳过修复直接回归
        ("d0", "closed", "d1"),  # 未复盘就关单
        ("d2", "d1", "d3"),  # 回退
        ("closed", "d0", None),  # 关单后重开
        ("d0", "d0", "d1"),  # 原地不动
    ],
)
def test_skip_and_rollback_are_rejected(
    current: str, target: str, allowed: str | None
) -> None:
    with pytest.raises(ApiError) as excinfo:
        validate_transition(current, target)
    assert excinfo.value.status_code == 422
    assert excinfo.value.code == "INVALID_ARGUMENT"
    assert excinfo.value.details["allowed"] == allowed


def test_not_overdue_within_three_days() -> None:
    due = CREATED + timedelta(days=3)
    assert not is_overdue("d1", due, now=CREATED + timedelta(days=2, hours=23))
    assert is_overdue("d1", due, now=CREATED + timedelta(days=3, seconds=1))


def test_closed_is_never_overdue() -> None:
    due = CREATED + timedelta(days=3)
    assert not is_overdue("closed", due, now=CREATED + timedelta(days=30))
