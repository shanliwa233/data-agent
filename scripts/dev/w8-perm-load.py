"""P1-30 权限链路压测：策略变更生效时延 + 认证中心不可用降级。

两段验证都跑在 `AuthzClient` 真实代码上（不是复制逻辑）：

1. 策略变更：模拟认证中心返回的 `row_filter` 每次变化，调用 `invalidate()`（与
   `/webhooks` 收到 `policy.changed` 后执行的是同一个方法），下一次取数必须是新条件。
   跑 `--rounds` 轮（默认 200），统计生效时延。
2. 上游不可用：未过期缓存继续服务；缓存过期后上游仍不可用必须 503，绝不降级成无过滤。

输出 `docs/eval/w8-perm-load.json`，任一轮不符合预期即退出码 1。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "insightql"))

from app.clients.authz import AuthzClient  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.core.errors import ApiError  # noqa: E402


class Upstream:
    """可变的上游：每个请求返回当前 row_filter。"""

    def __init__(self) -> None:
        self.version = 0
        self.down = False
        self.calls = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.down:
            raise httpx.ConnectError("upstream down", request=request)
        version = self.version
        return httpx.Response(
            200,
            json={
                "tables": ["dws_order"],
                "row_filter": f"region = 'v{version}'",
                "deny_columns": ["buyer_phone"],
                "mask_columns": {},
                "policy_hash": f"hash{version:04d}"[:8],
                "expires_in": 60,
            },
        )


async def main(rounds: int, ttl: int) -> int:
    upstream = Upstream()
    client = AuthzClient(
        Settings(authz_api="http://stub/api/v1", authz_cache_ttl=ttl),
        transport=httpx.MockTransport(upstream.handler),
    )

    # 1) 策略变更 200 轮：改条件 -> 失效 -> 下一次必须命中新条件
    latencies: list[float] = []
    misses = 0
    for index in range(rounds):
        await client.data_scope("sub_10002", "live_dw", token="t")
        upstream.version = index + 1
        started = time.perf_counter()
        cleared = client.invalidate("text2sql")
        scope = await client.data_scope("sub_10002", "live_dw", token="t")
        latencies.append((time.perf_counter() - started) * 1000)
        if cleared != 1 or scope.row_filter != f"region = 'v{index + 1}'":
            misses += 1

    # 2) 上游不可用：未过期缓存可用，过期后必须 503
    upstream.version = rounds + 1
    fresh = await client.data_scope("sub_10002", "live_dw", token="t")
    upstream.down = True
    cached_ok = False
    expired_denied = False
    try:
        cached = await client.data_scope("sub_10002", "live_dw", token="t")
        cached_ok = cached.policy_hash == fresh.policy_hash
    except ApiError:
        cached_ok = False

    # 直接把缓存条目的过期时间推到过去，模拟 TTL 到期
    for entry in client._cache.store.values():  # noqa: SLF001 - 压测脚本需要构造过期态
        entry.expires_at = 0.0
    try:
        await client.data_scope("sub_10002", "live_dw", token="t")
    except ApiError as exc:
        expired_denied = exc.status_code == 503
    await client.aclose()

    report = {
        "rounds": rounds,
        "ttl_seconds": ttl,
        "policy_change": {
            "rounds": rounds,
            "unexpected": misses,
            "pass_rate": round((rounds - misses) / rounds, 4),
            "latency_ms": {
                "p50": round(statistics.median(latencies), 3),
                "p95": round(sorted(latencies)[max(0, int(rounds * 0.95) - 1)], 3),
                "max": round(max(latencies), 3),
            },
            "within_60s": misses == 0,
        },
        "upstream_down": {
            "cached_served": cached_ok,
            "expired_denied_503": expired_denied,
        },
        "passed": misses == 0 and cached_ok and expired_denied,
    }
    out = ROOT / "docs" / "eval" / "w8-perm-load.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"报告：{out}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=200)
    parser.add_argument("--ttl", type=int, default=60)
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.rounds, args.ttl)))