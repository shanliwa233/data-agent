"""意图解析与槽位澄清（P0-20）：规则抽取时间 / 维度 / 口径槽位。

时间缺失按 Prompt 的近 7 天兜底，维度缺失按全站/按时间汇总，只有指标口径听不出来才反问，
避免把「昨天全站 GMV」这类完整问题误判成缺维度。
澄清策略（docs/02 §2.3）：最多反问 2 轮；第 3 轮不再追问，直接给候选理解让用户点选。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Final

#: 反问轮次上限；达到上限后不再阻塞，改为给候选。
MAX_CLARIFY_ROUNDS: Final = 2

_TIME_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(r"今天|今日|昨天|昨日|近\s*\d+\s*天|近\s*一周|本周|上周|本月|上月|今年|去年|季度"),
    re.compile(r"\d{4}\s*年|\d{1,2}\s*月|\d{4}-\d{1,2}-\d{1,2}"),
)

_METRIC_TERMS: Final[frozenset[str]] = frozenset(
    {
        "销售额", "gmv", "gpm", "成交额", "订单数", "订单量", "支付订单", "支付人数",
        "观看人数", "观看人次", "在线人数", "峰值", "佣金", "转化率", "客单价",
        "退款", "点赞", "场观", "uv", "pv", "开播", "场次", "时长", "加购",
        "支付件数", "销量", "件数", "粉丝", "互动", "评论", "分享",
    }
)

_DIMENSION_TERMS: Final[frozenset[str]] = frozenset(
    {
        "地区", "省份", "城市", "区域", "主播", "达人", "商品", "品类", "房间",
        "直播间", "日期", "每天", "每日", "星期", "渠道", "品牌", "sku", "类目",
    }
)

_SLOT_LABELS: Final[dict[str, str]] = {
    "time_range": "时间范围",
    "dimension": "统计维度",
    "metric": "指标口径",
}

_CANDIDATE_HINTS: Final[dict[str, str]] = {
    "time_range": "近 7 天",
    "dimension": "按主播汇总",
    "metric": "销售额（GMV）",
}


@dataclass(frozen=True)
class IntentResult:
    """意图判定结果；`missing` 为空表示槽位齐全，可进入召回。"""

    slots: dict[str, str | None]
    missing: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)
    needs_clarify: bool = False

    @property
    def clarify_question(self) -> str:
        if not self.missing:
            return ""
        labels = "、".join(_SLOT_LABELS[slot] for slot in self.missing)
        return f"问题还缺少{labels}，请补充后继续。"


def _detect_time(question: str) -> str | None:
    for pattern in _TIME_PATTERNS:
        match = pattern.search(question)
        if match and match.group(0):
            return match.group(0)
    return None


def _detect_term(question: str, terms: frozenset[str]) -> str | None:
    lowered = question.lower()
    for term in terms:
        if term in lowered:
            return term
    return None


def analyze(question: str, clarify_round: int) -> IntentResult:
    """抽取槽位并判定是否需要澄清。

    `clarify_round` 是本轮之前已经反问过的次数：0 表示首轮。
    达到上限后 `needs_clarify=False`，改由 `candidates` 给出候选理解。
    """
    slots: dict[str, str | None] = {
        "time_range": _detect_time(question),
        "dimension": _detect_term(question, _DIMENSION_TERMS),
        "metric": _detect_term(question, _METRIC_TERMS),
    }
    missing = [slot for slot, value in slots.items() if value is None]

    candidates = [_CANDIDATE_HINTS[slot] for slot in missing]
    if not missing:
        return IntentResult(slots=slots, missing=[], candidates=[], needs_clarify=False)

    # 维度缺失不是歧义：按全站汇总或按时间分组都能给出确定答案；时间缺失由 Prompt 统一按近 7 天兜底。
    # 只有「指标口径」真的听不出来时才值得打断用户。
    blocking = [slot for slot in missing if slot == "metric"]
    if not blocking:
        return IntentResult(slots=slots, missing=missing, candidates=candidates, needs_clarify=False)

    blocking_candidates = [_CANDIDATE_HINTS[slot] for slot in blocking]
    if clarify_round >= MAX_CLARIFY_ROUNDS:
        # 第 3 轮：给候选，不再阻塞反问。
        return IntentResult(
            slots=slots, missing=blocking, candidates=blocking_candidates, needs_clarify=False
        )
    return IntentResult(
        slots=slots, missing=blocking, candidates=blocking_candidates, needs_clarify=True
    )
