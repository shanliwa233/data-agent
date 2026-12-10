"""覆盖区间前置校验：问句时间窗解析、区间不相交、同比无基数、探针故障放行。"""

from __future__ import annotations

from datetime import date

import pytest

from app.core.errors import ApiError
from app.services.data_window import (
    DateWindow,
    DataWindowService,
    question_window,
    window_verdict,
)

TODAY = date(2026, 12, 10)
COVERED = DateWindow(date(2026, 11, 10), date(2026, 12, 9))


def test_month_phrase_resolves_to_that_month() -> None:
    window = question_window("10 月华东区各品类销售额同比", TODAY)
    assert window == DateWindow(date(2026, 10, 1), date(2026, 10, 31))


def test_relative_phrases_resolve_against_today() -> None:
    assert question_window("昨天全站 GMV", TODAY) == DateWindow(date(2026, 12, 9), date(2026, 12, 9))
    assert question_window("近 7 天 GMV", TODAY) == DateWindow(date(2026, 12, 4), TODAY)
    assert question_window("本月销售额", TODAY) == DateWindow(date(2026, 12, 1), TODAY)
    assert question_window("去年订单数", TODAY) == DateWindow(
        date(2025, 1, 1), date(2025, 12, 31)
    )


def test_no_time_phrase_means_no_window() -> None:
    assert question_window("最近表现怎么样", TODAY) is None


def test_window_outside_coverage_is_rejected_with_bounds() -> None:
    window = question_window("10 月华东区各品类销售额同比", TODAY)
    assert window is not None
    verdict = window_verdict("10 月华东区各品类销售额同比", window, COVERED)
    assert verdict is not None
    code, message, details = verdict
    assert code == "DATA_WINDOW_EMPTY"
    assert "2026-11-10 至 2026-12-09" in message
    assert details["asked_start"] == "2026-10-01"
    assert details["covered_end"] == "2026-12-09"


def test_missing_yoy_baseline_is_its_own_code() -> None:
    """当期有数据但上一年没有基数：必须和「完全没数据」区分，给的建议也不同。"""
    window = DateWindow(date(2026, 11, 15), date(2026, 11, 30))
    verdict = window_verdict("近半月销售额同比", window, DateWindow(date(2026, 1, 1), date(2026, 12, 9)))
    assert verdict is not None
    assert verdict[0] == "DATA_WINDOW_NO_BASELINE"
    assert "2025-11-15" in verdict[1]


def test_covered_window_passes() -> None:
    window = DateWindow(date(2026, 11, 20), date(2026, 11, 30))
    assert window_verdict("本月销售额", window, COVERED) is None


class _FakeExecutor:
    """只替掉探针本身：校验逻辑仍走真实实现。"""

    def __init__(self, row: list[object] | None) -> None:
        self.row = row
        self.calls = 0

    async def probe(self, _datasource, _sql: str) -> list[object] | None:
        self.calls += 1
        return self.row


class _FakeSession:
    async def __aenter__(self) -> "_FakeSession":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


def _service(monkeypatch: pytest.MonkeyPatch, executor: _FakeExecutor) -> DataWindowService:
    service = DataWindowService(lambda: _FakeSession(), executor)  # type: ignore[arg-type]
    monkeypatch.setattr(
        "app.services.data_window.ds_repo.get_by_code",
        _fake_get_by_code,
    )
    return service


async def _fake_get_by_code(_session: object, _code: str) -> object:
    return object()


@pytest.mark.asyncio
async def test_check_raises_422_when_question_month_has_no_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    executor = _FakeExecutor([date(2026, 11, 10), date(2026, 12, 9)])
    service = _service(monkeypatch, executor)

    with pytest.raises(ApiError) as excinfo:
        await service.check("10 月华东区各品类销售额同比", "live_dw")

    assert excinfo.value.status_code == 422
    assert excinfo.value.code == "DATA_WINDOW_EMPTY"
    assert excinfo.value.details["covered_start"] == "2026-11-10"


@pytest.mark.asyncio
async def test_bounds_are_cached_between_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    executor = _FakeExecutor([date(2026, 11, 10), date(2026, 12, 9)])
    service = _service(monkeypatch, executor)

    await service.check("昨天销售额", "live_dw")
    await service.check("本月销售额", "live_dw")

    assert executor.calls == 1


@pytest.mark.asyncio
async def test_probe_failure_does_not_block_ask(monkeypatch: pytest.MonkeyPatch) -> None:
    """探针挂了（表不存在/无权限）就放行：不能因为校验故障拦住正常问数。"""

    class _BrokenExecutor(_FakeExecutor):
        async def probe(self, _datasource, _sql: str) -> list[object] | None:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "数据源执行失败")

    service = _service(monkeypatch, _BrokenExecutor(None))
    await service.check("10 月华东区各品类销售额同比", "live_dw")