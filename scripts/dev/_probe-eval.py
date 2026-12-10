"""跑一次 smoke 评测批次，用于产出 `t2sql_eval_ex_ratio` 与 P2-24 的 EX 口径。"""

from __future__ import annotations

import importlib.util
import time
from pathlib import Path

import httpx

API = "http://localhost:8080"

path = Path(__file__).with_name("w9-api-smoke.py")
spec = importlib.util.spec_from_file_location("w9_smoke", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

token = module.login()
headers = {"Authorization": f"Bearer {token}"}

datasets = httpx.get(f"{API}/api/v1/eval/datasets", headers=headers, timeout=30.0).json()
print("datasets:", [(item["id"], item["name"], item.get("case_count")) for item in datasets])
dataset_id = datasets[0]["id"]
run = httpx.post(
    f"{API}/api/v1/eval/datasets/{dataset_id}/runs",
    headers=headers,
    json={"mode": "smoke"},
    timeout=30.0,
)
print("start", run.status_code, run.text[:200])
run_id = run.json()["run_id"]
for _ in range(90):
    time.sleep(5)
    detail = httpx.get(f"{API}/api/v1/eval/runs/{run_id}", headers=headers, timeout=30.0).json()
    if detail.get("status") in {"succeeded", "failed", "cancelled"}:
        print(
            "eval",
            detail.get("status"),
            "total", detail.get("total"),
            "passed", detail.get("passed"),
            "ex_rate", detail.get("ex_rate"),
            "p95_ms", detail.get("p95_ms"),
        )
        break
else:
    print("eval still running")