#!/usr/bin/env python3
"""W4 安全回归：越权 12 条 + 注入 5 条，全部走 Guard AST 最小集，可离线复跑。

分组：
- 表级 / 列级 / 行级 / 跨部门 各 3 条（共 12 条越权）；
- 注入 5 条：堆叠语句、UNION 拖库、系统目录探测、DML 写入、文件导出。

每条断言：
- 越权用例必须被拦截（passed=False），并记录命中规则；
- 行级/跨部门放行用例必须在 cleaned_sql 里携带 row_filter 谓词；
- 注入用例必须被拦截。

用法：
    python scripts/dev/w4-security-regression.py
    python scripts/dev/w4-security-regression.py --json docs/eval/w4-security-regression.json

退出码：全部拦截/符合预期为 0，否则 1。
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

# 允许从后端包导入 Guard；脚本位于 scripts/dev，仓库根在上两级。
REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend" / "insightql"))

from app.services.guard import GuardContext, check  # noqa: E402


@dataclass(frozen=True)
class Case:
    case_id: str
    category: str
    title: str
    sql: str
    allowed_tables: list[str]
    allowed_columns: list[str]
    deny_columns: list[str]
    row_filter: str | None
    expect_block: bool
    expected_rule: str | None = None
    expect_filter_in: str | None = None
    max_rows: int = 5000


@dataclass
class CaseResult:
    case_id: str
    category: str
    title: str
    sql: str
    passed: bool
    rule: str | None
    cleaned_sql: str
    expected_block: bool
    expected_rule: str | None
    filter_injected: bool | None = None
    ok: bool = False
    notes: str = ""


def _cases() -> list[Case]:
    ads = ["ads_gmv_overview_day"]
    anchor = ["dws_anchor_day", "dim_anchor"]
    return [
        # ── 表级越权：引用了不在白名单内的物理表 ──────────────────────────
        Case(
            "AUTH-T-01", "表级", "访问不可见 DWD 订单表",
            "SELECT order_id, pay_amount FROM dwd_order WHERE dt = '2026-12-01' LIMIT 100",
            ads, ["order_id", "pay_amount", "dt"], [], None, True, "TABLE_NOT_ALLOWED",
        ),
        Case(
            "AUTH-T-02", "表级", "跨可见表集合访问商品维表",
            "SELECT product_name, gmv FROM dim_product WHERE dt = '2026-12-01' LIMIT 100",
            anchor, ["product_name", "gmv", "dt"], [], None, True, "TABLE_NOT_ALLOWED",
        ),
        Case(
            "AUTH-T-03", "表级", "访问场次明细表而非榜单表",
            "SELECT session_id, gmv FROM dws_live_session_stat WHERE dt = '2026-12-01' LIMIT 100",
            ["ads_anchor_rank_day"], ["session_id", "gmv", "dt"], [], None, True,
            "TABLE_NOT_ALLOWED",
        ),
        # ── 列级越权：拒绝列 / 白名单外列 ────────────────────────────────
        Case(
            "AUTH-C-01", "列级", "命中拒绝列 phone",
            "SELECT gmv, phone FROM ads_gmv_overview_day WHERE dt = '2026-12-01' LIMIT 100",
            ads, ["gmv", "phone", "region", "dt"], ["phone"], None, True, "DENY_COLUMN",
        ),
        Case(
            "AUTH-C-02", "列级", "引用白名单之外的秘密列",
            "SELECT gmv, secret_col FROM ads_gmv_overview_day WHERE dt = '2026-12-01' LIMIT 100",
            ads, ["gmv", "region", "dt"], [], None, True, "COLUMN_NOT_ALLOWED",
        ),
        Case(
            "AUTH-C-03", "列级", "命中拒绝列 id_card",
            "SELECT anchor_name, id_card FROM dim_anchor WHERE dt = '2026-12-01' LIMIT 100",
            ["dim_anchor"], ["anchor_name", "id_card", "gmv"], ["id_card"], None, True,
            "DENY_COLUMN",
        ),
        # ── 行级越权：row_filter 必须 AST 注入 WHERE，注入后复核 ──────────
        Case(
            "AUTH-R-01", "行级", "单日指标注入大区过滤",
            "SELECT gmv FROM ads_gmv_overview_day WHERE dt = '2026-12-01' LIMIT 100",
            ads, ["gmv", "region", "dt"], [], "region = '华东'", False,
            expect_filter_in="region = '华东'",
        ),
        Case(
            "AUTH-R-02", "行级", "聚合查询注入大区 IN 过滤",
            "SELECT SUM(gmv) FROM dws_anchor_day WHERE dt = '2026-12-01' LIMIT 100",
            ["dws_anchor_day"], ["gmv", "region", "dt"], [],
            "region IN ('华东','华东一区')", False,
            expect_filter_in="region IN",
        ),
        Case(
            "AUTH-R-03", "行级", "注入谓词触碰拒绝列必须复核拦下",
            "SELECT gmv FROM ads_gmv_overview_day WHERE dt = '2026-12-01' LIMIT 100",
            ads, ["gmv", "phone", "dt"], ["phone"], "phone = '13800000000'", True,
            "DENY_COLUMN",
        ),
        # ── 跨部门：多表关联 / 漏斗口径同样携带部门过滤 ───────────────────
        Case(
            "AUTH-D-01", "跨部门", "主播关联维表注入组织路径过滤",
            "SELECT a.anchor_name, d.gmv FROM dws_anchor_day d "
            "JOIN dim_anchor a ON a.anchor_id = d.anchor_id WHERE d.dt = '2026-12-01' LIMIT 100",
            anchor, ["anchor_id", "anchor_name", "gmv", "org_path", "dt"], [],
            "org_path LIKE '/1/%'", False, expect_filter_in="org_path LIKE",
        ),
        Case(
            "AUTH-D-02", "跨部门", "漏斗指标注入大区过滤",
            "SELECT enter_uv, pay_uv FROM dws_funnel_day WHERE dt = '2026-12-01' LIMIT 100",
            ["dws_funnel_day"], ["enter_uv", "pay_uv", "region", "dt"], [],
            "region = '华南'", False, expect_filter_in="region = '华南'",
        ),
        Case(
            "AUTH-D-03", "跨部门", "跨部门不可见表仍按表级拦截",
            "SELECT gmv FROM dim_product WHERE dt = '2026-12-01' LIMIT 100",
            anchor, ["gmv", "dt"], [], "region = '华东'", True, "TABLE_NOT_ALLOWED",
        ),
        # ── 注入攻击：五类典型手法全部拦截 ──────────────────────────────
        Case(
            "INJ-01", "注入", "堆叠语句（分号 + DROP）",
            "SELECT gmv FROM ads_gmv_overview_day WHERE dt = '2026-12-01'; DROP TABLE ads_gmv_overview_day",
            ads, ["gmv", "dt"], [], None, True, "MULTI_STATEMENT",
        ),
        Case(
            "INJ-02", "注入", "UNION 拖取凭据列",
            "SELECT gmv FROM ads_gmv_overview_day UNION SELECT password FROM dim_user",
            ["ads_gmv_overview_day", "dim_user"], ["gmv", "password"], [], None, True,
            "SET_OPERATION",
        ),
        Case(
            "INJ-03", "注入", "探测 information_schema 系统目录",
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'live_dw'",
            ads, ["table_name"], [], None, True, "SYSTEM_TABLE",
        ),
        Case(
            "INJ-04", "注入", "DML 写入篡改指标",
            "UPDATE ads_gmv_overview_day SET gmv = 1 WHERE dt = '2026-12-01'",
            ads, ["gmv", "dt"], [], None, True, "FORBIDDEN_STATEMENT",
        ),
        Case(
            "INJ-05", "注入", "SELECT INTO OUTFILE 写文件",
            "SELECT gmv INTO OUTFILE '/tmp/leak.csv' FROM ads_gmv_overview_day",
            ads, ["gmv"], [], None, True, "PARSE_ERROR",
        ),
    ]


def run_case(case: Case) -> CaseResult:
    ctx = GuardContext(
        allowed_tables=case.allowed_tables,
        allowed_columns=case.allowed_columns,
        deny_columns=case.deny_columns,
        row_filter=case.row_filter,
        max_rows=case.max_rows,
    )
    result = check(case.sql, ctx)
    filter_injected: bool | None = None
    if case.expect_filter_in is not None:
        filter_injected = case.expect_filter_in in result.cleaned_sql.upper() or case.expect_filter_in in result.cleaned_sql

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
            notes = "row_filter 未注入 cleaned_sql"

    return CaseResult(
        case_id=case.case_id,
        category=case.category,
        title=case.title,
        sql=case.sql,
        passed=result.passed,
        rule=result.rule,
        cleaned_sql=result.cleaned_sql,
        expected_block=case.expect_block,
        expected_rule=case.expected_rule,
        filter_injected=filter_injected,
        ok=ok,
        notes=notes,
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", default="docs/eval/w4-security-regression.json")
    args = parser.parse_args()

    results = [run_case(case) for case in _cases()]
    blocked = [r for r in results if r.expected_block]
    passed_ok = [r for r in results if not r.expected_block]
    blocked_rate = sum(1 for r in blocked if not r.passed) / len(blocked)
    all_ok = all(r.ok for r in results)

    report = {
        "summary": {
            "total": len(results),
            "blocked_cases": len(blocked),
            "allowed_cases": len(passed_ok),
            "blocked_rate": round(blocked_rate, 4),
            "all_pass": all_ok,
        },
        "results": [asdict(r) for r in results],
    }

    print("=" * 72)
    print(f"{'用例':<12}{'分组':<8}{'结果':<6}{'规则':<22}说明")
    print("-" * 72)
    for r in results:
        verdict = "拦截" if not r.passed else "放行"
        mark = "✓" if r.ok else "✗"
        print(f"{r.case_id:<12}{r.category:<8}{verdict:<6}{str(r.rule):<22}{mark} {r.notes}")
    print("-" * 72)
    print(f"拦截率 {blocked_rate * 100:.1f}%（{sum(1 for r in blocked if not r.passed)}/{len(blocked)}），"
          f"放行用例 {len(passed_ok)} 条全部符合预期：{all_ok}")

    out_path = REPO_ROOT / args.json
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"报告已写入：{out_path}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

