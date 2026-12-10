"""问数详情的主键识别：SSE 给 `uuid.hex`，历史列表给数字主键，两种都要能回查。

只认数字时，前端拿 SSE 的 query_id 调 `GET /queries/{id}` 会 404，
`sqlText` 静默为空 —— 表现就是「对话式问数看不到生成的 SQL」。
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from app.core.errors import ApiError
from app.repositories import queries as query_repo

HEX = "67c6f35525cc42b2baaee09d5d197de9"


def test_numeric_id_stays_primary_key() -> None:
    assert query_repo.resolve_query_ref("552") == ("id", "552")
    assert query_repo.resolve_query_ref(" 552 ") == ("id", "552")


def test_sse_hex_and_dashed_uuid_converge_to_same_public_id() -> None:
    assert query_repo.resolve_query_ref(HEX) == ("public_id", HEX)
    assert query_repo.resolve_query_ref("67C6F355-25CC-42B2-BAAE-E09D5D197DE9") == (
        "public_id",
        HEX,
    )


def test_garbage_is_404_not_500() -> None:
    """非法串必须在服务层就拦住，别让 CAST(:x AS uuid) 抛成 500/503。"""
    with pytest.raises(ApiError) as exc:
        query_repo.resolve_query_ref("not-an-id")
    assert exc.value.status_code == 404
    assert exc.value.code == "QUERY_NOT_FOUND"


class _NoneResult:
    def mappings(self) -> _NoneResult:
        return self

    def one_or_none(self) -> None:
        return None


class _RecordingSession:
    def __init__(self) -> None:
        self.sql = ""

    async def execute(self, statement: Any, params: Any = None) -> _NoneResult:
        self.sql = re.sub(r"\s+", " ", str(statement)).strip().lower()
        self.params = params
        return _NoneResult()


async def test_public_id_lookup_filters_by_subject_and_casts() -> None:
    session = _RecordingSession()
    row = await query_repo.get_query_log_by_public_id(
        session, public_id=HEX, subject_id="sub_10231"  # type: ignore[arg-type]
    )
    assert row is None
    assert "public_id = cast(:public_id as uuid)" in session.sql
    assert "subject_id = :subject_id" in session.sql
    assert session.params == {"public_id": HEX, "subject_id": "sub_10231"}