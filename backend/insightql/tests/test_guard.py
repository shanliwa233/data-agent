"""Guard W3 保底集：单语句、只允许 SELECT/WITH，拒绝 DDL/DML。"""

from __future__ import annotations

from app.services.guard import check


def test_plain_select_passes() -> None:
    result = check("SELECT a, b FROM t WHERE c = 1 LIMIT 100")
    assert result.passed
    assert result.rule is None


def test_with_clause_passes() -> None:
    result = check("WITH x AS (SELECT a FROM t) SELECT * FROM x")
    assert result.passed


def test_create_table_rejected() -> None:
    result = check("CREATE TABLE evil (id INT)")
    assert not result.passed
    assert result.rule == "FORBIDDEN_STATEMENT"


def test_drop_rejected() -> None:
    result = check("DROP TABLE t")
    assert not result.passed


def test_insert_rejected() -> None:
    result = check("INSERT INTO t (a) VALUES (1)")
    assert not result.passed


def test_update_delete_rejected() -> None:
    assert not check("UPDATE t SET a = 1").passed
    assert not check("DELETE FROM t").passed


def test_multi_statement_rejected() -> None:
    result = check("SELECT a FROM t; DROP TABLE t;")
    assert not result.passed
    assert result.rule == "MULTI_STATEMENT"


def test_non_select_rejected() -> None:
    result = check("SHOW TABLES")
    assert not result.passed
    assert result.rule == "NON_SELECT"


def test_empty_sql_rejected() -> None:
    assert not check("   ").passed
