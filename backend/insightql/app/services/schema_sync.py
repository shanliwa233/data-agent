"""Schema diff：把「上次快照」与「本次拉取」比成增删改三类，供页面直接展示。

纯函数，不碰数据库也不碰网络，便于单测覆盖；口径按 docs/02 §4.2：
覆盖写只保留当前版本，diff 只是给人看的变更摘要，不回放历史。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.clients.mysql_meta import ColumnMeta, TableMeta
from app.repositories.datasources import SnapshotTable
from app.schemas.datasource import TableChangeOut


@dataclass(frozen=True)
class DiffResult:
    added_tables: list[str] = field(default_factory=list)
    removed_tables: list[str] = field(default_factory=list)
    changed_tables: list[TableChangeOut] = field(default_factory=list)
    total_tables: int = 0
    total_columns: int = 0


def _column_changed(old: ColumnMeta, new: ColumnMeta) -> bool:
    """列变化只看影响生成的属性：类型、注释、可空、敏感标记与脱敏规则。"""
    return (
        old.data_type != new.data_type
        or (old.column_comment or "") != (new.column_comment or "")
        or old.is_nullable != new.is_nullable
        or old.is_sensitive != new.is_sensitive
        or (old.mask_rule or "") != (new.mask_rule or "")
    )


def diff_snapshot(old: dict[str, SnapshotTable], new: list[TableMeta]) -> DiffResult:
    """对比快照；首次同步（old 为空）时所有表都算新增。"""
    new_by_name = {table.table_name: table for table in new}
    added = sorted(set(new_by_name) - set(old))
    removed = sorted(set(old) - set(new_by_name))

    changed: list[TableChangeOut] = []
    for name in sorted(set(old) & set(new_by_name)):
        before = old[name]
        after = new_by_name[name]
        after_columns = {column.column_name: column for column in after.columns}
        added_columns = sorted(set(after_columns) - set(before.columns))
        removed_columns = sorted(set(before.columns) - set(after_columns))
        changed_columns = sorted(
            column
            for column in set(before.columns) & set(after_columns)
            if _column_changed(before.columns[column], after_columns[column])
        )
        comment_changed = (before.table_comment or "") != (after.table_comment or "")
        if added_columns or removed_columns or changed_columns or comment_changed:
            changed.append(
                TableChangeOut(
                    table_name=name,
                    added_columns=added_columns,
                    removed_columns=removed_columns,
                    changed_columns=changed_columns,
                    comment_changed=comment_changed,
                )
            )

    return DiffResult(
        added_tables=added,
        removed_tables=removed,
        changed_tables=changed,
        total_tables=len(new),
        total_columns=sum(len(table.columns) for table in new),
    )
