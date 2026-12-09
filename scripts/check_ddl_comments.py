"""迁移自检：平台库 DDL 的 COMMENT 必须与 docs/02 §12.2 逐条一致，缺一条即失败。

用法（仓库根目录）：
    uv run --python 3.12 --no-project scripts/check_ddl_comments.py
退出码：0 通过，1 存在缺失/多余/不一致/表清单不符。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "02-功能详细设计.md"
MIGRATION = ROOT / "backend" / "insightql" / "migrations" / "versions" / "0001_platform_init.py"

P0_TABLES = {
    "datasource",
    "ds_table",
    "ds_column",
    "prompt_template",
    "prompt_version",
    "model_config",
    "query_log",
    "feedback",
    "audit_outbox",
}
FORBIDDEN_TABLES = {"user", "role", "permission"}

_TABLE_RE = re.compile(r"CREATE TABLE\s+t2sql\.([a-z_]+)\s*\(")
_COMMENT_RE = re.compile(
    r"COMMENT ON\s+(TABLE|COLUMN)\s+t2sql\.([a-z_]+(?:\.[a-z_]+)?)\s+IS\s+'((?:[^']|'')*)';"
)


def section_12_2(text: str) -> str:
    start = text.index("### 12.2 平台库")
    end = text.index("### 12.3 认证库")
    return text[start:end]


def extract(sql: str) -> tuple[set[str], dict[str, str]]:
    tables = set(_TABLE_RE.findall(sql))
    comments: dict[str, str] = {}
    for kind, target, body in _COMMENT_RE.findall(sql):
        key = target if kind == "TABLE" else f"{target.split('.')[0]}.{target.split('.')[1]}"
        comments[key] = body.replace("''", "'")
    return tables, comments


def main() -> int:
    doc_sql = section_12_2(DOC.read_text(encoding="utf-8"))
    migration_sql = MIGRATION.read_text(encoding="utf-8")

    doc_tables, doc_comments = extract(doc_sql)
    mig_tables, mig_comments = extract(migration_sql)

    errors: list[str] = []

    missing_tables = P0_TABLES - mig_tables
    extra_tables = mig_tables - P0_TABLES
    if missing_tables:
        errors.append(f"迁移缺少表: {sorted(missing_tables)}")
    if extra_tables:
        errors.append(f"迁移多出表（P0 只允许 9 张）: {sorted(extra_tables)}")
    if mig_tables & FORBIDDEN_TABLES:
        errors.append(f"平台库出现身份表（红线 1）: {sorted(mig_tables & FORBIDDEN_TABLES)}")
    if doc_tables & FORBIDDEN_TABLES:
        errors.append(f"文档定义中出现身份表（红线 1）: {sorted(doc_tables & FORBIDDEN_TABLES)}")

    for table in sorted(P0_TABLES):
        doc_key = table
        if doc_key not in doc_comments:
            errors.append(f"docs/02 缺少表注释: {table}")
        if doc_key not in mig_comments:
            errors.append(f"迁移缺少表注释: {table}")
        elif doc_comments.get(doc_key) != mig_comments[doc_key]:
            errors.append(f"表注释不一致: {table}\n  文档: {doc_comments.get(doc_key)}\n  迁移: {mig_comments[doc_key]}")

    for key, body in sorted(doc_comments.items()):
        table = key.split(".")[0]
        if table not in P0_TABLES or "." not in key:
            continue
        if key not in mig_comments:
            errors.append(f"迁移缺少列注释: {key} -> {body}")
        elif mig_comments[key] != body:
            errors.append(f"列注释不一致: {key}\n  文档: {body}\n  迁移: {mig_comments[key]}")

    for key in sorted(mig_comments):
        table = key.split(".")[0]
        if table in P0_TABLES and "." in key and key not in doc_comments:
            errors.append(f"迁移多出文档未定义的注释: {key}")

    doc_count = sum(1 for k in doc_comments if k.split(".")[0] in P0_TABLES)
    if errors:
        print("DDL COMMENT 自检失败：")
        for error in errors:
            print(f" - {error}")
        return 1

    print(f"DDL COMMENT 自检通过：{len(P0_TABLES)} 张表 / {doc_count} 条注释与 docs/02 §12.2 一致")
    for table in sorted(P0_TABLES):
        print(f"  ok {table}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
