"""小程序登录与结果卡的单元测试：不碰网络，只验分支与裁剪规则。"""

from __future__ import annotations

import pytest

from app.core.config import Settings
from app.core.errors import ApiError
from app.core.kms import LocalKms
from app.repositories.mini import normalize_query_id
from app.services import mp_login
from app.services.mp_card import MAX_CARD_ROWS, MAX_CELL_CHARS, MAX_HEADLINE, build_card


def test_query_id_normalized_between_sse_and_uuid_column() -> None:
    """SSE 发 32 位 hex，`public_id` 是带连字符的 uuid——两种写法必须收敛成同一个键。"""
    expected = "67c6f35525cc42b2baaee09d5d197de9"
    assert normalize_query_id("67C6F355-25CC-42B2-BAAE-E09D5D197DE9") == expected
    assert normalize_query_id(expected) == expected


def test_wechat_not_configured_returns_503() -> None:
    """appid 空就是「没接入」，不能返回一个像成功的登录结果。"""
    settings = Settings(mp_appid="", mp_secret_ref="kms://mp/wechat")
    with pytest.raises(ApiError) as exc:
        mp_login.wechat_secret(settings, LocalKms({"KMS_MP_WECHAT": "secret"}))
    assert exc.value.status_code == 503
    assert "appid" in exc.value.message


def test_wechat_secret_missing_returns_503() -> None:
    """appid 填了但 KMS 里没 secret，同样是 503，不回退空串。"""
    settings = Settings(mp_appid="wx123", mp_secret_ref="kms://mp/wechat")
    with pytest.raises(ApiError) as exc:
        mp_login.wechat_secret(settings, LocalKms({}))
    assert exc.value.status_code == 503


def test_wechat_secret_resolves_from_env() -> None:
    settings = Settings(mp_appid="wx123", mp_secret_ref="kms://mp/wechat")
    appid, secret = mp_login.wechat_secret(settings, LocalKms({"KMS_MP_WECHAT": "shh"}))
    assert (appid, secret) == ("wx123", "shh")


def test_card_clips_rows_cells_and_headline() -> None:
    rows = [[f"商品{i}", "x" * (MAX_CELL_CHARS + 10)] for i in range(MAX_CARD_ROWS + 5)]
    card = build_card(
        columns=["anchor_name", "note"],
        rows=rows,
        chart={"type": "bar", "x": "anchor_name", "y": "gmv"},
        bullets=[f"结论{i}" for i in range(MAX_HEADLINE + 2)],
        total_rows=len(rows),
    )
    assert len(card.rows) == MAX_CARD_ROWS
    assert len(card.headline) == MAX_HEADLINE
    assert card.rows[0][1].endswith("…")
    assert len(card.rows[0][1]) == MAX_CELL_CHARS
    assert card.truncated is True
    assert card.total_rows == len(rows)


def test_card_drops_table_chart_and_null_cells() -> None:
    """table 类型不画图；NULL 用「—」占位，避免前端出现空白格。"""
    card = build_card(
        columns=["a", "b"],
        rows=[[1, None]],
        chart={"type": "table"},
        bullets=[],
        total_rows=1,
    )
    assert card.chart is None
    assert card.rows[0][1] == "—"
    assert card.headline == ["共 1 行结果"]


def test_card_empty_result_has_readable_headline() -> None:
    card = build_card(columns=["a"], rows=[], chart={"type": "bar"}, bullets=[], total_rows=0)
    assert card.headline == ["没有查到符合条件的记录"]
    assert card.chart is None
    assert card.rows == []