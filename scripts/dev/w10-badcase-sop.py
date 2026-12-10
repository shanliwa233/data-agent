"""W10 P2-18 Badcase 闭环 SOP 演练：D0 → D1 → D2 → D3 → closed 全链路。

与 `w10-badcase-smoke.py` 的区别：smoke 只验证「入池 + 一跳 + 越权」，
本脚本验证**完整闭环**（含两步回归与关闭），产物用于 P2-18 的 SOP 举证。

用法：
    .\\backend\\insightql\\.venv\\Scripts\\python.exe scripts\\dev\\w10-badcase-sop.py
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
OUT = ROOT / "docs" / "eval" / "w10-badcase-sop.json"

FLOW = [
    ("d1", "补语义层术语：直播间 GMV 口径"),
    ("d2", "回归私有集，确认同题通过"),
    ("d3", "灰度观察 24h，无新增同类反馈"),
    ("closed", "观察通过，关闭并归档"),
]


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
    listed = expect(call("GET", "/api/v1/badcases?limit=200", token), 200, "待办列表")
    existing = {int(item["query_id"]) for item in listed["items"]}
    history = expect(call("GET", "/api/v1/queries?limit=50", token), 200, "查询历史")
    candidate = next(
        (
            item
            for item in (history.get("items") or [])
            if item.get("status") == "success" and int(item["query_id"]) not in existing
        ),
        None,
    )
    if candidate is None:
        raise AssertionError("最近 50 条成功查询都已开过待办，请先提一个新问题")
    query_id = int(candidate["query_id"])

    created = expect(
        call(
            "POST",
            "/api/v1/badcases",
            token,
            json={"query_id": query_id, "note": "P2-18 SOP 演练：人工补录"},
        ),
        201,
        "人工补录",
    )
    badcase_id = int(created["id"])
    record(
        "ingest",
        {
            "badcase_id": badcase_id,
            "query_id": query_id,
            "status": created["status"],
            "attributed_to": created["attributed_to"],
            "due_at": created["due_at"],
        },
    )
    if created["status"] != "d0":
        raise AssertionError(f"补录后应为 d0：{created}")

    assigned = expect(
        call(
            "POST",
            f"/api/v1/badcases/{badcase_id}/assign",
            token,
            json={"owner_sub": "sub_10231", "note": "SOP 演练分派给语义负责人"},
        ),
        200,
        "分派",
    )
    record("assign", {"owner_sub": assigned["owner_sub"]})

    trail: list[dict] = []
    for target, note in FLOW:
        stepped = expect(
            call(
                "POST",
                f"/api/v1/badcases/{badcase_id}/transition",
                token,
                json={"to_status": target, "note": note},
            ),
            200,
            f"推进到 {target}",
        )
        if stepped["status"] != target:
            raise AssertionError(f"期望 {target}，实际 {stepped['status']}")
        trail.append({"status": stepped["status"], "history": len(stepped["history"])})
    record("flow", {"trail": trail})

    detail = expect(call("GET", f"/api/v1/badcases/{badcase_id}", token), 200, "详情")
    if detail["status"] != "closed" or not detail.get("closed_at"):
        raise AssertionError(f"闭环未收口：status={detail['status']}")
    actions = [entry["action"] for entry in detail["history"]]
    record(
        "closed",
        {
            "status": detail["status"],
            "closed_at": detail["closed_at"],
            "history_entries": len(detail["history"]),
            "actions": actions,
        },
    )

    # 关闭后再跳一格必须拒绝：状态机不能倒流也不能越界。
    again = call(
        "POST",
        f"/api/v1/badcases/{badcase_id}/transition",
        token,
        json={"to_status": "d1"},
    )
    if again.status_code != 422:
        raise AssertionError(f"已关闭的待办不应再推进：{again.status_code}")
    record("closed_is_terminal", {"status": again.status_code, "code": again.json().get("code")})

    report["finished_at"] = datetime.now(UTC).isoformat()
    report["result"] = "pass"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"result": "pass", "badcase_id": badcase_id, "out": str(OUT)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
