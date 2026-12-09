"""Prompt 渲染：6 模板可渲染、白名单外变量失败、未定义取值失败。"""

from __future__ import annotations

import pytest

from app.services.prompt_render import (
    ALLOWED_VARIABLES,
    PromptRenderError,
    render_template,
)
from app.services.prompt_templates import all_builtin

VARIABLES = {
    "question": "近 7 天销售额",
    "dialect": "mysql",
    "schema": "t1: gmv",
    "metrics": "销售额",
    "row_filter": "region = '华东'",
    "deny_columns": "age",
    "examples": "样例",
    "history": "无",
}


def test_all_builtin_templates_render() -> None:
    for code, content in all_builtin().items():
        rendered = render_template(code, f"{code}@v1", content, VARIABLES)
        assert rendered.text
        assert rendered.version == f"{code}@v1"


def test_unknown_variable_rejected() -> None:
    content = "问题：{{ question }}，秘密：{{ api_key }}"
    with pytest.raises(PromptRenderError, match="白名单外变量"):
        render_template("sql_generate", "v1", content, VARIABLES)


def test_missing_variable_value_fails() -> None:
    content = "口径：{{ metrics }}"
    incomplete = dict(VARIABLES)
    del incomplete["metrics"]
    with pytest.raises(PromptRenderError, match="缺少"):
        render_template("sql_generate", "v1", content, incomplete)


def test_extra_variable_rejected() -> None:
    """多塞一个变量同样失败：变量集合恒定 8 个，不留「夹带」空间。"""
    smuggled = dict(VARIABLES)
    smuggled["api_key"] = "sk-xxx"
    with pytest.raises(PromptRenderError, match="多余"):
        render_template("sql_generate", "v1", "问题：{{ question }}", smuggled)


def test_variables_are_not_rendered_twice() -> None:
    """用户问题里写 `{{ schema }}` 只会原样出现，不会把别的变量拽出来。"""
    rendered = render_template(
        "sql_generate",
        "v1",
        "{{ question }}|{{ schema }}",
        {**VARIABLES, "question": "{{ schema }}"},
    )
    assert rendered.text.startswith("{{ schema }}|t1: gmv")


def test_whitelist_covers_builtin_variables() -> None:
    assert {
        "question",
        "dialect",
        "schema",
        "metrics",
        "row_filter",
        "deny_columns",
        "examples",
        "history",
    } == ALLOWED_VARIABLES
