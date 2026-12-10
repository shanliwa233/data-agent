"""从查询固化看板：`query_id` 必须同时吃数字主键与 SSE 下发的 uuid。

前端问数页手里只有 `uuid.hex`，历史列表给的是数字主键。
只收 int 时前端只能 `Number(uuid)` → NaN → JSON null → 422（转存看板失败的真实原因）。
"""

from __future__ import annotations

import re

import pytest
from pydantic import ValidationError

from app.schemas.dashboard import DashboardCreateFromQuery
from app.services.dashboard import _query_sql

HEX = "32d56d1687574d2c8687cc00a534bc13"
DASHED = "1939d0b1-0872-4350-ae95-e804adea5e30"


@pytest.mark.parametrize("value", [552, "552", HEX, DASHED])
def test_schema_accepts_both_id_forms(value: int | str) -> None:
    payload = DashboardCreateFromQuery(query_id=value, name="转存验收")
    assert str(payload.query_id) == str(value)


def test_schema_rejects_missing_query_id() -> None:
    with pytest.raises(ValidationError):
        DashboardCreateFromQuery(query_id=None, name="转存验收")  # type: ignore[arg-type]


def test_schema_leaves_shape_check_to_service() -> None:
    """形态校验交给 `resolve_query_ref`：非法串应得到 404，而不是被 422 拦在门口。"""
    payload = DashboardCreateFromQuery(query_id="not-an-id", name="转存验收")
    assert payload.query_id == "not-an-id"


def test_where_clause_matches_ref_kind() -> None:
    by_id = re.sub(r"\s+", " ", str(_query_sql("id"))).lower()
    by_public = re.sub(r"\s+", " ", str(_query_sql("public_id"))).lower()

    assert "q.id = :query_id" in by_id
    assert "public_id" not in by_id

    assert "q.public_id = cast(:query_id as uuid)" in by_public
    # 仍按主体隔离，跨人固化别人的查询由服务层判 403
    assert "q.subject_id" in by_public