"""SQL 指纹：字面量 / 空白 / 大小写归一，同类语句指纹一致。"""

from __future__ import annotations

from app.core.fingerprint import normalize_sql, sql_fingerprint


def test_literals_and_whitespace_are_normalized() -> None:
    left = "SELECT a, b FROM t WHERE c = 10 AND d = 'x'"
    right = "  select a,b from t where c=20 and d='y'  "
    assert normalize_sql(left) == normalize_sql(right)
    assert sql_fingerprint(left) == sql_fingerprint(right)


def test_different_shape_differs() -> None:
    one = "SELECT a FROM t"
    two = "SELECT a, b FROM t"
    assert sql_fingerprint(one) != sql_fingerprint(two)


def test_fingerprint_length() -> None:
    assert len(sql_fingerprint("SELECT 1")) == 32
