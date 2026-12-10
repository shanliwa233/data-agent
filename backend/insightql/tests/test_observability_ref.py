"""链路页的 ref 解析：用户手里只有 query_id，也必须能点开一条链路。

背景：`/api/v1/observability/trace/{ref}` 原来只认 32 位 trace_id，而历史里给的
query_id 是 `uuid.hex` 或数字主键，直接黏进输入框必然 404 —— 用户以为自己查错了。
"""

from __future__ import annotations

import re
from typing import Any

from app.repositories import queries as query_repo

TRACE = "6053723c512bf1a9499679ea4aeb3c38"
QUERY_HEX = "0f270d034c2f4901999373f73969c88a"


def test_trace_like_covers_both_trace_id_and_uuid_hex() -> None:
    """32 位 hex 既可能是 trace_id 也可能是 query_id，接口要先都试一遍。"""
    assert query_repo.looks_like_trace_id(TRACE)
    assert query_repo.looks_like_trace_id(QUERY_HEX)
    assert query_repo.looks_like_trace_id("67C6F355-25CC-42B2-BAAE-E09D5D197DE9")


def test_trace_like_rejects_numeric_and_garbage() -> None:
    assert not query_repo.looks_like_trace_id("555")
    assert not query_repo.looks_like_trace_id("not-an-id")


class _Result:
    def __init__(self, row: dict[str, Any] | None) -> None:
        self._row = row

    def mappings(self) -> _Result:
        return self

    def one_or_none(self) -> dict[str, Any] | None:
        return self._row

    def all(self) -> list[dict[str, Any]]:
        return [self._row] if self._row else []


class _RecordingSession:
    def __init__(self, row: dict[str, Any] | None = None) -> None:
        self.row = row
        self.sql = ""
        self.params: Any = None

    async def execute(self, statement: Any, params: Any = None) -> _Result:
        self.sql = re.sub(r"\s+", " ", str(statement)).strip().lower()
        self.params = params
        return _Result(self.row)


async def test_numeric_query_id_maps_to_trace() -> None:
    session = _RecordingSession({"id": 555, "trace_id": TRACE})
    row = await query_repo.find_trace_by_query_ref(session, "555")  # type: ignore[arg-type]
    assert row == {"id": 555, "trace_id": TRACE}
    assert "id = cast(:value as bigint)" in session.sql
    # asyncpg 不接受把 str 绑到 bigint，必须是 int
    assert session.params == {"value": 555}


async def test_uuid_hex_query_id_maps_to_trace() -> None:
    session = _RecordingSession({"id": 555, "trace_id": TRACE})
    row = await query_repo.find_trace_by_query_ref(session, QUERY_HEX)  # type: ignore[arg-type]
    assert row == {"id": 555, "trace_id": TRACE}
    assert "public_id = cast(:value as uuid)" in session.sql


async def test_garbage_ref_returns_none_instead_of_raising() -> None:
    """非法串只让这条链路查不到，不能把整页打成 500。"""
    session = _RecordingSession(None)
    row = await query_repo.find_trace_by_query_ref(session, "not-an-id")  # type: ignore[arg-type]
    assert row is None
    assert session.sql == ""


async def test_recent_list_skips_rows_without_trace() -> None:
    """没有 trace_id 的历史行不能进下拉，否则点开就是空。"""
    session = _RecordingSession({"id": 1})
    rows = await query_repo.list_recent_traces(session, limit=5)  # type: ignore[arg-type]
    assert rows == [{"id": 1}]
    assert "trace_id is not null" in session.sql
    assert "order by id desc" in session.sql
    assert session.params == {"limit": 5}