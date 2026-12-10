"""灰度分桶与版本选择（P2-05）：`sub` 哈希稳定命中，同一用户不来回切版本。

分桶口径：``sha256(salt + ":" + sub)`` 前 8 位十六进制转整数，对 100 取模。
同一 `sub` + 同一 salt 的桶位永不变化，因此 5% 的用户始终是同一批；
灰度比例只决定「桶位 < 比例」的判定线，不需要重算用户分组。
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Final

#: 允许的灰度档位；页面只给这四档，避免出现 7% 这种无法解释的比例。
CANARY_STEPS: Final[tuple[int, ...]] = (5, 20, 50, 100)


def bucket_of(sub: str, salt: str = "prompt") -> int:
    digest = hashlib.sha256(f"{salt}:{sub}".encode()).hexdigest()
    return int(digest[:8], 16) % 100


def in_canary(sub: str, percent: int, salt: str = "prompt") -> bool:
    """比例 0 一律不进灰度；>=100 全量命中。"""
    if percent <= 0:
        return False
    if percent >= 100:
        return True
    return bucket_of(sub, salt) < percent


def pick_version(
    versions: Sequence[dict[str, object]], sub: str | None, salt: str = "prompt"
) -> dict[str, object] | None:
    """在线上版本与灰度版本之间选一个。

    `versions` 需含 `version`、`status`、`canary_percent`；优先命中灰度版本，
    否则回退 `published`；都没有返回 None（由服务层回退内置模板）。
    """
    published = next(
        (v for v in versions if str(v.get("status")) == "published"), None
    )
    if sub:
        canaries = sorted(
            (v for v in versions if str(v.get("status")) == "canary"),
            key=lambda v: int(v.get("version") or 0),
            reverse=True,
        )
        for version in canaries:
            percent = int(version.get("canary_percent") or 0)
            if in_canary(sub, percent, salt):
                return version
    return published
