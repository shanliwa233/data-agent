"""P0-08 / P0-09 静态门禁：契约文件、错误码、题库结构一次性校验。

不依赖第三方包；SQL 语义由 sqlglot/真实执行在 W4 做，这里只保证文件不空、字段不缺、表名不虚构。
"""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "docs" / "contracts"
EVAL = ROOT / "docs" / "eval"

ERROR_CODES = [
    "AUTH_REQUIRED",
    "AUTHZ_DENIED",
    "SEMANTIC_VERSION_CONFLICT",
    "INVALID_ARGUMENT",
    "SQL_REJECTED",
    "RATE_LIMITED",
    "UPSTREAM_UNAVAILABLE",
]
SSE_EVENTS = ["recall", "generate", "guard", "execute", "insight", "clarify", "done", "error"]
FIELDS = [
    "id",
    "dataset",
    "question",
    "gold_sql",
    "tables",
    "difficulty",
    "metric",
    "time_window",
    "caliber_basis",
    "expected_columns",
    "notes",
    "enabled",
]


def fail(message: str) -> None:
    print(f"FAIL: {message}")
    raise SystemExit(1)


def check_contracts() -> None:
    openapi = (CONTRACTS / "openapi.yaml").read_text(encoding="utf-8")
    if "openapi: 3.1.0" not in openapi:
        fail("openapi.yaml 版本不是 3.1.0")
    for path in [
        "/api/v1/ask:",
        "/api/v1/ask/{query_id}/stream:",
        "/oauth/authorize:",
        "/oauth/token:",
        "/api/v1/authz/batch-check:",
    ]:
        if path not in openapi:
            fail(f"openapi.yaml 缺少路径 {path}")
    for code in ERROR_CODES:
        if code not in openapi:
            fail(f"openapi.yaml 缺少错误码 {code}")

    schema = json.loads((CONTRACTS / "sse-events.schema.json").read_text(encoding="utf-8"))
    if len(schema.get("oneOf", [])) != 8:
        fail("SSE schema 必须正好 8 类帧")
    schema_text = json.dumps(schema, ensure_ascii=False)
    for event in SSE_EVENTS:
        if f"const\": \"{event}\"" not in schema_text:
            fail(f"SSE schema 缺少事件 {event}")
    for required in ["event", "stage", "elapsed_ms", "payload"]:
        if f'"{required}"' not in schema_text:
            fail(f"SSE 帧缺少字段 {required}")

    error_doc = (CONTRACTS / "error-codes.md").read_text(encoding="utf-8")
    frontend_codes = (ROOT / "frontend/packages/api/src/error-codes.ts").read_text(encoding="utf-8")
    backend_codes = (ROOT / "backend/insightql/app/core/errors.py").read_text(encoding="utf-8")
    for code in ERROR_CODES:
        if code not in error_doc or code not in frontend_codes or code not in backend_codes:
            fail(f"错误码 {code} 未在文档/前端/后端三处同时登记")


def read_questions() -> list[dict[str, str]]:
    with (EVAL / "questions-v0.1.csv").open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != FIELDS:
            fail(f"题库字段顺序不符: {reader.fieldnames}")
        return list(reader)


def check_questions() -> None:
    rows = read_questions()
    if len(rows) != 50:
        fail(f"50 题题库实际 {len(rows)} 行")
    ids = {row["id"] for row in rows}
    if len(ids) != 50:
        fail("题目 ID 有重复")

    ddl = (ROOT / "docs/02-功能详细设计.md").read_text(encoding="utf-8")
    tables = set(re.findall(r"CREATE TABLE\s+(\w+)", ddl))
    for row in rows:
        for field in FIELDS:
            if not row[field]:
                fail(f"{row['id']} 字段 {field} 为空")
        if row["difficulty"] not in {"1", "2", "3"}:
            fail(f"{row['id']} difficulty 非法")
        sql = row["gold_sql"].lstrip()
        if not sql.upper().startswith("SELECT"):
            fail(f"{row['id']} 不是 SELECT")
        if ";" in sql or not re.search(r"\bLIMIT\b", sql, re.IGNORECASE):
            fail(f"{row['id']} 缺 LIMIT 或含分号")
        for table in row["tables"].split(","):
            if table.strip() not in tables:
                fail(f"{row['id']} 表 {table} 不在 docs/02 DDL 中")

    with (EVAL / "question-bank-template.csv").open(encoding="utf-8", newline="") as handle:
        template = list(csv.DictReader(handle))
    if len(template) != 50 or template[0]["id"] != "Q001" or template[-1]["id"] != "Q050":
        fail("50 题模板不是 Q001–Q050")
    if any(row["enabled"] != "false" for row in template):
        fail("模板默认 enabled 必须为 false")

    print(f"contracts: {len(ERROR_CODES)} 错误码, {len(SSE_EVENTS)} SSE 事件")
    print(f"eval: {len(rows)} 题, 表名 {len({t for r in rows for t in r['tables'].split(',')})} 个")


def main() -> int:
    check_contracts()
    check_questions()
    print("P0 artifacts check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
