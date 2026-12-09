"""模型注册仓储：`model_config` 为线上真相，缺记录时用注册表默认值兜底。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.model_registry import LITE_MODEL, PRIMARY_MODEL, ModelConfig, default_models


@dataclass(frozen=True)
class ModelRow:
    code: str
    model: ModelConfig


async def ensure_model_seed(
    session: AsyncSession, models: list[ModelConfig] | None = None
) -> None:
    """幂等灌入主/轻量两条注册；参数与价格后续在模型配置页维护。"""
    for model in models or default_models():
        exists = await session.execute(
            text("SELECT 1 FROM t2sql.model_config WHERE code = :code"),
            {"code": model.code},
        )
        if exists.first() is not None:
            continue
        await session.execute(
            text(
                """
                INSERT INTO t2sql.model_config (
                    code, provider, endpoint, model_name, capability, params,
                    concurrency, timeout_ms, secret_ref, status, weight
                ) VALUES (
                    :code, :provider, :endpoint, :model_name, :capability, CAST(:params AS jsonb),
                    8, :timeout_ms, :secret_ref, 'active', 100
                )
                """
            ),
            {
                "code": model.code,
                "provider": model.provider,
                "endpoint": model.endpoint,
                "model_name": model.model_name,
                "capability": model.capability,
                "params": cast(Any, model.params),
                "timeout_ms": model.timeout_ms,
                "secret_ref": model.secret_ref,
            },
        )


async def load_active_models(session: AsyncSession) -> list[ModelConfig]:
    """读已启用模型；`fallback_code` 按主→轻量的固定链推导（P1 再入表）。"""
    result = await session.execute(
        text(
            """
            SELECT code, model_name, capability, endpoint, provider, secret_ref, params,
                   timeout_ms, status
            FROM t2sql.model_config
            WHERE status = 'active'
            ORDER BY code
            """
        )
    )
    models: list[ModelConfig] = []
    for row in result.fetchall():
        mapping = cast(dict[str, Any], dict(row._mapping))
        code = str(mapping["code"])
        fallback = LITE_MODEL if code == PRIMARY_MODEL else None
        params = mapping["params"]
        if isinstance(params, str):
            import json

            params = json.loads(params)
        models.append(
            ModelConfig(
                code=code,
                model_name=str(mapping["model_name"]),
                capability=str(mapping["capability"]),
                endpoint=str(mapping["endpoint"]),
                provider=str(mapping.get("provider") or "openai"),
                secret_ref=cast(str | None, mapping["secret_ref"]),
                params=cast(dict[str, Any], params or {}),
                timeout_ms=int(mapping["timeout_ms"]),
                status=str(mapping["status"]),
                fallback_code=fallback,
            )
        )
    return models
