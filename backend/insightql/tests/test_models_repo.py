"""模型注册同步：`.env` 身份字段单向写入 `model_config`，运营字段不被动到。"""

from __future__ import annotations

from typing import Any

from app.repositories.models import sync_model_config
from app.services.model_registry import LITE_MODEL, PRIMARY_MODEL, default_models


class _FakeSession:
    """只记录 execute 的 SQL 与参数；`sync_model_config` 不读结果集。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute(self, statement: Any, params: dict[str, Any]) -> None:
        self.calls.append((str(statement), params))


def _models():
    return default_models(
        base_url="https://api.deepseek.com",
        provider="openai",
        primary_model="deepseek-flash",
        lite_model="deepseek-v4-pro",
    )


async def test_syncs_one_statement_per_model() -> None:
    session = _FakeSession()
    await sync_model_config(session, _models())
    assert [params["code"] for _, params in session.calls] == [PRIMARY_MODEL, LITE_MODEL]


async def test_identity_fields_come_from_settings() -> None:
    session = _FakeSession()
    await sync_model_config(session, _models())
    primary = session.calls[0][1]
    assert primary["provider"] == "openai"
    assert primary["endpoint"] == "https://api.deepseek.com"
    assert primary["model_name"] == "deepseek-flash"


async def test_upsert_only_touches_identity_fields() -> None:
    """运营字段（权重/状态/参数/价格/并发/超时）不得进 SET，否则每次启动会覆盖人工配置。"""
    session = _FakeSession()
    await sync_model_config(session, _models())
    sql = session.calls[0][0].lower()
    assert "on conflict (code) do update" in sql
    for field in ("provider", "endpoint", "model_name", "capability", "secret_ref"):
        assert f"{field} = excluded.{field}" in sql
    for field in ("weight", "status", "params", "price_in", "concurrency", "timeout_ms"):
        assert f"{field} = excluded.{field}" not in sql


async def test_update_is_skipped_when_nothing_changed() -> None:
    """幂等：身份字段没变就不刷 `updated_at`，否则「最近一次变更」这个信号会失效。"""
    session = _FakeSession()
    await sync_model_config(session, _models())
    sql = session.calls[0][0].lower()
    assert "is distinct from excluded" in sql
    assert sql.count("is distinct from excluded") == 5
