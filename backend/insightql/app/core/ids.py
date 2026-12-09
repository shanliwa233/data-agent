"""稳定标识生成：审计事件用 UUIDv7（时间有序，便于分区与幂等）。"""

from __future__ import annotations

import secrets
import time
import uuid


def new_event_id() -> str:
    """生成 UUIDv7：48 位毫秒时间戳 + 版本位 + 随机位，返回标准 UUID 字符串。"""
    millis = int(time.time() * 1000) & ((1 << 48) - 1)
    rand_a = secrets.randbits(12)
    rand_b = secrets.randbits(62)
    value = millis << 80
    value |= 0x7 << 76
    value |= rand_a << 64
    value |= 0b10 << 62
    value |= rand_b
    return str(uuid.UUID(int=value))
