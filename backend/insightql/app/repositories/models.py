"""模型注册仓储：`.env` 是身份字段的唯一真相，`model_config` 是它的镜像。

「身份字段」= provider / endpoint / model_name / capability / secret_ref，启动时由 `.env`
单向同步进库；`weight` / `status` / `params` / `price_*` / `concurrency` / `timeout_ms`
属于运营字段，仍由配置页维护，同步不碰。这样配置页显示的一定是正在服务的那个模型，
不会再出现「页面写着 A、实际跑 B」。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.model_registry import LITE_MODEL, PRIMARY_MODEL, ModelConfig, default_models


@dataclass(frozen=True)
class ModelRow:
    code: str
    model: ModelConfig


@dataclass(frozen=True)
class ModelAdminRow:
    code: str
    provider: str
    model_name: str
    capability: str
    endpoint: str
    secret_ref: str | None
    params: dict[str, Any]
    weight: int
    concurrency: int
    timeout_ms: int
    status: str
    price_in: float
    price_out: float


@dataclass(frozen=True)
class ModelUsageRow:
    model_code: str
    calls: int
    tokens_in: int
    tokens_out: int
    cost: float


_STATUSES = frozenset({"active", "canary", "disabled"})


async def sync_model_config(
    session: AsyncSession, models: list[ModelConfig] | None = None
) -> None:
    """按 `.env` 同步模型身份字段；运营字段（权重/状态/参数/价格）保持库内值。

    缺记录时插入；已有记录只在身份字段真的变了才更新（避免每次启动刷 `updated_at`，
    让「最近一次配置变更」这个信号失效）。
    """
    for model in models or default_models():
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
                ON CONFLICT (code) DO UPDATE
                SET provider = EXCLUDED.provider,
                    endpoint = EXCLUDED.endpoint,
                    model_name = EXCLUDED.model_name,
                    capability = EXCLUDED.capability,
                    secret_ref = EXCLUDED.secret_ref,
                    updated_at = now()
                WHERE t2sql.model_config.provider IS DISTINCT FROM EXCLUDED.provider
                   OR t2sql.model_config.endpoint IS DISTINCT FROM EXCLUDED.endpoint
                   OR t2sql.model_config.model_name IS DISTINCT FROM EXCLUDED.model_name
                   OR t2sql.model_config.capability IS DISTINCT FROM EXCLUDED.capability
                   OR t2sql.model_config.secret_ref IS DISTINCT FROM EXCLUDED.secret_ref
                """
            ),
            {
                "code": model.code,
                "provider": model.provider,
                "endpoint": model.endpoint,
                "model_name": model.model_name,
                "capability": model.capability,
                "params": json.dumps(cast(Any, model.params), ensure_ascii=False),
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


def _admin_row(mapping: dict[str, Any]) -> ModelAdminRow:
    params = mapping.get("params")
    if isinstance(params, str):
        import json

        params = json.loads(params)
    return ModelAdminRow(
        code=str(mapping["code"]),
        provider=str(mapping.get("provider") or "openai"),
        model_name=str(mapping["model_name"]),
        capability=str(mapping["capability"]),
        endpoint=str(mapping["endpoint"] or ""),
        secret_ref=cast(str | None, mapping.get("secret_ref")),
        params=cast(dict[str, Any], params or {}),
        weight=int(mapping.get("weight") or 0),
        concurrency=int(mapping.get("concurrency") or 0),
        timeout_ms=int(mapping.get("timeout_ms") or 0),
        status=str(mapping.get("status") or "disabled"),
        price_in=float(mapping.get("price_in") or 0),
        price_out=float(mapping.get("price_out") or 0),
    )


async def list_model_rows(session: AsyncSession) -> list[ModelAdminRow]:
    """配置页读取：含权重、并发、单价；KMS 引用原样返回（不是密钥明文）。"""
    result = await session.execute(
        text(
            """
            SELECT code, provider, model_name, capability, endpoint, secret_ref, params,
                   weight, concurrency, timeout_ms, status, price_in, price_out
            FROM t2sql.model_config
            ORDER BY code
            """
        )
    )
    return [_admin_row(cast(dict[str, Any], dict(row._mapping))) for row in result.fetchall()]


async def get_model_row(session: AsyncSession, code: str) -> ModelAdminRow | None:
    result = await session.execute(
        text(
            """
            SELECT code, provider, model_name, capability, endpoint, secret_ref, params,
                   weight, concurrency, timeout_ms, status, price_in, price_out
            FROM t2sql.model_config
            WHERE code = :code
            """
        ),
        {"code": code},
    )
    row = result.first()
    return _admin_row(cast(dict[str, Any], dict(row._mapping))) if row else None


async def update_model_row(
    session: AsyncSession,
    code: str,
    *,
    weight: int,
    status: str,
    price_in: float,
    price_out: float,
    concurrency: int,
    timeout_ms: int,
) -> ModelAdminRow | None:
    if status not in _STATUSES:
        raise ValueError("模型状态不合法")
    await session.execute(
        text(
            """
            UPDATE t2sql.model_config
            SET weight = :weight,
                status = :status,
                price_in = :price_in,
                price_out = :price_out,
                concurrency = :concurrency,
                timeout_ms = :timeout_ms,
                updated_at = now()
            WHERE code = :code
            """
        ),
        {
            "code": code,
            "weight": weight,
            "status": status,
            "price_in": price_in,
            "price_out": price_out,
            "concurrency": concurrency,
            "timeout_ms": timeout_ms,
        },
    )
    return await get_model_row(session, code)


async def model_usage(session: AsyncSession, days: int = 7) -> list[ModelUsageRow]:
    """近 N 天按模型的调用量、token 与成本，用于配置页算「单位成本」。"""
    result = await session.execute(
        text(
            """
            SELECT model_code,
                   count(*) AS calls,
                   coalesce(sum(tokens_in), 0) AS tokens_in,
                   coalesce(sum(tokens_out), 0) AS tokens_out,
                   coalesce(sum(cost), 0) AS cost
            FROM t2sql.query_log
            WHERE created_at >= now() - make_interval(days => :days)
              AND model_code IS NOT NULL
            GROUP BY model_code
            """
        ),
        {"days": days},
    )
    return [
        ModelUsageRow(
            model_code=str(row.model_code),
            calls=int(row.calls),
            tokens_in=int(row.tokens_in),
            tokens_out=int(row.tokens_out),
            cost=float(row.cost),
        )
        for row in result.fetchall()
    ]
