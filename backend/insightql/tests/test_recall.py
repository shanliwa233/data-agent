"""轻量召回：打分裁剪、权限减法、上下文携带权限条件。"""

from __future__ import annotations

from app.clients.authz import DataScope
from app.services.recall import SnapshotColumn, SnapshotTable, recall


def _scope(tables: list[str], deny_columns: list[str] | None = None) -> DataScope:
    return DataScope(
        datasource="live_dw",
        tables=tables,
        row_filter="region = '华东'",
        deny_columns=deny_columns or [],
        mask_columns={"nickname": "name"},
        policy_hash="abc12345",
        expires_in=60,
    )


def _table(name: str, comment: str, columns: list[str]) -> SnapshotTable:
    return SnapshotTable(
        name=name,
        comment=comment,
        columns=[
            SnapshotColumn(name=column, comment=column, data_type="varchar")
            for column in columns
        ],
    )


def test_table_limit_is_eight() -> None:
    snapshot = [_table(f"t{i}", f"表{i}", ["a"]) for i in range(10)]
    context = recall("数据", snapshot, _scope(["*"]))
    assert context.table_count == 8


def test_column_limit_is_thirty() -> None:
    columns = [f"c{i}" for i in range(20)]
    snapshot = [_table("t1", "销售额", columns), _table("t2", "订单", columns)]
    context = recall("销售额", snapshot, _scope(["*"]))
    assert context.column_count <= 30


def test_deny_columns_are_removed_before_context() -> None:
    snapshot = [_table("t1", "主播", ["nickname", "gmv", "age"])]
    context = recall("主播", snapshot, _scope(["*"], deny_columns=["nickname", "age"]))
    kept = {column.name for column in context.tables[0].columns}
    assert kept == {"gmv"}
    assert context.deny_columns == ["nickname", "age"]


def test_tables_whitelist_intersects() -> None:
    snapshot = [_table("allowed", "销售额", ["a"]), _table("hidden", "订单", ["b"])]
    context = recall("订单", snapshot, _scope(["allowed"]))
    assert [table.name for table in context.tables] == ["allowed"]


def test_context_carries_permission_conditions() -> None:
    snapshot = [_table("t1", "销售额", ["gmv"])]
    context = recall("销售额", snapshot, _scope(["*"], deny_columns=["age"]))
    assert context.row_filter == "region = '华东'"
    assert context.policy_hash == "abc12345"
    assert context.mask_columns == {"nickname": "name"}


def test_comment_keyword_match_ranks_higher() -> None:
    snapshot = [
        _table("dim_room", "无关表", ["a"]),
        _table("dws_sales", "主播销售额汇总", ["gmv"]),
    ]
    context = recall("销售额", snapshot, _scope(["*"]))
    assert context.tables[0].name == "dws_sales"
