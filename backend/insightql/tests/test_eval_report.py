"""评测报告投影契约：失败明细与全量明细的字段必须覆盖响应模型。

W9 冒烟跑批暴露过一次真实故障：`/runs/{id}/report` 的 failures 缺 `passed`，
FastAPI 序列化时抛 `ResponseValidationError` 并返回 503。这里锁住字段集合，
避免再靠跑一次 30 题才发现。
"""

from __future__ import annotations

from app.api.v1.eval import CaseDetailOut
from app.core.ids import EVENT_ID_MAX, prefixed_event_id
from app.repositories.eval import detail_row, failure_row

SAMPLE = {
    "case_no": "Q002",
    "question": "昨天全站客单价是多少？",
    "metric": "客单价",
    "difficulty": 1,
    "passed": False,
    "error_type": "column_miss",
    "error_message": "列不匹配",
    "pred_sql": "SELECT 1",
    "column_mismatch": True,
    "expected_rows": 1,
    "actual_rows": 1,
    "duration_ms": 2418,
}


def test_failure_row_covers_response_model() -> None:
    row = failure_row(SAMPLE)
    required = set(CaseDetailOut.model_fields)
    assert required <= set(row), f"失败明细缺字段：{sorted(required - set(row))}"
    assert row["passed"] is False


def test_detail_row_covers_response_model() -> None:
    row = detail_row({**SAMPLE, "passed": True})
    required = set(CaseDetailOut.model_fields)
    assert required <= set(row), f"明细缺字段：{sorted(required - set(row))}"
    assert row["passed"] is True
    assert row["column_mismatch"] is True


def test_prefixed_event_id_fits_column() -> None:
    """`audit_outbox.event_id` 是 varchar(40)；超长会在插入时 DataError，连带业务回滚。"""
    for prefix in ("eval-gate", "canary", "rollback", "model", "eval-run-12"):
        value = prefixed_event_id(prefix)
        assert value.startswith(f"{prefix}-")
        assert len(value) <= EVENT_ID_MAX, f"{prefix} 生成 {len(value)} 字符"
    assert len({prefixed_event_id("eval-gate") for _ in range(50)}) == 50
