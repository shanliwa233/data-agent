"""意图槽位：时间/维度/口径识别，反问 2 轮后第 3 轮给候选。"""

from __future__ import annotations

from app.services.intent import MAX_CLARIFY_ROUNDS, analyze


def test_full_slots_no_clarify() -> None:
    result = analyze("近 7 天各主播的销售额", clarify_round=0)
    assert not result.needs_clarify
    assert result.slots["time_range"]
    assert result.slots["dimension"]
    assert result.slots["metric"]


def test_missing_slots_trigger_clarify_first_round() -> None:
    result = analyze("帮我看一下数据", clarify_round=0)
    assert result.needs_clarify
    assert result.missing
    assert result.clarify_question


def test_after_max_rounds_gives_candidates_without_blocking() -> None:
    result = analyze("帮我看一下数据", clarify_round=MAX_CLARIFY_ROUNDS)
    assert not result.needs_clarify
    assert result.candidates


def test_round_one_still_clarifies() -> None:
    result = analyze("看看销售额", clarify_round=1)
    assert result.needs_clarify


def test_candidates_cover_missing_slots() -> None:
    result = analyze("数据", clarify_round=MAX_CLARIFY_ROUNDS)
    assert len(result.candidates) == len(result.missing)
