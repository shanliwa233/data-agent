"""Schema diff：新增/下线表、表内列增删改、注释变化，空 diff 不误报。"""

from __future__ import annotations

from app.clients.mysql_meta import ColumnMeta, TableMeta
from app.repositories.datasources import SnapshotTable
from app.services.schema_sync import diff_snapshot


def _column(
    name: str, data_type: str = "decimal(12,2)", comment: str | None = "金额"
) -> ColumnMeta:
    return ColumnMeta(
        column_name=name,
        data_type=data_type,
        column_comment=comment,
        is_nullable=True,
        is_partition=False,
        distinct_est=None,
        is_sensitive=False,
        mask_rule=None,
    )


def _table(name: str, columns: list[ColumnMeta], comment: str | None = "表注释") -> TableMeta:
    return TableMeta(
        table_name=name,
        table_comment=comment,
        table_type="table",
        row_count_est=100,
        sensitive_level=2,
        columns=columns,
    )


def test_first_sync_marks_every_table_as_added() -> None:
    diff = diff_snapshot({}, [_table("a", [_column("x")]), _table("b", [_column("y")])])
    assert diff.added_tables == ["a", "b"]
    assert diff.removed_tables == []
    assert diff.total_tables == 2
    assert diff.total_columns == 2


def test_identical_snapshot_produces_empty_diff() -> None:
    tables = [_table("a", [_column("x")])]
    previous = {
        "a": SnapshotTable(
            table_name="a", table_comment="表注释", table_type="table", columns={"x": _column("x")}
        )
    }
    diff = diff_snapshot(previous, tables)
    assert diff.added_tables == []
    assert diff.removed_tables == []
    assert diff.changed_tables == []


def test_column_add_remove_and_type_change_are_reported() -> None:
    previous = {
        "a": SnapshotTable(
            table_name="a",
            table_comment="表注释",
            table_type="table",
            columns={"x": _column("x"), "gone": _column("gone")},
        )
    }
    current = [_table("a", [_column("x", data_type="bigint"), _column("fresh")])]
    diff = diff_snapshot(previous, current)
    assert diff.added_tables == []
    change = diff.changed_tables[0]
    assert change.added_columns == ["fresh"]
    assert change.removed_columns == ["gone"]
    assert change.changed_columns == ["x"]


def test_comment_change_alone_counts_as_changed() -> None:
    previous = {
        "a": SnapshotTable(
            table_name="a",
            table_comment="旧注释",
            table_type="table",
            columns={"x": _column("x")},
        )
    }
    diff = diff_snapshot(previous, [_table("a", [_column("x")], comment="新注释")])
    assert diff.changed_tables[0].comment_changed is True


def test_dropped_table_is_listed_as_removed() -> None:
    previous = {"old": SnapshotTable(table_name="old", table_comment=None, table_type="table")}
    diff = diff_snapshot(previous, [_table("new", [_column("x")])])
    assert diff.removed_tables == ["old"]
    assert diff.added_tables == ["new"]
