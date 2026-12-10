"""评测比对与固定样本（P2-02 / P2-03）单元测试。"""

from __future__ import annotations

from decimal import Decimal

from app.services.eval_compare import (
    CaseMeta,
    compare_result,
    coverage,
    sample_fingerprint,
    select_smoke_cases,
    sql_tables,
)


def run_compare(**overrides):
    payload = {
        "question": "昨天支付 GMV",
        "gold_sql": "SELECT sum(gmv) AS gmv FROM ads_gmv_overview_day",
        "expected_columns": ["gmv"],
        "expected_tables": ["ads_gmv_overview_day"],
        "gold_rows": [[100.0]],
        "gold_columns": ["gmv"],
        "actual_rows": [[100.0]],
        "actual_columns": ["gmv"],
        "pred_sql": "SELECT sum(gmv) AS gmv FROM ads_gmv_overview_day",
    }
    payload.update(overrides)
    return compare_result(**payload)


def test_identical_result_passes() -> None:
    outcome = run_compare()
    assert outcome.passed and outcome.error_type == "none"
    assert outcome.column_mismatch is False


def test_numeric_tolerance_and_decimal_normalization() -> None:
    outcome = run_compare(actual_rows=[[Decimal("99.996")]])
    assert outcome.passed


def test_alias_difference_is_not_an_error() -> None:
    outcome = run_compare(actual_columns=["total_gmv"])
    assert outcome.passed
    assert outcome.column_mismatch is True


def test_extra_helper_column_can_still_pass() -> None:
    outcome = run_compare(
        actual_columns=["anchor_id", "gmv"], actual_rows=[[7, 100.0]]
    )
    assert outcome.passed


def test_row_count_mismatch_is_wrong_filter() -> None:
    outcome = run_compare(actual_rows=[[100.0], [200.0]])
    assert not outcome.passed
    assert outcome.error_type == "wrong_filter"


def test_value_mismatch_with_aggregate_is_wrong_agg() -> None:
    outcome = run_compare(actual_rows=[[88.0]], actual_columns=["gmv"])
    assert not outcome.passed
    assert outcome.error_type == "wrong_agg"


def test_empty_result_is_empty() -> None:
    outcome = run_compare(actual_rows=[], actual_columns=[])
    assert not outcome.passed
    assert outcome.error_type == "empty"


def test_alternative_table_with_same_rows_passes_and_is_flagged() -> None:
    """值对得上就不算错：换更优的表只是标记，不判 table_miss（P2-28）。"""
    outcome = run_compare(pred_sql="SELECT sum(gmv) FROM dws_anchor_day")
    assert outcome.passed
    assert outcome.error_type == "none"
    assert outcome.table_alt is True
    assert "替代表" in outcome.detail


def test_wrong_table_with_wrong_value_is_table_miss() -> None:
    outcome = run_compare(
        pred_sql="SELECT sum(gmv) FROM dws_anchor_day", actual_rows=[[88.0]]
    )
    assert not outcome.passed
    assert outcome.error_type == "table_miss"
    assert outcome.table_alt is True


def test_missing_column_is_column_miss_and_not_covered() -> None:
    """期望两列只给一列：单列能靠位置对齐蒙过，两列就不行了。"""
    outcome = run_compare(
        expected_columns=["gmv", "pay_order_cnt"],
        gold_columns=["gmv", "pay_order_cnt"],
        gold_rows=[[100.0, 3]],
        actual_columns=["gmv"],
        actual_rows=[[100.0]],
    )
    assert not outcome.passed
    assert outcome.error_type == "column_miss"
    assert outcome.column_covered is False
    assert outcome.shape_ok is False


def test_extra_helper_column_is_covered_but_shape_differs() -> None:
    outcome = run_compare(actual_columns=["anchor_id", "gmv"], actual_rows=[[7, 100.0]])
    assert outcome.passed
    assert outcome.column_covered is True
    assert outcome.shape_ok is False


def test_shape_ok_when_columns_are_identical() -> None:
    outcome = run_compare()
    assert outcome.column_covered is True
    assert outcome.shape_ok is True


def test_pipeline_failure_leaves_shape_metrics_uncollected() -> None:
    outcome = run_compare(pipeline_status="failed", pipeline_error="DB_TIMEOUT")
    assert outcome.column_covered is None
    assert outcome.shape_ok is None


def test_pipeline_failure_is_pipeline() -> None:
    outcome = run_compare(pipeline_status="failed", pipeline_error="DB_TIMEOUT")
    assert not outcome.passed
    assert outcome.error_type == "pipeline"
    assert "DB_TIMEOUT" in outcome.detail


def test_sql_tables_normalizes_schema_prefix_and_backticks() -> None:
    assert sql_tables("select * from `live_dw`.`ads_gmv_overview_day`") == {
        "ads_gmv_overview_day"
    }


def test_sample_fingerprint_is_order_independent() -> None:
    assert sample_fingerprint(["Q002", "Q001"]) == sample_fingerprint(["Q001", "Q002"])
    assert sample_fingerprint(["Q001"]) != sample_fingerprint(["Q001", "Q002"])


def make_cases(count: int = 60) -> list[CaseMeta]:
    tables = ("ads_gmv_overview_day", "dws_anchor_day", "dws_live_session_stat")
    metrics = ("支付 GMV", "客单价", "退款率", "GPM", "开播场次")
    return [
        CaseMeta(
            case_no=f"Q{i:03d}",
            difficulty=(i % 3) + 1,
            metric=metrics[i % len(metrics)],
            tables=(tables[i % len(tables)],),
        )
        for i in range(1, count + 1)
    ]


def test_smoke_selection_is_deterministic_and_stratified() -> None:
    cases = make_cases()
    first = select_smoke_cases(cases, 30)
    second = select_smoke_cases(list(reversed(cases)), 30)
    assert first == second
    assert len(first) == 30
    picked = [c for c in cases if c.case_no in set(first)]
    stats = coverage(picked)
    assert stats["difficulties"] == [1, 2, 3]
    assert len(stats["metrics"]) == 5
    assert len(stats["tables"]) == 3


def test_smoke_selection_returns_all_when_set_is_small() -> None:
    cases = make_cases(12)
    assert len(select_smoke_cases(cases, 30)) == 12
