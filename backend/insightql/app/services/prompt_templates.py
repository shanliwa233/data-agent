"""6 个模板的内置兜底正文（docs/02 §6.1）。

线上以 `prompt_version` 已发布版本为准；DB 无已发布版本时回退到这里，
保证流水线在模板库尚未灌数据时也能跑通。正文只能引用 8 个白名单变量。
"""

from __future__ import annotations

from app.services.prompt_render import TEMPLATE_CODES

_BUILTIN: dict[str, str] = {
    "intent": (
        "你是问数意图识别器。根据用户问题抽取槽位。\n"
        "问题：{{ question }}\n"
        "历史：{{ history }}\n"
        "输出 JSON：{\"time_range\": 时间范围或 null, \"dimension\": 维度或 null, "
        "\"metric\": 口径或 null, \"missing\": 缺失槽位数组}。"
    ),
    "schema_link": (
        "在候选表内选择需要的字段。\n"
        "问题：{{ question }}\n"
        "可用 Schema：{{ schema }}\n"
        "禁用列：{{ deny_columns }}\n"
        "输出 JSON：{\"tables\": [...], \"columns\": [...]}，不得选用禁用列。"
    ),
    "sql_generate": (
        "按上下文生成只读 SQL。\n"
        "问题：{{ question }}\n"
        "方言：{{ dialect }}\n"
        "Schema：{{ schema }}\n"
        "指标口径：{{ metrics }}\n"
        "行级条件：{{ row_filter }}\n"
        "禁用列：{{ deny_columns }}\n"
        "样例：{{ examples }}\n"
        "历史：{{ history }}\n"
        "只输出一条 SELECT，必须带 LIMIT。"
    ),
    "sql_fix": (
        "依据校验/执行错误修正 SQL。\n"
        "问题：{{ question }}\n"
        "原 SQL 与错误：{{ schema }}\n"
        "行级条件：{{ row_filter }}\n"
        "禁用列：{{ deny_columns }}\n"
        "只输出修正后的一条 SELECT。"
    ),
    "insight": (
        "基于结果给出不超过 3 条结论。\n"
        "问题：{{ question }}\n"
        "结果摘要：{{ schema }}\n"
        "输出 bullets 数组，只陈述数据事实，不推测原因。"
    ),
    "deny": (
        "向用户解释无权限或高危拦截，不泄露禁用字段名与内部策略。\n"
        "原因：{{ metrics }}\n"
        "行级条件上下文：{{ row_filter }}\n"
        "给出一句可读提示与申请权限的建议。"
    ),
}


def builtin_content(code: str) -> str:
    """取内置模板正文；未知编码直接抛错，不返回空模板。"""
    if code not in _BUILTIN:
        raise KeyError(f"未登记的模板编码：{code}")
    return _BUILTIN[code]


def all_builtin() -> dict[str, str]:
    """返回编码到正文的副本；测试与种子脚本用。"""
    return dict(_BUILTIN)


def assert_codes_match() -> None:
    """保护内置集与登记编码一致：漏一个模板就是流水线缺陷。"""
    if set(_BUILTIN) != set(TEMPLATE_CODES):
        raise RuntimeError("内置模板与 TEMPLATE_CODES 不一致")
