"""造一次真实的越权拒绝：analyst 策略 deny live_dw.dim_user.city_level。

用途：让 `t2sql_authz_deny_total` 有真实 series（不是手工 set，而是走完整的
authz → guard → deny 链路），并顺带验证审计里出现 `data.query denied`。

用法：
    $env:OIDC_USERNAME="analyst01"; $env:OIDC_PASSWORD="..."; python scripts/dev/_probe-deny.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import time
from pathlib import Path

import httpx

API = "http://localhost:8080"
QUESTION = os.environ.get("PROBE_QUESTION", "华东各城市等级的主播数量分别是多少")

path = Path(__file__).with_name("w9-api-smoke.py")
spec = importlib.util.spec_from_file_location("w9_smoke", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

username = os.environ.get("OIDC_USERNAME", "analyst01")
module.USERNAME = username
module.PASSWORD = os.environ.get("OIDC_PASSWORD", "Admin@12345")
token = module.login()
print("token ok, user", username)

with httpx.Client(base_url=API, timeout=30.0) as client:
    resp = client.post(
        "/api/v1/ask",
        headers={"Authorization": f"Bearer {token}"},
        json={"question": QUESTION, "datasource": "live_dw"},
    )
    print("ask", resp.status_code, resp.text[:200])
    if resp.status_code != 202:
        raise SystemExit(1)
    query_id = resp.json()["query_id"]

events: list[str] = []
terminal: dict = {}
with httpx.stream(
    "GET",
    f"{API}{resp.json().get('stream_url')}",
    headers={"Authorization": f"Bearer {token}"},
    timeout=240.0,
) as stream:
    event_name = ""
    for line in stream.iter_lines():
        if line.startswith("event:"):
            event_name = line.split(":", 1)[1].strip()
            continue
        if not line.startswith("data:"):
            continue
        payload = json.loads(line.split(":", 1)[1].strip() or "{}")
        events.append(event_name)
        if event_name in {"done", "error", "denied"}:
            terminal = {"event": event_name, "payload": payload}
            break

print("events:", events)
print("terminal:", json.dumps(terminal, ensure_ascii=False)[:400])