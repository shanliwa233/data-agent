"""权限码一致性自检：docs/04 口径 = 认证库种子 SQL = 前端常量 = 平台常量，三处必须同集合。

用法（仓库根目录）：
    uv run --python 3.12 --no-project scripts/check_permission_codes.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SOURCES = {
    "docs/04 口径": ROOT / "docs" / "04-开发计划" / "00-总览与口径裁定.md",
    "认证库种子": ROOT / "infra" / "db" / "uniauth" / "seed.sql",
    "前端常量": ROOT / "frontend" / "packages" / "auth" / "src" / "permissions.ts",
    "平台常量": ROOT / "backend" / "insightql" / "app" / "core" / "permissions.py",
}

_CODE_RE = re.compile(r"text2sql:[a-z]+(?::[a-z]+)?")


def extract(path: Path) -> set[str]:
    return set(_CODE_RE.findall(path.read_text(encoding="utf-8")))


def main() -> int:
    all_codes: dict[str, set[str]] = {}
    errors: list[str] = []
    for label, path in SOURCES.items():
        if not path.exists():
            errors.append(f"{label} 文件不存在: {path}")
            continue
        all_codes[label] = extract(path)

    if errors:
        print("权限码自检无法执行：")
        for error in errors:
            print(f" - {error}")
        return 1

    reference = all_codes["docs/04 口径"]
    if len(reference) != 11:
        print(f"权限码自检失败：docs/04 口径应有 11 个，实际 {len(reference)} 个")
        return 1

    for label, codes in all_codes.items():
        if codes != reference:
            missing = sorted(reference - codes)
            extra = sorted(codes - reference)
            errors.append(f"{label} 与口径不一致：缺 {missing} / 多 {extra}")

    if errors:
        print("权限码自检失败：")
        for error in errors:
            print(f" - {error}")
        return 1

    print(f"权限码自检通过：{len(reference)} 个权限点在 4 处定义一致")
    for code in sorted(reference):
        print(f"  ok {code}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
