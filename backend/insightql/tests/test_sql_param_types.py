"""SQL 绑定参数的类型约束：可空参数必须显式 CAST。

PG 对 `(:p IS NULL OR col = :p)` 这种写法无法推断 `$1` 的类型——`IS NULL`
本身不提供类型信息，asyncpg 在 prepare 阶段直接抛
`could not determine data type of parameter $1`，被统一异常处理器收敛成 503。
正确写法是 `CAST(:p AS <类型>) IS NULL`（见 `repositories/eval.py` 的基线查询）。
"""

from __future__ import annotations

import re
from pathlib import Path

_APP_ROOT = Path(__file__).resolve().parents[1] / "app"
#: 匹配 `:param IS NULL`；前面 24 个字符里必须有 `cast(` 才算已定型
_NULLABLE_BIND = re.compile(r":(?P<name>\w+)\s+IS NULL")
_CAST_LOOKBEHIND = 24


def test_nullable_bind_params_carry_explicit_cast() -> None:
    offenders: list[str] = []
    for path in _APP_ROOT.rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        for match in _NULLABLE_BIND.finditer(source):
            prefix = source[max(0, match.start() - _CAST_LOOKBEHIND) : match.start()].lower()
            if "cast(" in prefix:
                continue
            line_no = source.count("\n", 0, match.start()) + 1
            offenders.append(
                f"{path.relative_to(_APP_ROOT)}:{line_no} "
                f"`:{match.group('name')} IS NULL` 缺 CAST，PG 无法推断参数类型"
            )
    assert not offenders, "\n".join(offenders)