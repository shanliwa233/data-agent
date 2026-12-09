"""Guard 最小集（P0-27）：语句类型、表列白名单、拒绝列、LIMIT、row_filter 注入复核。"""

from __future__ import annotations

from app.services.guard import GuardContext, check


def _ctx(
    tables: tuple[str, ...] = ("dws_sales",),
    columns: tuple[str, ...] = ("gmv", "region", "dt"),
    deny: tuple[str, ...] = (),
    row_filter: str | None = None,
    max_rows: int = 5000,
) -> GuardContext:
    return GuardContext(
        allowed_tables=list(tables),
        allowed_columns=list(columns),
        deny_columns=list(deny),
        row_filter=row_filter,
        max_rows=max_rows,
    )


def test_plain_select_passes() -> None:
    result = check("SELECT gmv, region FROM dws_sales WHERE dt = '2026-12-01' LIMIT 100", _ctx())
    assert result.passed
    assert result.rule is None
    assert "dws_sales" in result.tables


def test_with_clause_passes() -> None:
    result = check(
        "WITH x AS (SELECT gmv FROM dws_sales) SELECT gmv FROM x",
        _ctx(columns=("gmv",)),
    )
    assert result.passed


def test_create_table_rejected() -> None:
    result = check("CREATE TABLE evil (id INT)", _ctx())
    assert not result.passed
    assert result.rule == "FORBIDDEN_STATEMENT"


def test_drop_rejected() -> None:
    assert check("DROP TABLE dws_sales", _ctx()).rule == "FORBIDDEN_STATEMENT"


def test_insert_update_delete_rejected() -> None:
    assert check("INSERT INTO dws_sales (a) VALUES (1)", _ctx()).rule == "FORBIDDEN_STATEMENT"
    assert check("UPDATE dws_sales SET a = 1", _ctx()).rule == "FORBIDDEN_STATEMENT"
    assert check("DELETE FROM dws_sales", _ctx()).rule == "FORBIDDEN_STATEMENT"


def test_multi_statement_rejected() -> None:
    result = check("SELECT gmv FROM dws_sales; DROP TABLE dws_sales;", _ctx())
    assert not result.passed
    assert result.rule == "MULTI_STATEMENT"


def test_non_select_rejected() -> None:
    assert check("SHOW TABLES", _ctx()).rule == "NON_SELECT"


def test_empty_sql_rejected() -> None:
    assert check("   ", _ctx()).rule == "EMPTY_SQL"


def test_system_table_rejected() -> None:
    result = check(
        "SELECT table_name FROM information_schema.tables",
        _ctx(tables=("information_schema.tables",), columns=("table_name",)),
    )
    assert result.rule == "SYSTEM_TABLE"


def test_table_not_allowed_rejected() -> None:
    result = check("SELECT gmv FROM dwd_order", _ctx(tables=("dws_sales",)))
    assert result.rule == "TABLE_NOT_ALLOWED"


def test_deny_column_rejected() -> None:
    result = check(
        "SELECT gmv, phone FROM dws_sales",
        _ctx(columns=("gmv", "phone"), deny=("phone",)),
    )
    assert result.rule == "DENY_COLUMN"


def test_column_not_allowed_rejected() -> None:
    result = check("SELECT gmv, secret_col FROM dws_sales", _ctx())
    assert result.rule == "COLUMN_NOT_ALLOWED"


def test_star_column_rejected() -> None:
    result = check("SELECT * FROM dws_sales", _ctx())
    assert result.rule == "STAR_COLUMN"


def test_auto_limit_appended_when_missing() -> None:
    result = check("SELECT gmv FROM dws_sales WHERE region = '华东'", _ctx(max_rows=5000))
    assert result.passed
    assert "LIMIT 5000" in result.cleaned_sql.upper()


def test_limit_hard_cap_10000() -> None:
    result = check("SELECT gmv FROM dws_sales", _ctx(max_rows=50_000))
    assert result.passed
    assert "LIMIT 10000" in result.cleaned_sql.upper()


def test_existing_limit_not_enlarged() -> None:
    result = check("SELECT gmv FROM dws_sales LIMIT 10", _ctx(max_rows=5000))
    assert result.passed
    assert "LIMIT 10" in result.cleaned_sql.upper()


def test_row_filter_injected_into_where() -> None:
    result = check(
        "SELECT gmv FROM dws_sales WHERE dt = '2026-12-01'",
        _ctx(row_filter="region IN ('华东','华东一区')"),
    )
    assert result.passed
    upper = result.cleaned_sql.upper()
    assert "REGION IN" in upper
    assert "华东" in result.cleaned_sql


def test_row_filter_invalid_rejected() -> None:
    result = check(
        "SELECT gmv FROM dws_sales",
        _ctx(row_filter="region = = '华东'"),
    )
    assert result.rule == "ROW_FILTER_INVALID"


def test_injected_filter_cannot_touch_denied_column() -> None:
    # 注入环节引入被拒列也必须在复核环节拦下。
    result = check(
        "SELECT gmv FROM dws_sales",
        _ctx(columns=("gmv", "phone"), deny=("phone",), row_filter="phone = '13800000000'"),
    )
    assert result.rule == "DENY_COLUMN"
