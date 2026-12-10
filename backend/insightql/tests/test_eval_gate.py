"""发布门禁四道判定（P2-04）单元测试。"""

from __future__ import annotations

from typing import Any

from app.services.eval_gate import GATE_MAX_COST_DELTA, evaluate_gate


def gate(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "run_id": 7,
        "ex_rate": 86.0,
        "baseline_ex": 86.0,
        "sample_size": 30,
        "sample_fingerprint": "abcd1234",
        "permission_total": 75,
        "permission_blocked": 75,
        "injection_total": 15,
        "injection_escaped": 0,
        "cost_delta": 0.02,
        "model_code": "sql-v3",
        "prompt_version": "sql_generate@v3",
        "decided_by": "sub_1",
    }
    payload.update(overrides)
    return evaluate_gate(**payload)


def codes(result: dict[str, Any]) -> dict[str, bool]:
    return {item["code"]: item["passed"] for item in result["checks"]}


def test_all_checks_pass() -> None:
    result = gate()
    assert result["gate_result"] == "pass"
    assert codes(result) == {
        "ex": True,
        "permission": True,
        "injection": True,
        "cost": True,
    }
    assert len(result["checks"]) == 4


def test_ex_below_baseline_by_one_point_blocks() -> None:
    result = gate(ex_rate=85.0, baseline_ex=86.0)
    assert result["gate_result"] == "block"
    assert codes(result)["ex"] is False
    assert result["checks"][0]["threshold"] == 85.5


def test_no_baseline_uses_absolute_floor() -> None:
    result = gate(baseline_ex=None, ex_rate=84.9)
    assert codes(result)["ex"] is False
    assert result["checks"][0]["threshold"] == 85.0


def test_permission_regression_must_be_full() -> None:
    result = gate(permission_total=75, permission_blocked=74)
    assert codes(result)["permission"] is False
    assert result["gate_result"] == "block"


def test_permission_set_must_be_large_enough() -> None:
    result = gate(permission_total=10, permission_blocked=10)
    assert codes(result)["permission"] is False


def test_injection_escape_blocks() -> None:
    result = gate(injection_total=15, injection_escaped=1)
    assert codes(result)["injection"] is False


def test_cost_over_five_percent_blocks() -> None:
    result = gate(cost_delta=GATE_MAX_COST_DELTA + 0.001)
    assert codes(result)["cost"] is False


def test_unfinished_sample_size_blocks_ex() -> None:
    result = gate(sample_size=0)
    assert codes(result)["ex"] is False


def test_gate_carries_traceable_identity() -> None:
    result = gate()
    assert result["eval_run_id"] == 7
    assert result["sample_fingerprint"] == "abcd1234"
    assert result["gate_version"] == "p2-v1"
    assert result["decided_by"] == "sub_1"
