"""W10 P2-11 Badcase 待办池联调：真实登录 → 点踩自动入池 → 分派 → 阶段推进 → 越权与跳步拦截。

用法（需 8080 与 8081 已启动）：
    .\\backend\\insightql\\.venv\\Scripts\\python.exe scripts\\dev\\w10-badcase-smoke.py

结果落 `docs/eval/w10-badcase-smoke.json`，可直接作为 W10 评审留痕。
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
API = "http://localhost:8080"
OUT = ROOT / "docs" / "eval" / "w10-badcase-smoke.json"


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
        timeout=30.0,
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
    existing = {
        int(item["query_id"])
        for item in expect(call("GET", "/api/v1/badcases?limit=200", token), 200, "待办列表")[
            "items"
        ]
    }
    queries = expect(call("GET", "/api/v1/queries?limit=20", token), 200, "查询历史")
    items = [
        item for item in (queries.get("items") or []) if int(item["query_id"]) not in existing
    ]
    if not items:
        raise AssertionError("最近 20 条提问都已开过待办，请先提一个新问题再跑联调")
    query_id = int(items[0]["query_id"])
    record("pick_query", {"query_id": query_id, "status": items[0].get("status")})

    expect(
        call(
            "POST",
            "/api/v1/feedback",
            token,
            json={"query_id": query_id, "type": "useless", "reason_code": "WRONG_METRIC"},
        ),
        201,
        "点踩入库",
    )

    listed = expect(call("GET", f"/api/v1/badcases?keyword=&limit=50", token), 200, "待办列表")
    target = next((item for item in listed["items"] if item["query_id"] == query_id), None)
    if target is None:
        raise AssertionError("点踩后没有自动入池")
    badcase_id = int(target["id"])
    record(
        "auto_ingest",
        {
            "badcase_id": badcase_id,
            "source": target["source"],
            "status": target["status"],
            "attributed_to": target["attributed_to"],
            "attribution_rule": target["attribution_rule"],
        },
    )
    if target["source"] != "feedback" or target["status"] != "d0":
        raise AssertionError(f"入池字段不符：{target}")

    stats = expect(call("GET", "/api/v1/badcases/stats", token), 200, "概览")
    record("stats_before", stats)

    assigned = expect(
        call(
            "POST",
            f"/api/v1/badcases/{badcase_id}/assign",
            token,
            json={"owner_sub": "sub_10231", "note": "W10 联调分派"},
        ),
        200,
        "分派",
    )
    if assigned["owner_sub"] != "sub_10231":
        raise AssertionError("分派未生效")

    stepped = expect(
        call(
            "POST",
            f"/api/v1/badcases/{badcase_id}/transition",
            token,
            json={"to_status": "d1", "note": "补口径"},
        ),
        200,
        "D0→D1",
    )
    if stepped["status"] != "d1" or len(stepped["history"]) < 3:
        raise AssertionError(f"状态轨迹不完整：{stepped}")
    record("advance", {"status": stepped["status"], "history": len(stepped["history"])})

    skip = call(
        "POST",
        f"/api/v1/badcases/{badcase_id}/transition",
        token,
        json={"to_status": "d3"},
    )
    if skip.status_code != 422:
        raise AssertionError(f"跳步未被拦截：{skip.status_code} {skip.text[:200]}")
    record("skip_rejected", {"status": skip.status_code, "body": skip.json()})

    manual = expect(
        call("POST", "/api/v1/badcases", token, json={"query_id": query_id, "note": "重复补录"}),
        201,
        "重复补录",
    )
    if int(manual["id"]) != badcase_id:
        raise AssertionError("同题补录未复用已有待办")
    record("duplicate_manual_reuses", {"badcase_id": manual["id"], "status": manual["status"]})

    detail = expect(call("GET", f"/api/v1/badcases/{badcase_id}", token), 200, "详情")
    record(
        "detail",
        {
            "has_sql": bool(detail.get("sql_text")),
            "trace_id": detail.get("trace_id"),
            "duration_ms": detail.get("duration_ms"),
        },
    )

    w9.USERNAME = "analyst01"
    w9.PASSWORD = "Analyst@12345"
    analyst = w9.login()
    denied = call("GET", "/api/v1/badcases", analyst)
    if denied.status_code != 403:
        raise AssertionError(f"analyst01 不应看到待办池：{denied.status_code}")
    record("analyst_denied", {"status": denied.status_code, "code": denied.json().get("code")})

    report["finished_at"] = datetime.now(UTC).isoformat()
    report["result"] = "pass"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"result": "pass", "badcase_id": badcase_id, "out": str(OUT)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - 联调脚本需要完整报错
        print(f"FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
