"""结果洞察（W3）：规则生成不超过 3 条事实结论；图表与 LLM 摘要属 P1。

洞察失败不影响表格返回（docs/02 §1.4 ⑦）：编排器单独兜底，结果表照常下发。
"""

from __future__ import annotations

from typing import Any, Final

MAX_BULLETS: Final = 3


def summarize(columns: list[str], rows: list[list[Any]]) -> list[str]:
    """按结果集规模与首行给中性结论，不推测原因、不暴露单元格明细外的信息。"""
    if not rows:
        return ["结果集为空，可放宽时间范围或调整口径后重试。"]

    bullets: list[str] = [f"本次返回 {len(rows)} 行，{len(columns)} 个字段。"]
    if columns:
        bullets.append(f"字段：{', '.join(columns[:6])}")
    if len(rows) > 1:
        bullets.append("可在结果表中逐行查看明细，需要时再按维度下钻。")
    return bullets[:MAX_BULLETS]
