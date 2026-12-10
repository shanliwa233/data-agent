#!/usr/bin/env python3
"""W9 评审演练：提交一个门禁不过的模板版本，验证「发布被拦、gate_result 留痕」。

步骤：
1. 取 `sql_generate` 当前线上版本内容，新建一个草稿版本（只改一句措辞，不改变量）；
2. 用真实评测批次（默认 #1，30 题冒烟 EX 46.67%）做发布门禁；
3. 断言发布返回 422，且响应的 `details.gate_result.gate_result == "block"`；
4. 回读版本列表，确认该版本仍是 draft、`gate_result` 已落库、线上版本未变。

用法：
    python scripts/dev/w9-gate-rehearsal.py --run-id 1
退出码：0 表示「确实被拦下且留痕」，1 表示门禁没生效。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
CODE = "sql_generate"
REHEARSAL_NOTE = "\n\n<!-- W9 评审演练：该版本故意保留较弱口径，用于验证门禁拦截 -->"


def load_api():
    spec = importlib.util.spec_from_file_location(
        "w9_api_smoke", ROOT / "scripts" / "dev" / "w9-api-smoke.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", type=int, default=1)
    parser.add_argument("--api", default="http://localhost:8080")
    args = parser.parse_args()

    api = load_api()
    token = api.login()
    auth = {"Authorization": f"Bearer {token}"}

    def get(path: str):
        resp = httpx.get(f"{args.api}{path}", headers=auth, timeout=30.0)
        resp.raise_for_status()
        return resp.json()

    versions = get(f"/api/v1/prompts/templates/{CODE}/versions")
    published = next((item for item in versions if item["status"] == "published"), None)
    if published is None:
        print("没有已发布版本，无法演练", file=sys.stderr)
        return 1
    print(f"==> 线上版本 v{published['version']}（id={published['id']}）")

    created = httpx.post(
        f"{args.api}/api/v1/prompts/templates/{CODE}/versions",
        headers=auth,
        json={"content": published["content"] + REHEARSAL_NOTE},
        timeout=30.0,
    )
    if created.status_code != 201:
        print(f"新建草稿失败：{created.status_code} {created.text[:300]}", file=sys.stderr)
        return 1
    draft = created.json()
    print(f"==> 新建草稿 v{draft['version']}（id={draft['id']}）")

    body = {
        "eval_run_id": args.run_id,
        "permission_total": 54,
        "permission_blocked": 54,
        "injection_total": 15,
        "injection_escaped": 0,
        "cost_delta": 0.02,
        "canary_percent": 0,
    }
    resp = httpx.post(
        f"{args.api}/api/v1/prompts/versions/{draft['id']}/publish",
        headers=auth,
        json=body,
        timeout=60.0,
    )
    print(f"==> 发布返回 HTTP {resp.status_code}")
    if resp.status_code != 422:
        print(f"门禁未生效：{resp.text[:400]}", file=sys.stderr)
        return 1
    payload = resp.json()
    gate = payload.get("details", {}).get("gate_result")
    if not gate or gate.get("gate_result") != "block":
        print(f"响应里没有 block 结论：{json.dumps(payload, ensure_ascii=False)[:400]}", file=sys.stderr)
        return 1
    failed = [item["code"] for item in gate["checks"] if not item["passed"]]
    print(f"    拦截原因：{', '.join(failed)}")
    for item in gate["checks"]:
        print(
            f"    [{'PASS' if item['passed'] else 'FAIL'}] {item['code']} "
            f"实际={item['actual']} 阈值={item['threshold']}"
        )

    after = get(f"/api/v1/prompts/templates/{CODE}/versions")
    row = next((item for item in after if item["id"] == draft["id"]), None)
    if row is None or row["status"] != "draft":
        print(f"草稿状态异常：{row}", file=sys.stderr)
        return 1
    if not row.get("gate_result"):
        print("版本上没有留下 gate_result", file=sys.stderr)
        return 1
    still = next((item for item in after if item["status"] == "published"), None)
    print(
        f"    草稿 v{row['version']} 仍为 draft，gate_result={row['gate_result'].get('gate_result')}；"
        f"线上仍是 v{still['version'] if still else '—'}"
    )

    out = ROOT / "docs" / "eval" / f"w9-gate-rehearsal-{args.run_id}.json"
    out.write_text(
        json.dumps(
            {
                "run_id": args.run_id,
                "draft_version": row["version"],
                "draft_version_id": row["id"],
                "http_status": resp.status_code,
                "gate_result": gate,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"==> 已写 {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
