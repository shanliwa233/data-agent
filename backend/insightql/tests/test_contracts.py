"""P0-17 契约测试：认证中心与平台共用 `contracts/` 里的 JSON Schema。

三条断言链路：
1. schema 自身合法（draft 2020-12 元模式）；
2. 平台侧的响应模型、webhook 模型、data-scope 解析器都符合 schema；
3. 平台 OpenAPI 把契约字段真的声明出去了（前端 `gen:api` 才能生成类型）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, ValidationError

from app.api.webhooks import WebhookEvent
from app.clients.authz import _parse_scope
from app.core.config import Settings
from app.main import create_app
from app.schemas.datasource import DataScopeOut

CONTRACTS = Path(__file__).resolve().parents[3] / "contracts"


def load_schema(relative: str) -> dict[str, Any]:
    path = CONTRACTS / relative
    assert path.is_file(), f"缺少契约文件 {path}"
    return json.loads(path.read_text(encoding="utf-8"))


BATCH_CHECK = load_schema("authz/batch-check.response.schema.json")
DATA_SCOPE = load_schema("authz/data-scope.response.schema.json")
WEBHOOK = load_schema("events/webhook.request.schema.json")


def validate(schema: dict[str, Any], payload: Any) -> None:
    Draft202012Validator(schema).validate(payload)


@pytest.mark.parametrize("schema", [BATCH_CHECK, DATA_SCOPE, WEBHOOK])
def test_schema_itself_is_valid(schema: dict[str, Any]) -> None:
    Draft202012Validator.check_schema(schema)


def sample_scope() -> dict[str, Any]:
    """与分析员实测响应同形：`tables=["*"]` + 行级条件 + 脱敏与禁列。"""
    return {
        "datasource": "live_dw",
        "tables": ["*"],
        "deny_tables": ["dwd_order_detail"],
        "row_filter": "(region IN ('华东'))",
        "deny_columns": ["city_level"],
        "mask_columns": {"phone": "phone", "nickname": "name"},
        "expires_in": 60,
        "policy_hash": "050931fd",
    }


def test_platform_data_scope_view_matches_contract() -> None:
    model = DataScopeOut.model_validate({**sample_scope(), "cached": False})
    payload = model.model_dump(mode="json")
    payload.pop("cached")  # 平台自己的转发信封字段，不属于认证中心契约
    validate(DATA_SCOPE, payload)


def test_platform_rejects_scope_missing_policy_hash() -> None:
    broken = sample_scope()
    broken.pop("policy_hash")

    with pytest.raises(ValidationError):
        validate(DATA_SCOPE, broken)


def test_scope_parser_accepts_contract_payload() -> None:
    scope = _parse_scope(sample_scope(), "live_dw")

    assert scope.tables == ["*"]
    assert scope.deny_tables == ["dwd_order_detail"]
    assert scope.row_filter == "(region IN ('华东'))"
    assert scope.policy_hash == "050931fd"
    assert scope.expires_in == 60


def test_scope_parser_refuses_structural_drift() -> None:
    from app.core.errors import ApiError

    broken = sample_scope()
    broken["tables"] = "live_dw.*"  # 字符串而不是数组：平台必须拒绝，不能猜

    with pytest.raises(ApiError) as excinfo:
        _parse_scope(broken, "live_dw")

    assert excinfo.value.status_code == 503


def test_batch_check_response_shape() -> None:
    validate(
        BATCH_CHECK,
        {"results": [True, False, True], "ttl": 60, "policy_hash": "8f3ac1e2"},
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"results": [True], "ttl": 0, "policy_hash": "8f3ac1e2"},  # ttl 下限
        {"results": [True], "ttl": 60, "policy_hash": "8F3AC1E2"},  # 大写不是约定
        {"results": ["yes"], "ttl": 60, "policy_hash": "8f3ac1e2"},  # 布尔不是字符串
    ],
)
def test_batch_check_rejects_out_of_contract_values(payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        validate(BATCH_CHECK, payload)


def test_webhook_model_matches_contract() -> None:
    event = WebhookEvent(event="policy.changed", app="text2sql", policy_hash="d1891b3e")
    validate(WEBHOOK, event.model_dump(mode="json"))
    validate(WEBHOOK, {"event": "user.disabled"})


def test_webhook_rejects_unknown_event() -> None:
    with pytest.raises(ValidationError):
        validate(WEBHOOK, {"event": "policy.updated"})


def test_platform_openapi_exposes_contract_fields() -> None:
    """前端类型来自 OpenAPI：契约字段没进 OpenAPI，就等于没进前端。"""
    document = create_app(Settings()).openapi()
    components = document["components"]["schemas"]

    scope_props = components["DataScopeOut"]["properties"]
    for field in DATA_SCOPE["required"]:
        assert field in scope_props, f"DataScopeOut 缺少契约字段 {field}"

    # BFF 信封不复刻 `results`，而是逐项展开成 permissions[].allowed；两者必须同源。
    permissions_props = components["MyPermissionsOut"]["properties"]
    for field in ("ttl", "policy_hash"):
        assert field in permissions_props, f"MyPermissionsOut 缺少契约字段 {field}"
    item_props = components["PermissionItem"]["properties"]
    assert {"code", "allowed"} <= set(item_props)

    paths = document["paths"]
    assert "/api/v1/datasources/{datasource_id}/scope" in paths
    assert "/api/v1/me/permissions" in paths
    assert "/webhooks" in paths
