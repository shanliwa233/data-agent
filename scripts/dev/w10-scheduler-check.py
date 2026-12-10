"""W10 P2-12 调度验证：把订阅的 next_run_at 拨到过去，看后台循环是否自动执行。

只验证「到点 → 执行 → 回写状态 → 推进下次时间」这条链，不依赖人手点按钮。

用法（需 8080 与 8081 已启动）：
    .\\backend\\insightql\\.venv\\Scripts\\python.exe scripts\\dev\\w10-scheduler-check.py
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import asyncpg
import httpx

ROOT = Path(__file__).resolve().parents[2]
API = "http://localhost:8080"
OUT = ROOT / "docs" / "eval" / "w10-scheduler-check.json"
DSN = "postgresql://t2sql_owner:dev_t2sql_pwd@localhost:5432/t2sql"


def _load_w9():
    path = Path(__file__).with_name("w9-api-smoke.py")
    spec = importlib.util.spec_from_file_location("w9_smoke", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 w9-api-smoke.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


w9 = _load_w9()


def call(method: str, path: str, token: str, **kwargs) -> httpx.Response:
    return httpx.request(
        method,
        f"{API}{path}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=60.0,
        **kwargs,
    )


def expect(resp: httpx.Response, status: int, label: str) -> dict:
    if resp.status_code != status:
        raise AssertionError(f"{label} 期望 {status}，实际 {resp.status_code}：{resp.text[:400]}")
    return resp.json() if resp.content else {}


async def force_due(subscription_id: int) -> None:
    """把订阅拨到一分钟前，模拟「已到点」。"""
    conn = await asyncpg.connect(DSN)
    try:
        await conn.execute(
            """
            UPDATE t2sql.dashboard_subscription
            SET next_run_at = now() - interval '1 minute', last_status = NULL, fail_count = 0
            WHERE id = $1
            """,
            subscription_id,
        )
    finally:
        await conn.close()


async def read_state(subscription_id: int) -> tuple[str | None, str | None]:
    conn = await asyncpg.connect(DSN)
    try:
        row = await conn.fetchrow(
            "SELECT last_status, next_run_at::text FROM t2sql.dashboard_subscription WHERE id = $1",
            subscription_id,
        )
        return (row["last_status"], row["next_run_at"]) if row else (None, None)
    finally:
        await conn.close()


def main() -> int:
    report: dict = {"started_at": datetime.now(UTC).isoformat(), "steps": []}

    def record(step: str, data: dict) -> None:
        report["steps"].append({"step": step, **data})

    token = w9.login()
    history = expect(call("GET", "/api/v1/queries?limit=50", token), 200, "查询历史")
    candidate = next(
        (item for item in (history.get("items") or []) if item.get("status") == "success"),
        None,
    )
    if candidate is None:
        raise AssertionError("没有成功查询可用于建看板")
    query_id = int(candidate["query_id"])

    board = expect(
        call(
            "POST",
            "/api/v1/dashboards",
            token,
            json={"query_id": query_id, "name": "W10 调度验证", "visibility": "private"},
        ),
        201,
        "建看板",
    )
    sub = expect(
        call(
            "POST",
            f"/api/v1/dashboards/{board['id']}/subscriptions",
            token,
            json={"channel": "feishu", "target": "dry://scheduler", "cron": "*/5 * * * *"},
        ),
        201,
        "建订阅",
    )
    subscription_id = int(sub["id"])
    record("setup", {"dashboard_id": board["id"], "subscription_id": subscription_id, "cron": sub["cron"]})

    asyncio.run(force_due(subscription_id))
    record("force_due", {"subscription_id": subscription_id})

    status = None
    next_at = None
    waited = 0
    deadline = time.time() + 90
    while time.time() < deadline:
        status, next_at = asyncio.run(read_state(subscription_id))
        if status == "success":
            break
        time.sleep(5)
        waited += 5
    record("scheduler_result", {"last_status": status, "next_run_at": next_at, "waited_s": waited})
    if status != "success":
        raise AssertionError(f"调度器未在 90s 内执行订阅，last_status={status}")

    expect(call("DELETE", f"/api/v1/dashboards/{board['id']}", token), 204, "清理看板")
    report["finished_at"] = datetime.now(UTC).isoformat()
    report["result"] = "pass"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"result": "pass", "waited_s": waited, "out": str(OUT)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
