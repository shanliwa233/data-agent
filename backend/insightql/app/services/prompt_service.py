"""Prompt 装配服务：模板版本解析 + 白名单变量渲染。

DB 已发布版本优先；无记录时回退内置 v1。渲染越权变量 / 未定义取值直接失败，
不补默认值、不降级成半成品（docs/02 §6.1）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories.prompts import load_published
from app.services.prompt_render import RenderedPrompt, render_template
from app.services.prompt_templates import builtin_content


class PromptService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def render(
        self, code: str, variables: dict[str, Any], sub: str | None = None
    ) -> RenderedPrompt:
        """渲染本次问数要用的模板；带 `sub` 时按灰度分桶选版本（P2-05）。"""
        async with self._session_factory() as session:
            published = await load_published(session, code, sub)
        if published is None:
            content = builtin_content(code)
            version = f"{code}@v1"
        else:
            content = published.content
            version = published.version
        return render_template(code, version, content, variables)
