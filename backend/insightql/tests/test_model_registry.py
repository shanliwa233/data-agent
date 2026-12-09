"""模型路由：简单查询走 lite，多表/指标走 v3，沿降级链回退。"""

from __future__ import annotations

from app.services.model_registry import LITE_MODEL, PRIMARY_MODEL, ModelRegistry, default_models

registry = ModelRegistry(default_models())


def test_simple_query_routes_to_lite() -> None:
    model = registry.route(table_count=1, column_count=4, hit_metric=False)
    assert model.code == LITE_MODEL


def test_multi_table_routes_to_primary() -> None:
    model = registry.route(table_count=2, column_count=8, hit_metric=False)
    assert model.code == PRIMARY_MODEL


def test_hit_metric_routes_to_primary() -> None:
    model = registry.route(table_count=1, column_count=3, hit_metric=True)
    assert model.code == PRIMARY_MODEL


def test_primary_falls_back_to_lite() -> None:
    primary = registry.get(PRIMARY_MODEL)
    fallback = registry.fallback(primary)
    assert fallback is not None
    assert fallback.code == LITE_MODEL


def test_lite_has_no_fallback() -> None:
    lite = registry.get(LITE_MODEL)
    assert registry.fallback(lite) is None


def test_settings_override_propagates_to_models() -> None:
    models = default_models(
        base_url="https://api.deepseek.com/v1",
        provider="deepseek",
        primary_model="deepseek-chat",
        lite_model="deepseek-chat",
    )
    by_code = {model.code: model for model in models}
    primary = by_code[PRIMARY_MODEL]
    assert primary.provider == "deepseek"
    assert primary.endpoint == "https://api.deepseek.com/v1"
    assert primary.model_name == "deepseek-chat"
    assert primary.secret_ref == "kms://llm/sql-v3"


def test_empty_model_name_kept_empty() -> None:
    models = default_models(primary_model="", lite_model="")
    assert models[0].model_name == ""
    assert models[1].model_name == ""
    assert models[0].provider == "qwen"
    assert models[0].endpoint == ""
