"""SQL 指纹：去字面量、去空白、小写归一后取 sha256 前 32 位。

全仓库只允许这一份实现（AGENTS §8）：`query_log.sql_fingerprint` 与审计
`data.query.sql_fingerprint` 共用，保证同类问题可聚合，且不把完整 SQL 写进审计库。
"""

from __future__ import annotations

import hashlib
import re

# 字符串字面量：单引号（含转义）/ 双引号；数值：整数、小数、科学计数。
_STRING_RE = re.compile(r"'(?:''|[^'])*'|\"(?:\\\"|[^\"])*\"")
_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b")
_COMMENT_RE = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)
_WHITESPACE_RE = re.compile(r"\s+")


def normalize_sql(sql: str) -> str:
    """归一化：去注释 → 字面量替换为 `?` → 去空白 → 小写。

    去空白而非压成单空格，避免 `a, b` 与 `a,b`、`c = 1` 与 `c=1` 指纹分叉。
    """
    without_comments = _COMMENT_RE.sub(" ", sql)
    without_strings = _STRING_RE.sub("?", without_comments)
    without_numbers = _NUMBER_RE.sub("?", without_strings)
    collapsed = _WHITESPACE_RE.sub("", without_numbers)
    return collapsed.lower()


def sql_fingerprint(sql: str) -> str:
    """返回 32 位十六进制指纹；空串也稳定出值，便于回填。"""
    normalized = normalize_sql(sql)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]
