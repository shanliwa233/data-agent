"""Prompt 模板与版本仓储：DB 为线上真相，缺失时回退内置兜底正文。

`prompt_version.content` 不可变，修改即新版本；W3 只灌 v1 published，
模板门禁与灰度发布属 P1（docs/02 §9.4）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.prompt_render import ALLOWED_VARIABLES, TEMPLATE_CODES
from app.services.prompt_templates import builtin_content

_TEMPLATE_STAGE: dict[str, str] = {
    "intent": "intent",
    "schema_link": "schema_link",
    "sql_generate": "generate",
    "sql_fix": "fix",
    "insight": "insight",
    "deny": "deny",
}

_TEMPLATE_NAME: dict[str, str] = {
    "intent": "意图解析",
    "schema_link": "Schema 选列",
    "sql_generate": "SQL 生成",
    "sql_fix": "SQL 修正",
    "insight": "结果洞察",
    "deny": "拒绝话术",
}


@dataclass(frozen=True)
class PublishedPrompt:
    content: str
    version: str


async def ensure_prompt_seed(session: AsyncSession, created_by: str) -> None:
    """幂等灌入 6 个模板与 v1 版本；已有发布版本不覆盖（内容不可变）。"""
    for code in TEMPLATE_CODES:
        template_id_result = await session.execute(
            text("SELECT id FROM t2sql.prompt_template WHERE code = :code"),
            {"code": code},
        )
        template_id: int | None = template_id_result.scalar_one_or_none()
        if template_id is None:
            inserted = await session.execute(
                text(
                    """
                    INSERT INTO t2sql.prompt_template (code, name, stage, description)
                    VALUES (:code, :name, :stage, :description)
                    RETURNING id
                    """
                ),
                {
                    "code": code,
                    "name": _TEMPLATE_NAME[code],
                    "stage": _TEMPLATE_STAGE[code],
                    "description": f"{_TEMPLATE_NAME[code]}模板 v1",
                },
            )
            template_id = inserted.scalar_one()
        version_exists = await session.execute(
            text(
                """
                SELECT 1 FROM t2sql.prompt_version
                WHERE template_id = :template_id AND version = 1
                """
            ),
            {"template_id": template_id},
        )
        if version_exists.first() is None:
            await session.execute(
                text(
                    """
                    INSERT INTO t2sql.prompt_version (
                        template_id, version, content, variables, status, created_by, published_at
                    ) VALUES (
                        :template_id, 1, :content, :variables, 'published', :created_by, now()
                    )
                    """
                ),
                {
                    "template_id": template_id,
                    "content": builtin_content(code),
                    "variables": sorted(ALLOWED_VARIABLES),
                    "created_by": created_by,
                },
            )


async def load_published(
    session: AsyncSession, code: str
) -> PublishedPrompt | None:
    """取已发布版本；无记录返回 None，由服务层回退内置正文。"""
    result = await session.execute(
        text(
            """
            SELECT v.content, v.version
            FROM t2sql.prompt_version v
            JOIN t2sql.prompt_template t ON t.id = v.template_id
            WHERE t.code = :code AND v.status = 'published'
            ORDER BY v.version DESC
            LIMIT 1
            """
        ),
        {"code": code},
    )
    row = result.first()
    if row is None:
        return None
    mapping = cast(dict[str, Any], dict(row._mapping))
    return PublishedPrompt(
        content=str(mapping["content"]),
        version=f"{code}@v{int(mapping['version'])}",
    )
