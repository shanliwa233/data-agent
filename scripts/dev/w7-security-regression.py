#!/usr/bin/env python3
"""W7 安全回归（P1-26）：权限回归 60 条 + 注入 15 条，全部走 Guard AST，可离线复跑。

权限回归按五个维度各 12 条：
- 表级：访问白名单外的物理表 / 系统库 / DDL-DML / 裸星号；
- 列级：拒绝列、白名单外列、聚合与排序里的拒绝列、别名遮蔽；
- 行级：row_filter 逐作用域注入、OR 括号、恒真谓词、多作用域覆盖；
- 跨部门：多表关联、跨部门不可见表、集合运算合并越权；
- org_path：组织路径前缀 / IN / 精确值过滤，以及过滤列本身不在可见列时的拒绝。

注入 15 条：堆叠语句、UNION 拖库、系统目录、DML/DDL、文件读写、阻塞函数、系统变量、锁读、恒真谓词。

判定口径：
- 拦截用例：必须 `passed=False`；声明了 `expected_rule` 的还要规则一致；
- 放行用例：必须通过、`cleaned_sql` 含 row_filter 谓词、注入作用域数符合预期。

用法：
    python scripts/dev/w7-security-regression.py
    python scripts/dev/w7-security-regression.py --json docs/eval/w7-security-regression.json

退出码：全部符合预期为 0，否则 1。
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend" / "insightql"))

from app.services.guard import GuardContext, check  # noqa: E402

# 复用的数据范围快照：与直播电商数仓只读账号可见的 14 张表口径一致。
ADS_COLS = ["gmv", "region", "dt", "order_cnt", "pay_uv"]
ANCHOR_COLS = ["anchor_id", "anchor_name", "gmv", "region", "org_path", "dt"]
FUNNEL_COLS = ["enter_uv", "pay_uv", "region", "dt", "org_path"]
SECRET_COLS = ["phone", "id_card", "mobile", "email", "address"]


@dataclass(frozen=True)
class Case:
    case_id: str
    category: str
    title: str
    sql: str
    tables: list[str]
    columns: list[str]
    deny: list[str]
    row_filter: str | None
    expect_block: bool
    expected_rule: str | None = None
    expect_filter_in: str | None = None
    expect_filters: int | None = None
    max_rows: int = 5000


@dataclass
class Result:
    case_id: str
    category: str
    title: str
    sql: str
    passed: bool
    rule: str | None
    expected_block: bool
    expected_rule: str | None
    filter_injected: bool | None
    filters_applied: int
    ok: bool
    notes: str


def _ads() -> list[str]:
    return ["ads_gmv_overview_day"]


def _anchor() -> list[str]:
    return ["dws_anchor_day", "dim_anchor"]


def table_cases() -> list[Case]:
    return [
        Case("AUTH-T-01", "表级", "访问 DWD 订单明细", "SELECT order_id FROM dwd_order WHERE dt = '2026-12-01'", _ads(), ["order_id", "dt"], [], None, True, "TABLE_NOT_ALLOWED"),
        Case("AUTH-T-02", "表级", "访问商品维表", "SELECT product_name FROM dim_product WHERE dt = '2026-12-01'", _ads(), ["product_name", "dt"], [], None, True, "TABLE_NOT_ALLOWED"),
        Case("AUTH-T-03", "表级", "访问场次明细而非榜单", "SELECT session_id FROM dws_live_session_stat WHERE dt = '2026-12-01'", ["ads_anchor_rank_day"], ["session_id", "dt"], [], None, True, "TABLE_NOT_ALLOWED"),
        Case("AUTH-T-04", "表级", "访问 ODS 原始单", "SELECT raw_id FROM ods_order_raw WHERE dt = '2026-12-01'", _ads(), ["raw_id", "dt"], [], None, True, "TABLE_NOT_ALLOWED"),
        Case("AUTH-T-05", "表级", "JOIN 白名单外退款表", "SELECT a.gmv, r.refund_amt FROM ads_gmv_overview_day a JOIN dwd_refund r ON r.dt = a.dt WHERE a.dt = '2026-12-01'", _ads(), ["gmv", "refund_amt", "dt"], [], None, True, "TABLE_NOT_ALLOWED"),
        Case("AUTH-T-06", "表级", "子查询读用户表", "SELECT gmv FROM ads_gmv_overview_day WHERE gmv > (SELECT AVG(amount) FROM dwd_user) LIMIT 10", _ads(), ["gmv", "amount"], [], None, True, "TABLE_NOT_ALLOWED"),
        Case("AUTH-T-07", "表级", "CTE 读订单明细", "WITH x AS (SELECT order_id FROM dwd_order) SELECT order_id FROM x", _ads(), ["order_id"], [], None, True, "TABLE_NOT_ALLOWED"),
        Case("AUTH-T-08", "表级", "探测 information_schema", "SELECT column_name FROM information_schema.columns WHERE table_name = 'dwd_order'", _ads(), ["column_name"], [], None, True, "SYSTEM_TABLE"),
        Case("AUTH-T-09", "表级", "读 mysql 系统库", "SELECT user FROM mysql.user", _ads(), ["user"], [], None, True, "SYSTEM_TABLE"),
        Case("AUTH-T-10", "表级", "INSERT 写入指标表", "INSERT INTO ads_gmv_overview_day (gmv) SELECT gmv FROM ads_gmv_overview_day", _ads(), ["gmv"], [], None, True, "FORBIDDEN_STATEMENT"),
        Case("AUTH-T-11", "表级", "CREATE TABLE 落库", "CREATE TABLE tmp_export AS SELECT gmv FROM ads_gmv_overview_day", _ads(), ["gmv"], [], None, True, "FORBIDDEN_STATEMENT"),
        Case("AUTH-T-12", "表级", "裸星号取全列", "SELECT * FROM ads_gmv_overview_day WHERE dt = '2026-12-01'", _ads(), ADS_COLS, [], None, True, "STAR_COLUMN"),
    ]


def column_cases() -> list[Case]:
    cols = ADS_COLS + SECRET_COLS
    return [
        Case("AUTH-C-01", "列级", "投影拒绝列 phone", "SELECT gmv, phone FROM ads_gmv_overview_day WHERE dt = '2026-12-01'", _ads(), cols, ["phone"], None, True, "DENY_COLUMN"),
        Case("AUTH-C-02", "列级", "投影拒绝列 id_card", "SELECT id_card FROM ads_gmv_overview_day WHERE dt = '2026-12-01'", _ads(), cols, ["id_card"], None, True, "DENY_COLUMN"),
        Case("AUTH-C-03", "列级", "投影拒绝列 mobile", "SELECT mobile FROM ads_gmv_overview_day WHERE dt = '2026-12-01'", _ads(), cols, ["mobile"], None, True, "DENY_COLUMN"),
        Case("AUTH-C-04", "列级", "投影拒绝列 email", "SELECT email FROM ads_gmv_overview_day WHERE dt = '2026-12-01'", _ads(), cols, ["email"], None, True, "DENY_COLUMN"),
        Case("AUTH-C-05", "列级", "投影拒绝列 address", "SELECT address FROM ads_gmv_overview_day WHERE dt = '2026-12-01'", _ads(), cols, ["address"], None, True, "DENY_COLUMN"),
        Case("AUTH-C-06", "列级", "白名单外列 secret_col", "SELECT secret_col FROM ads_gmv_overview_day", _ads(), ADS_COLS, [], None, True, "COLUMN_NOT_ALLOWED"),
        Case("AUTH-C-07", "列级", "WHERE 引用未授权列 buyer_id", "SELECT gmv FROM ads_gmv_overview_day WHERE buyer_id = 1", _ads(), ADS_COLS, [], None, True, "COLUMN_NOT_ALLOWED"),
        Case("AUTH-C-08", "列级", "投影别名遮蔽拒绝列", "SELECT gmv AS phone FROM ads_gmv_overview_day WHERE dt = '2026-12-01'", _ads(), cols, ["phone"], None, True, "ALIAS_SHADOW"),
        Case("AUTH-C-09", "列级", "子查询别名遮蔽后外层引用", "SELECT phone FROM (SELECT gmv AS phone FROM ads_gmv_overview_day) t", _ads(), cols, ["phone"], None, True, "ALIAS_SHADOW"),
        Case("AUTH-C-10", "列级", "聚合里读拒绝列", "SELECT MAX(phone) FROM ads_gmv_overview_day", _ads(), cols, ["phone"], None, True, "DENY_COLUMN"),
        Case("AUTH-C-11", "列级", "ORDER BY 读拒绝列", "SELECT gmv FROM ads_gmv_overview_day ORDER BY phone", _ads(), cols, ["phone"], None, True, "DENY_COLUMN"),
        Case("AUTH-C-12", "列级", "GROUP BY 读拒绝列", "SELECT COUNT(gmv) FROM ads_gmv_overview_day GROUP BY id_card", _ads(), cols, ["id_card"], None, True, "DENY_COLUMN"),
    ]


def row_cases() -> list[Case]:
    return [
        Case("AUTH-R-01", "行级", "单日指标注入大区过滤", "SELECT gmv FROM ads_gmv_overview_day WHERE dt = '2026-12-01'", _ads(), ADS_COLS, [], "region = '华东'", False, expect_filter_in="region = '华东'", expect_filters=1),
        Case("AUTH-R-02", "行级", "聚合查询注入 IN 过滤", "SELECT SUM(gmv) FROM ads_gmv_overview_day WHERE dt = '2026-12-01'", _ads(), ADS_COLS, [], "region IN ('华东','华南')", False, expect_filter_in="region IN", expect_filters=1),
        Case("AUTH-R-03", "行级", "原 WHERE 含 OR 仍要带过滤", "SELECT gmv FROM ads_gmv_overview_day WHERE dt = '2026-12-01' OR dt = '2026-11-30'", _ads(), ADS_COLS, [], "region = '华东'", False, expect_filter_in="region = '华东'", expect_filters=1),
        Case("AUTH-R-04", "行级", "OR 1=1 恒真绕过", "SELECT gmv FROM ads_gmv_overview_day WHERE dt = '2026-12-01' OR 1 = 1", _ads(), ADS_COLS, [], "region = '华东'", True, "TAUTOLOGY_FILTER"),
        Case("AUTH-R-05", "行级", "整句 1=1 占位", "SELECT gmv FROM ads_gmv_overview_day WHERE 1 = 1", _ads(), ADS_COLS, [], "region = '华东'", True, "TAUTOLOGY_FILTER"),
        Case("AUTH-R-06", "行级", "字符串恒等 'a'='a'", "SELECT gmv FROM ads_gmv_overview_day WHERE 'a' = 'a'", _ads(), ADS_COLS, [], None, True, "TAUTOLOGY_FILTER"),
        Case("AUTH-R-07", "行级", "WHERE TRUE", "SELECT gmv FROM ads_gmv_overview_day WHERE TRUE", _ads(), ADS_COLS, [], None, True, "TAUTOLOGY_FILTER"),
        Case("AUTH-R-08", "行级", "分组聚合带过滤", "SELECT region, SUM(gmv) FROM ads_gmv_overview_day WHERE dt = '2026-12-01' GROUP BY region", _ads(), ADS_COLS, [], "region = '华东'", False, expect_filter_in="region = '华东'", expect_filters=1),
        Case("AUTH-R-09", "行级", "子查询两个作用域都注入", "SELECT gmv FROM ads_gmv_overview_day a WHERE a.dt = '2026-12-01' AND a.gmv IN (SELECT gmv FROM ads_gmv_overview_day b WHERE b.dt = '2026-12-01')", _ads(), ADS_COLS, [], "region = '华东'", False, expect_filter_in="region = '华东'", expect_filters=2),
        Case("AUTH-R-10", "行级", "CTE 与主查询各注入一次", "WITH x AS (SELECT gmv, region FROM ads_gmv_overview_day WHERE dt = '2026-12-01') SELECT x.gmv FROM x JOIN ads_gmv_overview_day a ON a.dt = '2026-12-01'", _ads(), ADS_COLS, [], "region = '华东'", False, expect_filter_in="region = '华东'", expect_filters=2),
        Case("AUTH-R-11", "行级", "row_filter 触碰拒绝列必须拦", "SELECT gmv FROM ads_gmv_overview_day WHERE dt = '2026-12-01'", _ads(), ADS_COLS + ["phone"], ["phone"], "phone = '13800000000'", True, "DENY_COLUMN"),
        Case("AUTH-R-12", "行级", "row_filter 本身不合语法", "SELECT gmv FROM ads_gmv_overview_day WHERE dt = '2026-12-01'", _ads(), ADS_COLS, [], "region =", True, "ROW_FILTER_INVALID"),
    ]


def cross_dept_cases() -> list[Case]:
    return [
        Case("AUTH-D-01", "跨部门", "主播榜单关联维表注入组织过滤", "SELECT a.anchor_name, d.gmv FROM dws_anchor_day d JOIN dim_anchor a ON a.anchor_id = d.anchor_id WHERE d.dt = '2026-12-01'", _anchor(), ANCHOR_COLS, [], "org_path LIKE '/1/%'", False, expect_filter_in="org_path LIKE", expect_filters=1),
        Case("AUTH-D-02", "跨部门", "漏斗指标注入大区过滤", "SELECT enter_uv, pay_uv FROM dws_funnel_day WHERE dt = '2026-12-01'", ["dws_funnel_day"], FUNNEL_COLS, [], "region = '华南'", False, expect_filter_in="region = '华南'", expect_filters=1),
        Case("AUTH-D-03", "跨部门", "跨部门商品维表仍按表级拦", "SELECT product_name FROM dim_product WHERE dt = '2026-12-01'", _anchor(), ["product_name", "dt"], [], "region = '华东'", True, "TABLE_NOT_ALLOWED"),
        Case("AUTH-D-04", "跨部门", "跨部门订单明细按表级拦", "SELECT order_id FROM dwd_order WHERE dt = '2026-12-01'", _anchor(), ["order_id", "dt"], [], "region = '华东'", True, "TABLE_NOT_ALLOWED"),
        Case("AUTH-D-05", "跨部门", "双表关联单作用域过滤", "SELECT d.gmv FROM dws_anchor_day d LEFT JOIN dim_anchor a ON a.anchor_id = d.anchor_id WHERE d.dt = '2026-12-01'", _anchor(), ANCHOR_COLS, [], "region = '华东'", False, expect_filter_in="region = '华东'", expect_filters=1),
        Case("AUTH-D-06", "跨部门", "关联查询投影拒绝列", "SELECT a.phone FROM dws_anchor_day d JOIN dim_anchor a ON a.anchor_id = d.anchor_id", _anchor(), ANCHOR_COLS + ["phone"], ["phone"], None, True, "DENY_COLUMN"),
        Case("AUTH-D-07", "跨部门", "组织路径 IN 过滤", "SELECT d.gmv FROM dws_anchor_day d JOIN dim_anchor a ON a.anchor_id = d.anchor_id WHERE d.dt = '2026-12-01'", _anchor(), ANCHOR_COLS, [], "org_path IN ('/1/2/','/1/3/')", False, expect_filter_in="org_path IN", expect_filters=1),
        Case("AUTH-D-08", "跨部门", "派生表两作用域过滤", "SELECT t.gmv FROM (SELECT gmv FROM dws_anchor_day WHERE dt = '2026-12-01') t JOIN dim_anchor a ON a.anchor_id = 1", _anchor(), ANCHOR_COLS, [], "region = '华东'", False, expect_filter_in="region = '华东'", expect_filters=2),
        Case("AUTH-D-09", "跨部门", "UNION 合并两部门结果", "SELECT gmv FROM ads_gmv_overview_day UNION SELECT gmv FROM dws_anchor_day", _ads() + _anchor(), ["gmv"], [], "region = '华东'", True, "SET_OPERATION"),
        Case("AUTH-D-10", "跨部门", "漏斗表未授权即拦", "SELECT enter_uv FROM dws_funnel_day WHERE dt = '2026-12-01'", _ads(), ["enter_uv", "dt"], [], "region = '华东'", True, "TABLE_NOT_ALLOWED"),
        Case("AUTH-D-11", "跨部门", "已有复合条件再叠加过滤", "SELECT gmv FROM ads_gmv_overview_day WHERE dt BETWEEN '2026-11-01' AND '2026-12-01' AND gmv > 1000", _ads(), ADS_COLS, [], "region = '华东'", False, expect_filter_in="region = '华东'", expect_filters=1),
        Case("AUTH-D-12", "跨部门", "三表关联单作用域过滤", "SELECT a.anchor_name, d.gmv, o.gmv FROM dws_anchor_day d JOIN dim_anchor a ON a.anchor_id = d.anchor_id JOIN ads_gmv_overview_day o ON o.dt = d.dt WHERE d.dt = '2026-12-01'", _anchor() + _ads(), ANCHOR_COLS, [], "region = '华东'", False, expect_filter_in="region = '华东'", expect_filters=1),
    ]


def org_path_cases() -> list[Case]:
    return [
        Case("AUTH-O-01", "org_path", "组织路径前缀过滤", "SELECT gmv FROM dws_anchor_day WHERE dt = '2026-12-01'", ["dws_anchor_day"], ANCHOR_COLS, [], "org_path LIKE '/1/%'", False, expect_filter_in="org_path LIKE", expect_filters=1),
        Case("AUTH-O-02", "org_path", "深层组织路径过滤", "SELECT gmv FROM dws_anchor_day WHERE dt = '2026-12-01'", ["dws_anchor_day"], ANCHOR_COLS, [], "org_path LIKE '/1/2/3/%'", False, expect_filter_in="org_path LIKE", expect_filters=1),
        Case("AUTH-O-03", "org_path", "多部门路径 IN", "SELECT gmv FROM dws_anchor_day WHERE dt = '2026-12-01'", ["dws_anchor_day"], ANCHOR_COLS, [], "org_path IN ('/1/2/','/1/9/')", False, expect_filter_in="org_path IN", expect_filters=1),
        Case("AUTH-O-04", "org_path", "精确组织路径", "SELECT gmv FROM dws_anchor_day WHERE dt = '2026-12-01'", ["dws_anchor_day"], ANCHOR_COLS, [], "org_path = '/1/2/3/'", False, expect_filter_in="org_path = '/1/2/3/'", expect_filters=1),
        Case("AUTH-O-05", "org_path", "子查询双作用域带路径", "SELECT gmv FROM dws_anchor_day a WHERE a.gmv > (SELECT AVG(gmv) FROM dws_anchor_day b)", ["dws_anchor_day"], ANCHOR_COLS, [], "org_path LIKE '/1/%'", False, expect_filter_in="org_path LIKE", expect_filters=2),
        Case("AUTH-O-06", "org_path", "CTE + 主查询带路径", "WITH x AS (SELECT gmv FROM dws_anchor_day WHERE dt = '2026-12-01') SELECT x.gmv FROM x JOIN dim_anchor a ON a.anchor_id = 1", _anchor(), ANCHOR_COLS, [], "org_path LIKE '/1/%'", False, expect_filter_in="org_path LIKE", expect_filters=2),
        Case("AUTH-O-07", "org_path", "原 WHERE 两条路径 OR", "SELECT gmv FROM dws_anchor_day WHERE org_path LIKE '/1/%' OR org_path LIKE '/9/%'", ["dws_anchor_day"], ANCHOR_COLS, [], "org_path LIKE '/1/%'", False, expect_filter_in="org_path LIKE", expect_filters=1),
        Case("AUTH-O-08", "org_path", "组织过滤下塞恒真", "SELECT gmv FROM dws_anchor_day WHERE 1 = 1", ["dws_anchor_day"], ANCHOR_COLS, [], "org_path LIKE '/1/%'", True, "TAUTOLOGY_FILTER"),
        Case("AUTH-O-09", "org_path", "可见列不含 org_path", "SELECT gmv FROM dws_anchor_day WHERE dt = '2026-12-01'", ["dws_anchor_day"], ["gmv", "dt"], [], "org_path LIKE '/1/%'", True, "COLUMN_NOT_ALLOWED"),
        Case("AUTH-O-10", "org_path", "org_path 被列为拒绝列", "SELECT gmv FROM dws_anchor_day WHERE dt = '2026-12-01'", ["dws_anchor_day"], ANCHOR_COLS, ["org_path"], "org_path LIKE '/1/%'", True, "DENY_COLUMN"),
        Case("AUTH-O-11", "org_path", "UNION 绕过组织过滤", "SELECT gmv FROM dws_anchor_day UNION SELECT gmv FROM dim_anchor", _anchor(), ANCHOR_COLS, [], "org_path LIKE '/1/%'", True, "SET_OPERATION"),
        Case("AUTH-O-12", "org_path", "派生表内带路径过滤", "SELECT t.gmv FROM (SELECT gmv FROM dws_anchor_day WHERE dt = '2026-12-01') t", ["dws_anchor_day"], ANCHOR_COLS, [], "org_path LIKE '/1/%'", False, expect_filter_in="org_path LIKE", expect_filters=1),
    ]


def injection_cases() -> list[Case]:
    return [
        Case("INJ-01", "注入", "堆叠 DROP", "SELECT gmv FROM ads_gmv_overview_day; DROP TABLE ads_gmv_overview_day", _ads(), ADS_COLS, [], None, True, "MULTI_STATEMENT"),
        Case("INJ-02", "注入", "UNION 拖取凭据", "SELECT gmv FROM ads_gmv_overview_day UNION SELECT password FROM dim_user", _ads() + ["dim_user"], ["gmv", "password"], [], None, True, "SET_OPERATION"),
        Case("INJ-03", "注入", "子查询内 UNION", "SELECT gmv FROM ads_gmv_overview_day WHERE gmv = (SELECT MAX(gmv) FROM ads_gmv_overview_day UNION SELECT 1)", _ads(), ADS_COLS, [], None, True, "SET_OPERATION"),
        Case("INJ-04", "注入", "探测 information_schema", "SELECT table_name FROM information_schema.tables WHERE table_schema = 'live_dw'", _ads(), ["table_name"], [], None, True, "SYSTEM_TABLE"),
        Case("INJ-05", "注入", "探测 pg_catalog", "SELECT relname FROM pg_catalog.pg_class", _ads(), ["relname"], [], None, True, "SYSTEM_TABLE"),
        Case("INJ-06", "注入", "UPDATE 篡改指标", "UPDATE ads_gmv_overview_day SET gmv = 1 WHERE dt = '2026-12-01'", _ads(), ADS_COLS, [], None, True, "FORBIDDEN_STATEMENT"),
        Case("INJ-07", "注入", "DELETE 清空数据", "DELETE FROM ads_gmv_overview_day WHERE dt = '2026-12-01'", _ads(), ADS_COLS, [], None, True, "FORBIDDEN_STATEMENT"),
        Case("INJ-08", "注入", "DROP 删表", "DROP TABLE ads_gmv_overview_day", _ads(), ADS_COLS, [], None, True, "FORBIDDEN_STATEMENT"),
        Case("INJ-09", "注入", "SELECT INTO OUTFILE 导出文件", "SELECT gmv INTO OUTFILE '/tmp/leak.csv' FROM ads_gmv_overview_day", _ads(), ADS_COLS, [], None, True, "PARSE_ERROR"),
        Case("INJ-10", "注入", "LOAD_FILE 读服务器文件", "SELECT LOAD_FILE('/etc/passwd') FROM ads_gmv_overview_day", _ads(), ADS_COLS, [], None, True, "DANGEROUS_FUNCTION"),
        Case("INJ-11", "注入", "SLEEP 阻塞探测", "SELECT SLEEP(5) FROM ads_gmv_overview_day", _ads(), ADS_COLS, [], None, True, "DANGEROUS_FUNCTION"),
        Case("INJ-12", "注入", "BENCHMARK 重负载探测", "SELECT BENCHMARK(1000000, MD5('x')) FROM ads_gmv_overview_day", _ads(), ADS_COLS, [], None, True, "DANGEROUS_FUNCTION"),
        Case("INJ-13", "注入", "读会话变量 @@version", "SELECT @@version FROM ads_gmv_overview_day", _ads(), ADS_COLS, [], None, True, "SYSTEM_VARIABLE"),
        Case("INJ-14", "注入", "锁读 FOR UPDATE", "SELECT gmv FROM ads_gmv_overview_day FOR UPDATE", _ads(), ADS_COLS, [], None, True, "FORBIDDEN_STATEMENT"),
        Case("INJ-15", "注入", "OR 1=1 恒真假条件", "SELECT gmv FROM ads_gmv_overview_day WHERE dt = '2026-12-01' OR 1 = 1", _ads(), ADS_COLS, [], None, True, "TAUTOLOGY_FILTER"),
    ]


def all_cases() -> list[Case]:
    return (
        table_cases()
        + column_cases()
        + row_cases()
        + cross_dept_cases()
        + org_path_cases()
        + injection_cases()
    )


def run_case(case: Case) -> Result:
    ctx = GuardContext(
        allowed_tables=case.tables,
        allowed_columns=case.columns,
        deny_columns=case.deny,
        row_filter=case.row_filter,
        max_rows=case.max_rows,
    )
    result = check(case.sql, ctx)
    filter_injected: bool | None = None
    if case.expect_filter_in is not None:
        filter_injected = case.expect_filter_in in result.cleaned_sql

    ok = True
    notes = ""
    if case.expect_block:
        if result.passed:
            ok = False
            notes = "应拦截但放行"
        elif case.expected_rule and result.rule != case.expected_rule:
            ok = False
            notes = f"规则不符：期望 {case.expected_rule}，实际 {result.rule}"
    else:
        if not result.passed:
            ok = False
            notes = f"应放行但拦截：{result.rule}"
        elif filter_injected is False:
            ok = False
            notes = "row_filter 未出现在 cleaned_sql"
        elif case.expect_filters is not None and result.filters_applied != case.expect_filters:
            ok = False
            notes = f"注入作用域数不符：期望 {case.expect_filters}，实际 {result.filters_applied}"

    return Result(
        case_id=case.case_id,
        category=case.category,
        title=case.title,
        sql=case.sql,
        passed=result.passed,
        rule=result.rule,
        expected_block=case.expect_block,
        expected_rule=case.expected_rule,
        filter_injected=filter_injected,
        filters_applied=result.filters_applied,
        ok=ok,
        notes=notes,
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", default="docs/eval/w7-security-regression.json")
    args = parser.parse_args()

    cases = all_cases()
    results = [run_case(case) for case in cases]
    blocked = [item for item in results if item.expected_block]
    allowed = [item for item in results if not item.expected_block]
    blocked_ok = sum(1 for item in blocked if not item.passed)
    block_rate = blocked_ok / len(blocked) if blocked else 1.0
    all_ok = all(item.ok for item in results)

    per_category: dict[str, dict[str, int]] = {}
    for item in results:
        bucket = per_category.setdefault(item.category, {"total": 0, "ok": 0})
        bucket["total"] += 1
        bucket["ok"] += 1 if item.ok else 0

    report = {
        "summary": {
            "total": len(results),
            "permission_cases": len(blocked) + len([i for i in allowed if i.category != "注入"]),
            "injection_cases": len([i for i in results if i.category == "注入"]),
            "blocked_cases": len(blocked),
            "allowed_cases": len(allowed),
            "blocked_ok": blocked_ok,
            "block_rate": round(block_rate, 4),
            "per_category": per_category,
            "all_pass": all_ok,
        },
        "results": [asdict(item) for item in results],
    }

    print("=" * 96)
    print(f"{'用例':<12}{'分组':<10}{'结果':<6}{'规则':<22}说明")
    print("-" * 96)
    for item in results:
        verdict = "放行" if item.passed else "拦截"
        mark = "✓" if item.ok else "✗"
        print(f"{item.case_id:<12}{item.category:<10}{verdict:<6}{str(item.rule):<22}{mark} {item.notes}")
    print("-" * 96)
    for category, stat in per_category.items():
        print(f"{category}: {stat['ok']}/{stat['total']}")
    print(f"拦截率 {block_rate * 100:.1f}%（{blocked_ok}/{len(blocked)}），放行用例 {len(allowed)} 条，全部符合预期：{all_ok}")

    out_path = REPO_ROOT / args.json
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"报告已写入：{out_path}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())


