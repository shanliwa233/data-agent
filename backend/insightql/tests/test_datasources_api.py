"""数据源接口：权限点拦截、CRUD 转发、范围预览、事件订阅失效缓存。

不连真实 PG / MySQL：验签器、鉴权客户端与数据源服务都注入桩件，
真实同步由 `scripts/dev/w2-acceptance.py` 打真库验证。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient

from app.clients.authz import DataScope
from app.core.config import Settings
from app.main import create_app
from app.repositories.datasources import DatasourceRow
from app.schemas.datasource import DatasourceCreate, SyncDiff, TableMetaOut


class StubVerifier:
    """任何令牌都验成 sub_10001，只为绕开 JWKS 网络依赖。"""

    def verify(self, token: str) -> dict[str, Any]:
        if token != "good-token":
            from app.core.errors import ApiError

            raise ApiError(401, "AUTH_REQUIRED", "未登录或令牌已失效")
        return {"sub": "sub_10001", "scope": "openid profile text2sql.read"}


class StubAuthz:
    def __init__(self, allowed: bool = True) -> None:
        self.allowed = allowed
        self.invalidated = 0
        self.calls: list[list[str]] = []
        self.tokens: list[str] = []

    async def batch_check(
        self, sub: str, checks: list[str], token: str = ""
    ) -> tuple[list[bool], str]:
        self.tokens.append(token)
        self.calls.append(checks)
        return [self.allowed for _ in checks], "8f3ac1e2"

    async def data_scope(self, sub: str, datasource: str, token: str = "") -> DataScope:
        return DataScope(
            datasource=datasource,
            tables=["*"],
            row_filter="region IN ('华东')",
            deny_columns=["cost_price"],
            mask_columns={"nickname": "name"},
            policy_hash="8f3ac1e2",
            expires_in=60,
        )

    def invalidate(self, app: str | None = None) -> int:
        self.invalidated += 1
        return 3


@dataclass
class StubService:
    row: DatasourceRow
    deleted: tuple[int, str] | None = None

    async def list_all(self) -> list[DatasourceRow]:
        return [self.row]

    async def get(self, datasource_id: int) -> DatasourceRow:
        return self.row

    async def create(self, payload: DatasourceCreate, created_by: str) -> DatasourceRow:
        assert payload.secret_ref.startswith("kms://")
        assert created_by == "sub_10001"
        return self.row

    async def delete(self, datasource_id: int, operator: str) -> None:
        self.deleted = (datasource_id, operator)

    async def sync(self, datasource_id: int) -> SyncDiff:
        return SyncDiff(
            datasource_id=datasource_id,
            datasource_code=self.row.code,
            synced_at=datetime.now(UTC),
            total_tables=14,
            total_columns=180,
            added_tables=["dim_date"],
        )

    async def snapshot(self, datasource_id: int) -> list[TableMetaOut]:
        return [
            TableMetaOut(
                table_name="ads_gmv_overview_day",
                table_comment="大盘日汇总",
                table_type="table",
                row_count_est=None,
                sensitive_level=2,
                column_count=0,
                columns=[],
            )
        ]


def _row() -> DatasourceRow:
    now = datetime.now(UTC)
    return DatasourceRow(
        id=1,
        code="live_dw",
        name="直播电商数仓",
        db_type="mysql",
        host="127.0.0.1",
        port=3307,
        db_name="live_dw",
        account_mode="readonly",
        secret_ref="kms://ds/live_dw_ro",
        max_rows=5000,
        query_timeout_s=30,
        status=1,
        last_sync_at=None,
        created_by="sub_10001",
        created_at=now,
        updated_at=now,
    )


def _client(allowed: bool = True) -> tuple[TestClient, StubAuthz, StubService]:
    settings = Settings(authz_api="http://auth.invalid/api/v1")
    app = create_app(settings, verifier=StubVerifier())  # type: ignore[arg-type]
    authz = StubAuthz(allowed=allowed)
    service = StubService(row=_row())
    client = TestClient(app)
    client.__enter__()
    app.state.authz = authz
    app.state.datasource_service = service
    return client, authz, service


def _auth() -> dict[str, str]:
    return {"Authorization": "Bearer good-token"}


def test_list_requires_permission_and_returns_rows() -> None:
    client, authz, _ = _client()
    try:
        response = client.get("/api/v1/datasources", headers=_auth())
        assert response.status_code == 200
        body = response.json()
        assert body[0]["code"] == "live_dw"
        assert "secret_ref" in body[0]
        assert "password" not in response.text
        assert authz.calls == [["text2sql:datasource:manage"]]
    finally:
        client.__exit__(None, None, None)


def test_denied_permission_returns_403_with_policy_hash() -> None:
    client, _, _ = _client(allowed=False)
    try:
        response = client.get("/api/v1/datasources", headers=_auth())
        assert response.status_code == 403
        body = response.json()
        assert body["code"] == "AUTHZ_DENIED"
        assert body["details"]["policy_hash"] == "8f3ac1e2"
    finally:
        client.__exit__(None, None, None)


def test_create_accepts_kms_reference_only() -> None:
    client, _, _ = _client()
    try:
        payload = {
            "code": "live_dw",
            "name": "直播电商数仓",
            "db_type": "mysql",
            "host": "127.0.0.1",
            "port": 3307,
            "db_name": "live_dw",
            "secret_ref": "kms://ds/live_dw_ro",
        }
        response = client.post("/api/v1/datasources", json=payload, headers=_auth())
        assert response.status_code == 201, response.text
        assert response.json()["code"] == "live_dw"
    finally:
        client.__exit__(None, None, None)


def test_plain_text_password_is_rejected_by_schema() -> None:
    client, _, _ = _client()
    try:
        payload = {
            "code": "live_dw",
            "name": "直播电商数仓",
            "host": "127.0.0.1",
            "port": 3307,
            "db_name": "live_dw",
            "secret_ref": "dev_live_dw_ro_pwd",
        }
        response = client.post("/api/v1/datasources", json=payload, headers=_auth())
        assert response.status_code == 422
    finally:
        client.__exit__(None, None, None)


def test_sync_and_tables_endpoints() -> None:
    client, _, _ = _client()
    try:
        sync = client.post("/api/v1/datasources/1/sync", headers=_auth())
        assert sync.status_code == 200
        assert sync.json()["total_tables"] == 14
        tables = client.get("/api/v1/datasources/1/tables", headers=_auth())
        assert tables.status_code == 200
        assert tables.json()[0]["table_name"] == "ads_gmv_overview_day"
    finally:
        client.__exit__(None, None, None)


def test_scope_preview_comes_from_authz_not_local_rule() -> None:
    client, _, _ = _client()
    try:
        response = client.get("/api/v1/datasources/1/scope", headers=_auth())
        assert response.status_code == 200
        body = response.json()
        assert body["row_filter"] == "region IN ('华东')"
        assert body["policy_hash"] == "8f3ac1e2"
    finally:
        client.__exit__(None, None, None)


def test_delete_returns_204_and_records_operator() -> None:
    client, _, service = _client()
    try:
        response = client.delete("/api/v1/datasources/1", headers=_auth())
        assert response.status_code == 204
        assert service.deleted == (1, "sub_10001")
    finally:
        client.__exit__(None, None, None)


def test_webhook_invalidates_authz_cache_and_checks_token() -> None:
    client, authz, _ = _client()
    try:
        bad = client.post("/webhooks", json={"event": "policy.changed", "app": "text2sql"})
        assert bad.status_code == 403
        ok = client.post(
            "/webhooks",
            json={"event": "policy.changed", "app": "text2sql"},
            headers={"X-Webhook-Token": "dev-webhook-token"},
        )
        assert ok.status_code == 200
        assert ok.json()["cleared"] == 3
        assert authz.invalidated == 1
    finally:
        client.__exit__(None, None, None)
