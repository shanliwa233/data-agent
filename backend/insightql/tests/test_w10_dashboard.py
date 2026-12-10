"""W10 单元测试：cron 解析、通道签名、日志脱敏、对账窗口。"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.core.logging import scrub
from app.services import channels
from app.services.cron import describe, next_run, parse, validate
from app.services.reconcile import day_window


def test_parse_five_fields_and_ranges() -> None:
    minute, hour, dom, month, dow = parse("*/15 9-18 * * 1-5")
    assert minute == {0, 15, 30, 45}
    assert hour == set(range(9, 19))
    assert dom == set(range(1, 32))
    assert month == set(range(1, 13))
    assert dow == {1, 2, 3, 4, 5}


def test_parse_sunday_normalised() -> None:
    _, _, _, _, dow_sun = parse("0 9 * * 7")
    _, _, _, _, dow_zero = parse("0 9 * * 0")
    assert dow_sun == dow_zero == {0}


def test_parse_rejects_bad_expressions() -> None:
    assert validate("0 9 * *") is not None
    assert validate("60 9 * * *") is not None
    assert validate("0 9 * * 8") is not None
    assert validate("*/0 9 * * *") is not None
    assert validate("0 9 * * *") is None


def test_next_run_daily_in_shanghai() -> None:
    # 2026-12-10 08:00 UTC = 16:00 北京时间；下一个「每天 09:00」应为次日 01:00 UTC。
    after = datetime(2026, 12, 10, 8, 0, tzinfo=UTC)
    assert next_run("0 9 * * *", after) == datetime(2026, 12, 11, 1, 0, tzinfo=UTC)


def test_next_run_is_strictly_after() -> None:
    after = datetime(2026, 12, 11, 1, 0, tzinfo=UTC)  # 恰好是 09:00 北京时间
    assert next_run("0 9 * * *", after) == datetime(2026, 12, 12, 1, 0, tzinfo=UTC)


def test_next_run_weekly() -> None:
    # 2026-12-10 是周四；下一个周一 09:00 北京时间 = 2026-12-14 01:00 UTC。
    after = datetime(2026, 12, 10, 3, 0, tzinfo=UTC)
    assert next_run("0 9 * * 1", after) == datetime(2026, 12, 14, 1, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("0 9 * * *", "每天 09:00"),
        ("30 18 * * 5", "每周五 18:30"),
        ("0 9 * * 0", "每周日 09:00"),
        ("*/5 * * * *", "*/5 * * * *"),
    ],
)
def test_describe(expr: str, expected: str) -> None:
    assert describe(expr) == expected


def test_feishu_sign_is_stable() -> None:
    # 固定输入必须得到固定签名，换实现就会破坏已配置的机器人。
    assert channels.feishu_sign("1700000000", "secret") == channels.feishu_sign(
        "1700000000", "secret"
    )
    assert len(channels.feishu_sign("1700000000", "secret")) == 44


def test_limiter_blocks_sixth_message() -> None:
    limiter = channels._Limiter()
    now = 1000.0
    for _ in range(5):
        assert limiter.allow("feishu", "https://example/hook", now)
    assert not limiter.allow("feishu", "https://example/hook", now)
    # 一分钟之后重新放行
    assert limiter.allow("feishu", "https://example/hook", now + 61)


def test_render_text_truncates_rows() -> None:
    rows = [[i, f"v{i}"] for i in range(8)]
    text = channels.render_text("标题", ["id", "val"], rows, "说明")
    assert "标题" in text and "说明" in text
    assert "共 8 行" in text
    assert text.count("\n") <= 8


def test_scrub_masks_sensitive_values() -> None:
    cleaned = scrub("Authorization: Bearer abc.def-123 phone=13812345678 id=110101199001011234")
    assert "abc.def-123" not in cleaned
    assert "13812345678" not in cleaned
    assert "110101199001011234" not in cleaned


def test_day_window_is_shanghai_day() -> None:
    start, end = day_window(date(2026, 12, 10))
    assert start == datetime(2026, 12, 9, 16, 0, tzinfo=UTC)
    assert (end - start).days == 1
