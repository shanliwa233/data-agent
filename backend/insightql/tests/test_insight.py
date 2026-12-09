"""洞察与图表选型（P1-22）：结论只讲事实，图表选型失败一律回落表格。"""

from __future__ import annotations

from decimal import Decimal

from app.services.insight import choose_chart, summarize


def test_empty_result_has_single_fact() -> None:
    assert summarize(["dt", "gmv"], []) == ["结果集为空，可放宽时间范围或调整口径后重试。"]
    assert choose_chart(["dt", "gmv"], []).type == "table"


def test_kpi_for_single_value() -> None:
    chart = choose_chart(["gmv"], [[1234]])
    assert chart.type == "kpi"
    assert chart.y == "gmv"


def test_decimal_measure_is_charted_not_fallen_back_to_table() -> None:
    """MySQL DECIMAL 经驱动返回 Decimal，不能被当成非数值而退化成表格。"""
    chart = choose_chart(
        ["anchor_name", "gmv"], [["主播A", Decimal("75095.37")], ["主播B", Decimal("1.00")]]
    )
    assert chart.type in {"bar", "pie"}
    assert chart.y == "gmv"


def test_id_column_is_not_used_as_measure() -> None:
    """结果里同时有 anchor_id 和 gmv 时，度量应选 gmv，不能把 ID 画成数值轴。"""
    chart = choose_chart(
        ["anchor_id", "anchor_name", "gmv_paid"],
        [[1, "小鹿", Decimal("97565.49")], [2, "阿哲", Decimal("75095.37")]],
    )
    assert chart.type in {"bar", "pie"}
    assert chart.y == "gmv_paid"
    assert chart.x == "anchor_name"


def test_line_for_time_series() -> None:
    chart = choose_chart(
        ["dt", "gmv"], [["2026-12-01", 100], ["2026-12-02", 120], ["2026-12-03", 90]]
    )
    assert chart.type == "line"
    assert chart.x == "dt"
    assert chart.y == "gmv"


def test_pie_for_few_non_negative_categories() -> None:
    chart = choose_chart(
        ["category", "gmv"], [["美妆", 10], ["服饰", 20], ["食品", 30]]
    )
    assert chart.type == "pie"


def test_bar_when_too_many_categories() -> None:
    rows = [[f"类目{index}", index + 1] for index in range(8)]
    chart = choose_chart(["category", "gmv"], rows)
    assert chart.type == "bar"


def test_bar_when_measure_has_negative_values() -> None:
    rows = [["美妆", -10], ["服饰", 20], ["食品", 30]]
    assert choose_chart(["category", "gmv"], rows).type == "bar"


def test_table_when_no_numeric_measure() -> None:
    chart = choose_chart(["anchor_name", "city"], [["主播A", "华东"]])
    assert chart.type == "table"


def test_bullets_report_max_min_and_mom() -> None:
    bullets = summarize(
        ["dt", "gmv"],
        [["2026-12-01", 100], ["2026-12-02", 120], ["2026-12-03", 90]],
    )
    assert len(bullets) == 3
    assert bullets[0].startswith("最低：2026-12-03")
    assert bullets[1].startswith("最高：2026-12-02")
    assert "环比" in bullets[2]
    assert "下降" in bullets[2]


def test_no_mom_without_time_column() -> None:
    """没有时间对比列时只给最高/最低，不硬造「上升下降」。"""
    bullets = summarize(["anchor", "gmv"], [["主播A", 100], ["主播B", 120]])
    assert len(bullets) == 2
    assert all("环比" not in bullet for bullet in bullets)


def test_no_mom_when_previous_period_is_zero() -> None:
    bullets = summarize(["dt", "gmv"], [["2026-12-01", 0], ["2026-12-02", 50]])
    assert all("环比" not in bullet for bullet in bullets)


def test_single_row_is_not_compared() -> None:
    bullets = summarize(["gmv"], [[100]])
    assert bullets == ["当前值 的 gmv 为 100（仅 1 行，无对比）"]