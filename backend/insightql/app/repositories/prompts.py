"""Prompt 模板与版本仓储：DB 为线上真相，缺失时回退内置兜底正文。

`prompt_version.content` 不可变，修改即新版本；W3 只灌 v1 published，
模板门禁与灰度发布属 P1（docs/02 §9.4）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.prompt_render import ALLOWED_VARIABLES, TEMPLATE_CODES
from app.services.prompt_templates import builtin_content, legacy_content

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


@dataclass(frozen=True)
class PromptTemplateRow:
    code: str
    name: str
    stage: str
    description: str
    published_version: int | None
    draft_count: int
    canary_percent: int


@dataclass(frozen=True)
class PromptVersionRow:
    id: int
    code: str
    version: int
    content: str
    variables: list[str]
    status: str
    canary_percent: int
    gate_result: dict[str, Any] | None
    created_by: str
    created_at: str
    published_at: str | None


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
        await _upgrade_untouched_v1(session, template_id, code, created_by)


async def _upgrade_untouched_v1(
    session: AsyncSession, template_id: int, code: str, created_by: str
) -> None:
    """把仍停留在 v1 原文的模板升到当前内置版本（P1-19）。

    只升「内容与 v1 原文一致」的模板：人工改过并发布的版本一律不动，
    避免每次启动把管理台的选择覆盖回内置正文。
    """
    legacy = legacy_content(code)
    if legacy is None:
        return
    result = await session.execute(
        text(
            """
            SELECT version, content FROM t2sql.prompt_version
            WHERE template_id = :template_id AND status = 'published'
            ORDER BY version DESC
            LIMIT 1
            """
        ),
        {"template_id": template_id},
    )
    row = result.first()
    if row is None:
        return
    latest, content = int(row[0]), str(row[1])
    target = builtin_content(code)
    if content == target or content.strip() != legacy.strip():
        return
    await session.execute(
        text(
            """
            INSERT INTO t2sql.prompt_version (
                template_id, version, content, variables, status, created_by, published_at
            ) VALUES (
                :template_id, :version, :content, :variables, 'published', :created_by, now()
            )
            """
        ),
        {
            "template_id": template_id,
            "version": latest + 1,
            "content": target,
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


def _version_row(mapping: dict[str, Any]) -> PromptVersionRow:
    gate = mapping.get("gate_result")
    if isinstance(gate, str):
        gate = json.loads(gate)
    published_at = mapping.get("published_at")
    return PromptVersionRow(
        id=int(mapping["id"]),
        code=str(mapping["code"]),
        version=int(mapping["version"]),
        content=str(mapping["content"]),
        variables=[str(item) for item in mapping["variables"] or []],
        status=str(mapping["status"]),
        canary_percent=int(mapping.get("canary_percent") or 0),
        gate_result=cast(dict[str, Any] | None, gate),
        created_by=str(mapping["created_by"]),
        created_at=mapping["created_at"].isoformat(),
        published_at=published_at.isoformat() if published_at else None,
    )


async def list_templates(session: AsyncSession) -> list[PromptTemplateRow]:
    """模板清单 + 当前发布版本 + 草稿数，供提示词页首屏一次取全。"""
    result = await session.execute(
        text(
            """
            SELECT t.code, t.name, t.stage, t.description,
                   max(CASE WHEN v.status = 'published' THEN v.version END) AS published_version,
                   count(CASE WHEN v.status = 'draft' THEN 1 END) AS draft_count,
                   coalesce(max(CASE WHEN v.status = 'published'
                                     THEN v.canary_percent END), 0) AS canary_percent
            FROM t2sql.prompt_template t
            LEFT JOIN t2sql.prompt_version v ON v.template_id = t.id
            GROUP BY t.code, t.name, t.stage, t.description
            ORDER BY t.id
            """
        )
    )
    return [
        PromptTemplateRow(
            code=str(row.code),
            name=str(row.name),
            stage=str(row.stage),
            description=str(row.description or ""),
            published_version=int(row.published_version)
            if row.published_version is not None
            else None,
            draft_count=int(row.draft_count or 0),
            canary_percent=int(row.canary_percent or 0),
        )
        for row in result.fetchall()
    ]


async def list_versions(session: AsyncSession, code: str) -> list[PromptVersionRow]:
    result = await session.execute(
        text(
            """
            SELECT v.id, t.code, v.version, v.content, v.variables, v.status,
                   v.canary_percent, v.gate_result, v.created_by, v.created_at,
                   v.published_at
            FROM t2sql.prompt_version v
            JOIN t2sql.prompt_template t ON t.id = v.template_id
            WHERE t.code = :code
            ORDER BY v.version DESC
            """
        ),
        {"code": code},
    )
    return [_version_row(cast(dict[str, Any], dict(row._mapping))) for row in result.fetchall()]


async def get_version(session: AsyncSession, version_id: int) -> PromptVersionRow | None:
    result = await session.execute(
        text(
            """
            SELECT v.id, t.code, v.version, v.content, v.variables, v.status,
                   v.canary_percent, v.gate_result, v.created_by, v.created_at,
                   v.published_at
            FROM t2sql.prompt_version v
            JOIN t2sql.prompt_template t ON t.id = v.template_id
            WHERE v.id = :version_id
            """
        ),
        {"version_id": version_id},
    )
    row = result.first()
    return _version_row(cast(dict[str, Any], dict(row._mapping))) if row else None


async def create_version(
    session: AsyncSession,
    code: str,
    content: str,
    variables: list[str],
    created_by: str,
) -> PromptVersionRow:
    """新建草稿：版本号在模板内递增；正文不可变，修改只能再建版本。"""
    template = await session.execute(
        text("SELECT id FROM t2sql.prompt_template WHERE code = :code"),
        {"code": code},
    )
    template_id = template.scalar_one_or_none()
    if template_id is None:
        raise ValueError("模板不存在")
    next_version = await session.execute(
        text(
            "SELECT coalesce(max(version), 0) + 1 FROM t2sql.prompt_version "
            "WHERE template_id = :template_id"
        ),
        {"template_id": template_id},
    )
    version = int(next_version.scalar_one())
    inserted = await session.execute(
        text(
            """
            INSERT INTO t2sql.prompt_version (
                template_id, version, content, variables, status, created_by
            ) VALUES (
                :template_id, :version, :content, :variables, 'draft', :created_by
            )
            RETURNING id
            """
        ),
        {
            "template_id": template_id,
            "version": version,
            "content": content,
            "variables": list(variables),
            "created_by": created_by,
        },
    )
    version_id = int(inserted.scalar_one())
    row = await get_version(session, version_id)
    assert row is not None
    return row


async def publish_version(
    session: AsyncSession,
    version_id: int,
    gate_result: dict[str, Any],
    canary_percent: int,
) -> PromptVersionRow:
    """发布：canary=0 时归档旧发布版本并生效；canary>0 只标记灰度，不动线上。"""
    current = await get_version(session, version_id)
    if current is None:
        raise ValueError("版本不存在")
    result = await session.execute(
        text(
            "SELECT template_id FROM t2sql.prompt_version WHERE id = :version_id"
        ),
        {"version_id": version_id},
    )
    template_id = int(result.scalar_one())
    if canary_percent <= 0:
        await session.execute(
            text(
                """
                UPDATE t2sql.prompt_version
                SET status = 'archived'
                WHERE template_id = :template_id AND status = 'published' AND id != :version_id
                """
            ),
            {"template_id": template_id, "version_id": version_id},
        )
    await session.execute(
        text(
            """
            UPDATE t2sql.prompt_version
            SET status = :status,
                gate_result = CAST(:gate_result AS jsonb),
                canary_percent = :canary_percent,
                published_at = CASE WHEN :canary_percent = 0 THEN now() ELSE published_at END
            WHERE id = :version_id
            """
        ),
        {
            "status": "published" if canary_percent <= 0 else "canary",
            "gate_result": json.dumps(gate_result, ensure_ascii=False),
            "canary_percent": canary_percent,
            "version_id": version_id,
        },
    )
    row = await get_version(session, version_id)
    assert row is not None
    return row
