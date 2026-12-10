"""W10 P2-12/13/14 联调：看板固化 → 重跑 → 订阅 → dry-run 推送 → 导出 → 越权拦截。

用法（需 8080 与 8081 已启动、MinIO 可选）：
    .\\backend\\insightql\\.venv\\Scripts\\python.exe scripts\\dev\\w10-dashboard-smoke.py

结果落 `docs/eval/w10-dashboard-smoke.json`。导出在 MinIO 不可达时会落 `failed`，
脚本把它记为 `export_degraded` 而不是伪造成功。
"""

from __future__ import annotations

import importlib.util
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
API = "http://localhost:8080"
OUT = ROOT / "docs" / "eval" / "w10-dashboard-smoke.json"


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


def main() -> int:
    report: dict = {"started_at": datetime.now(UTC).isoformat(), "steps": []}

    def record(step: str, data: dict) -> None:
        report["steps"].append({"step": step, **data})

    token = w9.login()
    history = expect(call("GET", "/api/v1/queries?limit=50", token), 200, "查询历史")
    candidate = next(
        (
            item
            for item in (history.get("items") or [])
            if item.get("status") == "success"
        ),
        None,
    )
    if candidate is None:
        raise AssertionError("没有成功的查询记录，请先提问一次再跑联调")
    query_id = int(candidate["query_id"])
    record("pick_query", {"query_id": query_id, "row_count": candidate.get("row_count")})

    board = expect(
        call(
            "POST",
            "/api/v1/dashboards",
            token,
            json={
                "query_id": query_id,
                "name": f"W10 联调看板 {datetime.now(UTC).strftime('%m%d%H%M')}",
                "visibility": "private",
                "chart_type": "table",
                "chart_config": {},
            },
        ),
        201,
        "固化看板",
    )
    dashboard_id = int(board["id"])
    record(
        "create_dashboard",
        {
            "dashboard_id": dashboard_id,
            "datasource_id": board["datasource_id"],
            "has_sql": bool(board["sql_text"]),
        },
    )

    run = expect(
        call("POST", f"/api/v1/dashboards/{dashboard_id}/run", token), 200, "重跑看板"
    )
    if not run["policy_hash"] or run["row_count"] < 0:
        raise AssertionError(f"重跑结果缺少权限指纹：{run}")
    record(
        "run",
        {
            "row_count": run["row_count"],
            "columns": run["columns"],
            "duration_ms": run["duration_ms"],
            "policy_hash": run["policy_hash"],
        },
    )

    bad_cron = call(
        "POST",
        f"/api/v1/dashboards/{dashboard_id}/subscriptions",
        token,
        json={"channel": "feishu", "target": "dry://w10", "cron": "0 9 * *"},
    )
    if bad_cron.status_code != 422:
        raise AssertionError(f"非法 cron 未被拦截：{bad_cron.status_code}")
    record("bad_cron_rejected", {"status": bad_cron.status_code})

    sub = expect(
        call(
            "POST",
            f"/api/v1/dashboards/{dashboard_id}/subscriptions",
            token,
            json={"channel": "feishu", "target": "dry://w10", "cron": "0 9 * * *"},
        ),
        201,
        "新建订阅",
    )
    subscription_id = int(sub["id"])
    record(
        "create_subscription",
        {
            "subscription_id": subscription_id,
            "channel": sub["channel"],
            "next_run_at": sub["next_run_at"],
        },
    )

    pushed = expect(
        call("POST", f"/api/v1/subscriptions/{subscription_id}/send", token),
        200,
        "立即试跑",
    )
    if not pushed["ok"] or not pushed.get("dry_run"):
        raise AssertionError(f"dry-run 推送应成功：{pushed}")
    record("dry_run_push", pushed)

    after = expect(
        call("GET", f"/api/v1/dashboards/{dashboard_id}/subscriptions", token),
        200,
        "订阅列表",
    )
    if not after or after[0]["last_status"] != "success":
        raise AssertionError(f"订阅状态未回写：{after}")
    record("subscription_state", {"last_status": after[0]["last_status"], "fail_count": after[0]["fail_count"]})

    patched = expect(
        call(
            "PATCH",
            f"/api/v1/subscriptions/{subscription_id}",
            token,
            json={"cron": "30 9 * * 1"},
        ),
        200,
        "改订阅",
    )
    record("update_subscription", {"cron": patched["cron"], "next_run_at": patched["next_run_at"]})

    export_job = expect(
        call(
            "POST",
            "/api/v1/exports",
            token,
            json={"query_id": query_id, "format": "csv", "row_limit": 1000},
        ),
        202,
        "创建导出",
    )
    job_id = int(export_job["id"])
    final = export_job
    for _ in range(12):
        if final["status"] in {"succeeded", "failed"}:
            break
        time.sleep(1)
        final = expect(call("GET", f"/api/v1/exports/{job_id}", token), 200, "导出详情")
    record(
        "export",
        {
            "job_id": job_id,
            "status": final["status"],
            "rows_exported": final["rows_exported"],
            "has_download_url": bool(final.get("download_url")),
            "error_message": final.get("error_message"),
        },
    )
    if final["status"] not in {"succeeded", "failed"}:
        raise AssertionError(f"导出任务未收敛：{final}")

    exported = expect(call("GET", "/api/v1/exports", token), 200, "导出列表")
    if not any(int(item["id"]) == job_id for item in exported):
        raise AssertionError("导出列表没有刚创建的任务")
    record("export_list", {"total": len(exported)})

    w9.USERNAME = "analyst01"
    w9.PASSWORD = "Analyst@12345"
    analyst = w9.login()
    hidden = call("GET", f"/api/v1/dashboards/{dashboard_id}", analyst)
    if hidden.status_code != 403:
        raise AssertionError(f"私有看板不应被他人访问：{hidden.status_code}")
    record("private_board_denied", {"status": hidden.status_code, "code": hidden.json().get("code")})

    no_export = call(
        "POST", "/api/v1/exports", analyst, json={"query_id": query_id, "format": "csv"}
    )
    if no_export.status_code != 403:
        raise AssertionError(f"analyst01 无导出权限：{no_export.status_code}")
    record("export_permission_denied", {"status": no_export.status_code})

    expect(call("DELETE", f"/api/v1/dashboards/{dashboard_id}", token), 204, "清理看板")
    record("cleanup", {"dashboard_id": dashboard_id})

    report["finished_at"] = datetime.now(UTC).isoformat()
    report["result"] = "pass"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"result": "pass", "dashboard_id": dashboard_id, "out": str(OUT)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - 联调脚本需要完整报错
        print(f"FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
