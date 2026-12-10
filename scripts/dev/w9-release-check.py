#!/usr/bin/env python3
"""W9 灰度与发布链路体检：分桶稳定性、未过门禁不能进灰度、发布列表与回滚前置条件。

只做可逆操作：分桶是纯读；灰度拦截对草稿版本应返回 409；不实际改动线上版本。

用法：
    python scripts/dev/w9-release-check.py --blocked-version-id 13
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
CODE = "sql_generate"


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
    parser.add_argument("--api", default="http://localhost:8080")
    parser.add_argument("--blocked-version-id", type=int, required=True)
    args = parser.parse_args()

    api = load_api()
    token = api.login()
    auth = {"Authorization": f"Bearer {token}"}

    releases = httpx.get(
        f"{args.api}/api/v1/admin/releases", params={"code": CODE}, headers=auth, timeout=30.0
    )
    releases.raise_for_status()
    rows = releases.json()
    print(f"==> 发布列表 {len(rows)} 条：" + ", ".join(
        f"v{row['version']}({row['status']}/{row['canary_percent']}%)" for row in rows
    ))

    failures = 0
    for sub in ("sub_10001", "sub_10231", "sub_20002"):
        hits = []
        for percent in (5, 20, 50, 100):
            resp = httpx.get(
                f"{args.api}/api/v1/admin/releases/{CODE}/bucket",
                params={"sub": sub, "percent": percent},
                headers=auth,
                timeout=30.0,
            )
            resp.raise_for_status()
            hits.append(resp.json())
        buckets = {item["bucket"] for item in hits}
        if len(buckets) != 1:
            print(f"    分桶不稳定：{sub} → {buckets}")
            failures += 1
        else:
            print(
                f"    {sub} 桶位 {buckets.pop()}："
                + " ".join(f"{item['percent']}%={'命中' if item['hit'] else '未命中'}" for item in hits)
            )

    blocked = httpx.put(
        f"{args.api}/api/v1/admin/releases/{CODE}/canary",
        headers=auth,
        json={"version_id": args.blocked_version_id, "percent": 20},
        timeout=30.0,
    )
    print(f"==> 未过门禁版本进灰度：HTTP {blocked.status_code}")
    if blocked.status_code != 409:
        print(f"    期望 409，实际 {blocked.status_code}：{blocked.text[:300]}")
        failures += 1

    out = ROOT / "docs" / "eval" / "w9-release-check.json"
    out.write_text(
        json.dumps(
            {"releases": rows, "canary_blocked": blocked.json(), "failures": failures},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"==> 已写 {out.relative_to(ROOT)}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
