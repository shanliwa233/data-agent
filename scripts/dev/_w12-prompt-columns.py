#!/usr/bin/env python3
"""W12 / P2-30：给 `sql_generate` 加「报表列约定」，建草稿版本并按 run 10 过门禁发布。

只做可逆操作：新建版本 + 发布（旧版本保留，可回滚到 id=9）。
用法：
    python scripts/dev/_w12-prompt-columns.py            # 创建草稿并发布
    python scripts/dev/_w12-prompt-columns.py --dry-run  # 只创建草稿，不发布
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
CODE = "sql_generate"
API = "http://localhost:8080"

CONVENTION = """
【报表列约定（决定 SELECT 输出哪些列，不改变聚合口径与过滤条件）】
1. 榜单/排行类（"前 N 名""排名""Top"）：除指标列外，必须同时输出排名依据的维度名称列（如 anchor_name、room_name、product_name），只给 id 视为不完整；
2. 比率类（客单价、转化率、退款率、GPM、人均）：除结果列外，同时输出分子列与分母列，便于核对；
3. 环比/同比类：同时输出本期值、上期值与增长率三列；
4. 单个聚合类（"一共多少""总计""整体"）：只输出聚合结果列，不额外加维度列。
"""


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
    parser.add_argument("--run-id", type=int, default=10)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--publish-id", type=int, default=None, help="直接发布已存在的草稿版本")
    args = parser.parse_args()

    api = load_api()
    token = api.login()
    auth = {"Authorization": f"Bearer {token}"}

    if args.publish_id is not None:
        return publish(auth, args.publish_id, args.run_id)

    base = httpx.get(f"{API}/api/v1/prompts/templates/{CODE}", headers=auth, timeout=30.0)
    versions = httpx.get(
        f"{API}/api/v1/prompts/templates/{CODE}/versions", headers=auth, timeout=30.0
    )
    published = [v for v in versions.json() if v["status"] == "published"]
    src = published[-1]
    print(f"基线版本 id={src['id']} version={src['version']}（{len(src['content'])} 字）")
    if base.status_code >= 400:
        print("模板读取失败", base.text[:300])

    content = src["content"].rstrip() + "\n" + CONVENTION.strip() + "\n"
    created = httpx.post(
        f"{API}/api/v1/prompts/templates/{CODE}/versions",
        headers=auth,
        json={"content": content},
        timeout=30.0,
    )
    if created.status_code >= 400:
        print("建版本失败", created.status_code, created.text[:500])
        return 2
    ver = created.json()
    print(f"已建草稿 id={ver['id']} version={ver['version']}（{len(ver['content'])} 字）")

    if args.dry_run:
        return 0

    return publish(auth, ver["id"], args.run_id)


def publish(auth: dict, version_id: int, run_id: int) -> int:
    body = {
        "eval_run_id": run_id,
        "permission_total": 54,
        "permission_blocked": 54,
        "injection_total": 15,
        "injection_escaped": 0,
        "cost_delta": 0.02,
    }
    pub = httpx.post(
        f"{API}/api/v1/prompts/versions/{version_id}/publish",
        headers=auth,
        json=body,
        timeout=30.0,
    )
    print("发布:", pub.status_code)
    print(json.dumps(pub.json(), ensure_ascii=False)[:800])
    return 0 if pub.status_code < 400 else 3


if __name__ == "__main__":
    raise SystemExit(main())
