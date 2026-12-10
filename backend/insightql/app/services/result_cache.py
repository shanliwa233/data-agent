"""结果缓存（P2-24）：只缓存「同一条 SQL + 同一份权限快照」的重复查询。

三个约束，缺一条都不能缓存：

1. 键必须含 `policy_hash`：权限收紧后不能命中旧结果的缓存；
2. 只缓存 Guard 通过并真正执行过的结果，未执行/被拦截的不入缓存；
3. 命中必须在响应里标 `cache_hit=true`，让用户知道「这是 5 分钟内的旧数据」，
   不把缓存伪装成实时。

单实例用进程内 LRU 足够（与 `authz.py` 的缓存口径一致）；多实例部署时换 Redis，
键格式不变。TTL 固定 5 分钟：再长就会让「刚改的数据看不见」变成投诉。
"""

from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import replace

from app.services.executor import ExecResult

DEFAULT_TTL_SECONDS = 300
#: 单条结果最多缓存多少行：再大就不是「重复查询」，而是搬结果集进内存
MAX_ROWS = 5000


class ResultCache:
    def __init__(self, ttl_seconds: int = DEFAULT_TTL_SECONDS, max_entries: int = 128) -> None:
        self._ttl = max(1, ttl_seconds)
        self._max_entries = max(1, max_entries)
        self._items: OrderedDict[str, tuple[float, ExecResult]] = OrderedDict()

    @staticmethod
    def key(datasource_code: str | None, sql_fingerprint: str, policy_hash: str | None) -> str:
        """键只由「数据源 + SQL 指纹 + 策略指纹」组成：不含 sub，避免把缓存做成越权通道。

        行级过滤已经写进 SQL 文本，指纹变化即代表过滤条件变化；权限收紧时
        `policy_hash` 变，旧键自然失效，不需要主动清理。
        """
        return f"{datasource_code or '-'}:{sql_fingerprint}:{policy_hash or '-'}"

    def get(self, key: str) -> ExecResult | None:
        item = self._items.get(key)
        if item is None:
            return None
        expires_at, result = item
        if expires_at <= time.monotonic():
            self._items.pop(key, None)
            return None
        self._items.move_to_end(key)
        # 复制一份：调用方会补 bullets / chart，不能改到缓存里的原始行
        return replace(result, rows=[list(row) for row in result.rows])

    def put(self, key: str, result: ExecResult) -> None:
        if result.row_count > MAX_ROWS:
            return
        self._items[key] = (time.monotonic() + self._ttl, replace(result))
        self._items.move_to_end(key)
        while len(self._items) > self._max_entries:
            self._items.popitem(last=False)

    def clear(self) -> None:
        self._items.clear()

    def __len__(self) -> int:
        return len(self._items)