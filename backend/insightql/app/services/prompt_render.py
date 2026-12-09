"""Prompt 渲染：Jinja2 `StrictUndefined` + 8 变量白名单（docs/02 §6.1、AGENTS §6）。

红线：
- 白名单外变量直接渲染失败（500），不静默降级成半成品；
- `question` 只作为变量值插入，绝不拼进系统段；
- 模板正文只存在于模板库（DB 版本优先），业务代码里不拼 Prompt 字符串。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

from jinja2 import Environment, StrictUndefined, TemplateSyntaxError, UndefinedError, meta

#: 固定 8 个注入变量；新增变量必须先改 docs/02 §6.1 与本白名单。
ALLOWED_VARIABLES: Final[frozenset[str]] = frozenset(
    {
        "question",
        "dialect",
        "schema",
        "metrics",
        "row_filter",
        "deny_columns",
        "examples",
        "history",
    }
)

#: 6 个模板编码，与 `prompt_template.code` 一一对应。
TEMPLATE_CODES: Final[tuple[str, ...]] = (
    "intent",
    "schema_link",
    "sql_generate",
    "sql_fix",
    "insight",
    "deny",
)


class PromptRenderError(Exception):
    """渲染失败：模板缺失、变量越权、语法错或取值未定义；外部统一收敛为 500。"""

    def __init__(self, code: str, version: str, reason: str) -> None:
        super().__init__(reason)
        self.template_code = code
        self.template_version = version
        self.reason = reason


@dataclass(frozen=True)
class RenderedPrompt:
    """渲染结果：正文 + 定位归因用的模板编码与版本。"""

    code: str
    version: str
    text: str


def _build_env() -> Environment:
    return Environment(undefined=StrictUndefined, autoescape=False, trim_blocks=True)


def unknown_variables(code: str, content: str) -> frozenset[str]:
    """解析模板引用到的变量，返回越权变量集（空集表示全部在白名单内）。"""
    env = _build_env()
    try:
        ast = env.parse(content)
    except TemplateSyntaxError as exc:
        raise PromptRenderError(code, "-", f"模板语法错误：{exc.message}") from exc
    referenced = meta.find_undeclared_variables(ast)
    return frozenset(referenced) - ALLOWED_VARIABLES


def ensure_variable_set(
    code: str, version: str, variables: dict[str, Any]
) -> None:
    """变量集合必须恰好是 8 个白名单键：缺一个（StrictUndefined 半成品）或多一个（塞私货）
    都在渲染前失败。模板本身用不到的变量由装配层填占位，不允许直接省略。"""
    keys = set(variables)
    missing = ALLOWED_VARIABLES - keys
    extra = keys - ALLOWED_VARIABLES
    if missing or extra:
        raise PromptRenderError(
            code,
            version,
            f"变量集合不合法：缺少 {sorted(missing)}，多余 {sorted(extra)}",
        )


def render_template(
    code: str,
    version: str,
    content: str,
    variables: dict[str, Any],
) -> RenderedPrompt:
    """渲染单条模板。

    顺序：越权变量 → 变量集合 → 渲染（StrictUndefined 拦住未定义取值）。
    任一步失败都抛 `PromptRenderError`，不吞异常、不补默认值。
    """
    unknown = unknown_variables(code, content)
    if unknown:
        raise PromptRenderError(
            code, version, f"模板引用了白名单外变量：{sorted(unknown)}"
        )
    ensure_variable_set(code, version, variables)

    env = _build_env()
    try:
        template = env.from_string(content)
        text = template.render(**variables)
    except UndefinedError as exc:
        raise PromptRenderError(code, version, f"模板变量未定义：{exc}") from exc
    except TemplateSyntaxError as exc:
        raise PromptRenderError(code, version, f"模板语法错误：{exc.message}") from exc
    return RenderedPrompt(code=code, version=version, text=text)
