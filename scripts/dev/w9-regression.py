#!/usr/bin/env python3
"""W9 回归自动化（P2-10）：跑权限回归 + 注入用例，产出可直接喂给门禁的计数。

流程：
1. 调 `w7-security-regression.py`（75 条：54 条应拦截 + 21 条应放行，含 15 条注入），
   把明细写到 `docs/eval/w9-security-regression.json`；
2. 断言「应拦截 100% 被拦、注入 0 越界」，任何一条不符合即以非 0 退出；
3. 打印门禁入参（permission_total / permission_blocked / injection_total / injection_escaped）。

用法：
    python scripts/dev/w9-regression.py                    # 只跑回归
    python scripts/dev/w9-regression.py --gate --run-id 5  # 跑完回归再算门禁
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
SECURITY_JSON = ROOT / "docs" / "eval" / "w9-security-regression.json"


def run_security() -> dict:
    print("==> 1/2 权限回归 + 注入用例（Guard AST，离线）")
    proc = subprocess.run(
        [PY, str(ROOT / "scripts" / "dev" / "w7-security-regression.py"), "--json", str(SECURITY_JSON)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-2000:], file=sys.stderr)
        raise SystemExit("安全回归未通过，禁止进入门禁")
    summary = json.loads(SECURITY_JSON.read_text(encoding="utf-8"))["summary"]
    print(
        f"    共 {summary['total']} 条：应拦截 {summary['blocked_cases']} / "
        f"实拦 {summary['blocked_ok']}，注入 {summary['injection_cases']} 条 0 越界"
    )
    if not summary["all_pass"]:
        raise SystemExit("安全回归存在未符合预期用例")
    return summary


def call_gate(summary: dict, run_id: int) -> int:
    sys.path.insert(0, str(ROOT / "scripts" / "dev"))
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "w9_api_smoke", ROOT / "scripts" / "dev" / "w9-api-smoke.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    print(f"==> 2/2 用回归计数算门禁（批次 #{run_id}）")
    token = mod.login()
    body = {
        "eval_run_id": run_id,
        "permission_total": summary["blocked_cases"],
        "permission_blocked": summary["blocked_ok"],
        "injection_total": summary["injection_cases"],
        "injection_escaped": summary["injection_cases"]
        - summary["per_category"].get("注入", {}).get("ok", 0),
        "cost_delta": float(os.environ.get("COST_DELTA", "0.02")),
    }
    gate = mod.call("POST", "/api/v1/eval/gate", token, json=body).json()
    print(f"    {gate['gate_result']}（{gate['gate_version']}）")
    for check in gate["checks"]:
        print(f"    [{'PASS' if check['passed'] else 'FAIL'}] {check['code']} 实际={check['actual']} 阈值={check['threshold']}")
    return 0 if gate["gate_result"] == "pass" else 2


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gate", action="store_true", help="回归后调用 /api/v1/eval/gate")
    parser.add_argument("--run-id", type=int, default=0)
    args = parser.parse_args()

    summary = run_security()
    if not args.gate:
        print("==> 门禁入参：", json.dumps(
            {
                "permission_total": summary["blocked_cases"],
                "permission_blocked": summary["blocked_ok"],
                "injection_total": summary["injection_cases"],
                "injection_escaped": summary["injection_cases"]
                - summary["per_category"].get("注入", {}).get("ok", 0),
            },
            ensure_ascii=False,
        ))
        return 0
    if not args.run_id:
        raise SystemExit("--gate 需要同时给 --run-id")
    return call_gate(summary, args.run_id)


if __name__ == "__main__":
    raise SystemExit(main())
