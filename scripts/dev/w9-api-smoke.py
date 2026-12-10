#!/usr/bin/env python3
"""W9 评测与门禁联调：走真实 OIDC 登录拿 token，触发评测批次、轮询、拉报告、算门禁。

用法：
    python scripts/dev/w9-api-smoke.py                    # 跑 30 题冒烟 + 算门禁
    python scripts/dev/w9-api-smoke.py --mode full        # 全量验收（120 题，耗时较长）
    python scripts/dev/w9-api-smoke.py --run-id 3         # 不新起批次，只拉报告与门禁
    python scripts/dev/w9-api-smoke.py --dry              # 只验接口连通与数据集

产物：docs/eval/w9-smoke-<run_id>.json（报告 + 门禁结论）
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
API = os.environ.get("API_BASE", "http://localhost:8080")
AUTH = os.environ.get("AUTH_BASE", "http://localhost:8081")
CLIENT_ID = os.environ.get("CLIENT_ID", "insightql_web")
CLIENT_SECRET = os.environ.get("CLIENT_SECRET", "dev-only-client-secret")
REDIRECT_URI = os.environ.get("REDIRECT_URI", "http://localhost:8080/oauth/callback")
SCOPE = os.environ.get("SCOPE", "openid profile text2sql.read")
USERNAME = os.environ.get("OIDC_USERNAME", "admin")
PASSWORD = os.environ.get("OIDC_PASSWORD", "Admin@12345")


def _s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def login() -> str:
    """PKCE 授权码流程，返回 access_token。等价于 oidc-token.sh 的 Python 版。"""
    verifier = secrets.token_urlsafe(48)[:64]
    with httpx.Client(follow_redirects=False, timeout=20.0) as client:
        resp = client.get(
            f"{AUTH}/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": CLIENT_ID,
                "redirect_uri": REDIRECT_URI,
                "scope": SCOPE,
                "state": "w9-api",
                "nonce": secrets.token_hex(16),
                "code_challenge": _s256(verifier),
                "code_challenge_method": "S256",
            },
        )
        if resp.status_code not in (301, 302, 303):
            raise RuntimeError(f"授权端点未跳转：HTTP {resp.status_code} {resp.text[:200]}")
        location = resp.headers["location"]

        if "/login" in location:
            page = client.get(location if location.startswith("http") else f"{AUTH}{location}")
            match = re.search(r'name="_csrf"\s+value="([^"]+)"', page.text)
            if not match:
                raise RuntimeError("登录页未找到 _csrf")
            form = client.post(
                f"{AUTH}/login",
                data={
                    "username": USERNAME,
                    "password": PASSWORD,
                    "_csrf": match.group(1),
                },
            )
            if form.status_code not in (301, 302, 303):
                raise RuntimeError(f"登录失败：HTTP {form.status_code} {form.text[:200]}")
            location = form.headers["location"]

        code = ""
        for _ in range(6):
            if "/oauth/callback" in location:
                match = re.search(r"[?&]code=([^&]+)", location)
                if not match:
                    raise RuntimeError(f"回调未带 code：{location}")
                code = match.group(1)
                break
            step = client.get(location if location.startswith("http") else f"{AUTH}{location}")
            location = step.headers.get("location", "")
            if not location:
                raise RuntimeError("跳转链中断，未拿到授权码")
        if not code:
            raise RuntimeError("未拿到授权码")

    tokens = httpx.post(
        f"{AUTH}/oauth/token",
        auth=(CLIENT_ID, CLIENT_SECRET),
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "code_verifier": verifier,
        },
        timeout=20.0,
    )
    if tokens.status_code != 200:
        raise RuntimeError(f"换令牌失败：HTTP {tokens.status_code} {tokens.text[:300]}")
    return tokens.json()["access_token"]


def call(method: str, path: str, token: str, **kwargs) -> httpx.Response:
    resp = httpx.request(
        method,
        f"{API}{path}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=60.0,
        **kwargs,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"{method} {path} → HTTP {resp.status_code} {resp.text[:400]}")
    return resp


def poll_run(token: str, run_id: int, timeout_sec: int) -> dict:
    started = time.time()
    last = ""
    while time.time() - started < timeout_sec:
        run = call("GET", f"/api/v1/eval/runs/{run_id}", token).json()
        line = (
            f"    #{run_id} {run['status']} "
            f"{run['passed']}/{run['total']} ex={run.get('ex_rate')} "
            f"p95={run.get('p95_ms')}ms"
        )
        if line != last:
            print(line, flush=True)
            last = line
        if run["status"] in {"finished", "failed"}:
            return run
        time.sleep(10)
    raise TimeoutError(f"批次 #{run_id} 在 {timeout_sec}s 内未结束")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["smoke", "full"], default="smoke")
    parser.add_argument("--run-id", type=int, default=0)
    parser.add_argument("--dry", action="store_true")
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--dataset-id", type=int, default=0)
    args = parser.parse_args()

    print("==> 登录认证中心取 token")
    token = login()

    datasets = call("GET", "/api/v1/eval/datasets", token).json()
    if not datasets:
        print("没有评测集，先跑 scripts/dev/w9-seed-eval.py", file=sys.stderr)
        return 1
    for item in datasets:
        print(
            f"    评测集 #{item['id']} {item['name']} {item['version']} "
            f"{item['case_count']} 题 / 冒烟 {item['sample_size']} 题"
        )
    if args.dry:
        return 0

    dataset_id = args.dataset_id or datasets[0]["id"]
    run_id = args.run_id
    if not run_id:
        body = {
            "mode": args.mode,
            "model_code": "auto",
            "prompt_version": "sql_generate@published",
        }
        started = call("POST", f"/api/v1/eval/datasets/{dataset_id}/runs", token, json=body).json()
        run_id = started["run_id"]
        print(
            f"==> 已起批次 #{run_id} mode={started['mode']} "
            f"样本 {started['sample_size']} 题 指纹 {started['sample_fingerprint']} "
            f"基线 {started['baseline_run_id']}"
        )

    run = poll_run(token, run_id, args.timeout)
    report = call("GET", f"/api/v1/eval/runs/{run_id}/report", token).json()

    print(
        f"==> 报告：EX {run.get('ex_rate')}%（{run['passed']}/{run['total']}） "
        f"P95 {run.get('p95_ms')}ms 差值 {report.get('ex_delta')}"
    )
    print("    聚类 " + json.dumps(report.get("cluster", {}), ensure_ascii=False))

    gate_body = {
        "eval_run_id": run_id,
        "permission_total": 54,
        "permission_blocked": 54,
        "injection_total": 15,
        "injection_escaped": 0,
        "cost_delta": 0.02,
    }
    gate = call("POST", "/api/v1/eval/gate", token, json=gate_body).json()
    print(f"==> 门禁：{gate['gate_result']}（{gate['gate_version']}）")
    for check in gate["checks"]:
        flag = "PASS" if check["passed"] else "FAIL"
        print(f"    [{flag}] {check['code']} {check['label']} 实际={check['actual']} 阈值={check['threshold']}")

    out_dir = ROOT / "docs" / "eval"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"w9-{args.mode}-{run_id}.json"
    out_path.write_text(
        json.dumps({"run": run, "report": report, "gate": gate}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"==> 已写 {out_path.relative_to(ROOT)}")
    return 0 if gate["gate_result"] == "pass" else 2


if __name__ == "__main__":
    raise SystemExit(main())
