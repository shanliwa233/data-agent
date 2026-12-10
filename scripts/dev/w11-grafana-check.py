"""校验三张 Grafana 盘：每个面板的 PromQL 都能执行（无 5xx / error），并记录是否有数据。

直接打 Grafana 的 `/api/ds/query`，等价于浏览器里打开面板看有没有红叉。
"""

from __future__ import annotations

import json
import time

import httpx

GRAFANA = "http://localhost:3010"
AUTH = ("admin", "admin")
DS_UID = "prometheus"

DASHBOARDS = ["t2sql-business", "t2sql-pipeline", "t2sql-security"]


def main() -> int:
    failures: list[str] = []
    report: dict[str, object] = {}
    with httpx.Client(timeout=30.0, auth=AUTH) as client:
        for uid in DASHBOARDS:
            dash = client.get(f"{GRAFANA}/api/dashboards/uid/{uid}").json()["dashboard"]
            panels = dash.get("panels") or []
            rows: list[dict] = []
            for panel in panels:
                if panel.get("type") in {"row", "text"}:
                    continue
                for target in panel.get("targets") or []:
                    expr = target.get("expr")
                    if not expr:
                        continue
                    now_ms = int(time.time() * 1000)
                    payload = {
                        "from": str(now_ms - 3600_000),
                        "to": str(now_ms),
                        "queries": [
                            {
                                "refId": target.get("refId", "A"),
                                "expr": expr,
                                "instant": True,
                                "range": False,
                                "datasource": {"type": "prometheus", "uid": DS_UID},
                            }
                        ],
                    }
                    resp = client.post(f"{GRAFANA}/api/ds/query", json=payload)
                    ok = resp.status_code == 200
                    frames = 0
                    if ok:
                        body = resp.json()
                        results = body.get("results") or {}
                        for item in results.values():
                            if item.get("error"):
                                ok = False
                                break
                            frames += len(item.get("frames") or [])
                    rows.append(
                        {
                            "panel": panel.get("title"),
                            "expr": expr,
                            "status": resp.status_code,
                            "ok": ok,
                            "frames": frames,
                        }
                    )
                    if not ok:
                        failures.append(f"{uid}/{panel.get('title')}: {resp.text[:150]}")
            report[uid] = {"panels": len(panels), "queries": rows}

    out = {
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "ok": not failures,
        "failures": failures,
        "dashboards": report,
    }
    with open("docs/eval/w11-grafana.json", "w", encoding="utf-8") as handle:
        json.dump(out, handle, ensure_ascii=False, indent=2)
    print(json.dumps({"ok": out["ok"], "failures": failures}, ensure_ascii=False))
    for uid, info in report.items():
        empty = [row["expr"] for row in info["queries"] if row["frames"] == 0]
        print(f"{uid}: {info['panels']} panels, {len(info['queries'])} queries, empty={len(empty)}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())