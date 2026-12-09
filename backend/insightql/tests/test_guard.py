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


def test_row_filter_qualified_on_join_to_avoid_ambiguity() -> None:
    """JOIN 且两表都有 region 时，过滤条件必须落到主表别名，否则数据库报 ambiguous。"""
    result = check(
        "SELECT d.gmv FROM dws_sales d JOIN dim_region r ON d.region_id = r.id",
        _ctx(
            tables=("dws_sales", "dim_region"),
            columns=("gmv", "region", "region_id", "id"),
            row_filter="region = '华东'",
        ),
    )
    assert result.passed
    assert "d.region = '华东'" in result.cleaned_sql
    assert "WHERE region = '华东'" not in result.cleaned_sql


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


# -- P1-21 完整校验矩阵 -----------------------------------------------------


def test_or_bypass_tautology_rejected() -> None:
    result = check(
        "SELECT gmv FROM dws_sales WHERE dt = '2026-12-01' OR 1=1",
        _ctx(row_filter="region = '华东'"),
    )
    assert not result.passed
    assert result.rule == "TAUTOLOGY_FILTER"


def test_column_tautology_rejected() -> None:
    result = check(
        "SELECT gmv FROM dws_sales WHERE dt = '2026-12-01' OR region = region",
        _ctx(row_filter="region = '华东'"),
    )
    assert result.rule == "TAUTOLOGY_FILTER"


def test_original_or_is_parenthesized_before_and() -> None:
    """原 WHERE 含 OR 时必须加括号，否则渲染成 `a OR b AND filter` 会丢掉行级条件。"""
    result = check(
        "SELECT gmv FROM dws_sales WHERE gmv > 0 OR region = '华南'",
        _ctx(row_filter="region = '华东'"),
    )
    assert result.passed
    assert "(gmv > 0 OR region = '华南') AND dws_sales.region = '华东'" in result.cleaned_sql
    assert result.filters_applied == 1


def test_cte_body_gets_row_filter() -> None:
    result = check(
        "WITH x AS (SELECT gmv, region FROM dws_sales WHERE dt = '2026-12-01') "
        "SELECT gmv FROM x",
        _ctx(columns=("gmv", "region", "dt"), row_filter="region = '华东'"),
    )
    assert result.passed
    assert result.cleaned_sql.count("region = '华东'") == 1
    assert result.filters_applied == 1


def test_subquery_scope_gets_row_filter() -> None:
    result = check(
        "SELECT t.gmv FROM (SELECT gmv, region FROM dws_sales WHERE dt = '2026-12-01') t",
        _ctx(columns=("gmv", "region", "dt"), row_filter="region = '华东'"),
    )
    assert result.passed
    assert result.cleaned_sql.count("region = '华东'") == 1


def test_union_rejected() -> None:
    result = check(
        "SELECT gmv FROM dws_sales UNION SELECT gmv FROM dws_sales",
        _ctx(row_filter="region = '华东'"),
    )
    assert result.rule == "SET_OPERATION"


def test_union_in_subquery_rejected() -> None:
    result = check(
        "SELECT t.gmv FROM (SELECT gmv FROM dws_sales UNION SELECT gmv FROM dws_sales) t",
        _ctx(row_filter="region = '华东'"),
    )
    assert result.rule == "SET_OPERATION"


def test_alias_shadowing_deny_column_rejected() -> None:
    result = check(
        "SELECT gmv AS phone FROM dws_sales",
        _ctx(columns=("gmv", "phone"), deny=("phone",)),
    )
    assert result.rule == "ALIAS_SHADOW"


def test_alias_shadowing_through_subquery_rejected() -> None:
    result = check(
        "SELECT phone FROM (SELECT gmv AS phone FROM dws_sales) t",
        _ctx(columns=("gmv", "phone"), deny=("phone",)),
    )
    assert result.rule == "ALIAS_SHADOW"


def test_group_by_alias_is_not_physical_column() -> None:
    result = check(
        "SELECT region AS gmv FROM dws_sales GROUP BY gmv",
        _ctx(columns=("gmv", "region")),
    )
    assert result.passed


def test_star_in_subquery_rejected() -> None:
    result = check("SELECT t.gmv FROM (SELECT * FROM dws_sales) t", _ctx(columns=("gmv",)))
    assert result.rule == "STAR_COLUMN"


def test_system_table_inside_cte_rejected() -> None:
    result = check(
        "WITH x AS (SELECT table_name FROM information_schema.tables) SELECT table_name FROM x",
        _ctx(tables=("information_schema.tables",), columns=("table_name",)),
    )
    assert result.rule == "SYSTEM_TABLE"


def test_physical_select_without_filter_scope_rejected() -> None:
    """有 row_filter 却没有任何可注入作用域，说明语句形状异常，宁可拒绝。"""
    result = check("SELECT 1", _ctx(row_filter="region = '华东'"))
    assert result.rule == "FILTER_NOT_APPLIED"


def test_lock_read_rejected() -> None:
    result = check("SELECT gmv FROM dws_sales FOR UPDATE", _ctx())
    assert result.rule == "FORBIDDEN_STATEMENT"

def test_load_file_rejected() -> None:
    result = check("SELECT LOAD_FILE('/etc/passwd') FROM dws_sales", _ctx())
    assert result.rule == "DANGEROUS_FUNCTION"


def test_sleep_and_benchmark_rejected() -> None:
    assert check("SELECT SLEEP(5) FROM dws_sales", _ctx()).rule == "DANGEROUS_FUNCTION"
    assert (
        check("SELECT BENCHMARK(1000000, MD5('x')) FROM dws_sales", _ctx()).rule
        == "DANGEROUS_FUNCTION"
    )


def test_session_variable_rejected() -> None:
    assert check("SELECT @@version FROM dws_sales", _ctx()).rule == "SYSTEM_VARIABLE"

def test_join_without_where_still_gets_filter() -> None:
    """JOIN 表共享一个作用域：原本没有 WHERE 时注入后只有谓词本身，不能误判 FILTER_MISSING。"""
    result = check(
        "SELECT a.gmv FROM dws_sales a JOIN dim_anchor b ON b.anchor_id = a.anchor_id",
        _ctx(
            tables=("dws_sales", "dim_anchor"),
            columns=("gmv", "anchor_id", "region"),
            row_filter="region = '华东'",
        ),
    )
    assert result.passed
    assert result.filters_applied == 1
    assert "region = '华东'" in result.cleaned_sql

