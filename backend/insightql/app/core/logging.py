"""统一日志：JSON 单行 + 脱敏过滤（红线 5.3 / 红线 11）。

- 固定字段：`ts`、`level`、`service`、`trace_id`、`sub`、`event`、`duration_ms`、`error_code`；
- 输出前做正则脱敏：手机号、身份证、邮箱、Bearer 令牌、`password=` / `secret=` 等键值；
- 不记录结果集、SQL 参数与 Authorization 头：这属于调用方责任，过滤器只兜最后一层。
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

_SERVICE = "insightql"

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1***"),
    (re.compile(r"\b1[3-9]\d{9}\b"), "1**********"),
    (re.compile(r"\b\d{17}[\dXx]\b"), "******************"),
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), "***@***"),
    (
        re.compile(r"(?i)\b(password|passwd|secret|token|authorization)\b\s*[=:]\s*\S+"),
        r"\1=***",
    ),
)

_EXTRA_FIELDS = ("trace_id", "sub", "event", "duration_ms", "error_code")


def scrub(text: str) -> str:
    """对单条日志文本做脱敏；找不到模式就原样返回，保证幂等。"""
    cleaned = text
    for pattern, replacement in _PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


class ScrubFilter(logging.Filter):
    """在格式化前把消息与参数里的敏感串替换掉。"""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = scrub(record.getMessage())
            record.args = ()
        except Exception:  # noqa: BLE001 - 日志过滤器不能把业务打挂
            return True
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "service": _SERVICE,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in _EXTRA_FIELDS:
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload["exc"] = scrub(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(level: int = logging.INFO) -> None:
    """幂等：只加一个 JSON handler，避免 uvicorn 与业务日志重复输出两遍。"""
    root = logging.getLogger()
    if any(getattr(handler, "_insightql_json", False) for handler in root.handlers):
        return
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    handler.addFilter(ScrubFilter())
    handler._insightql_json = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    if root.level > level or root.level == logging.WARNING:
        root.setLevel(level)
