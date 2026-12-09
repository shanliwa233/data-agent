"""『我的权限点』与『工作台概览』接口：真实字段、真实口径，桩件只替换外部依赖。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.schemas.stats import (
    DatasourceHealthOut,
    FailedQueryOut,
    PermissionItem,
    StatsOverviewOut,
)

_AUTH = {"Authorization": "Bearer good-token"}


class StubVerifier:
    """令牌固定验成 sub_10001，避免测试去连认证中心。"""

    def verify(self, token: str) -> dict[str, Any]:
        if token != "good-token":
            from app.core.errors import ApiError

            raise ApiError(401, "AUTH_REQUIRED", "未登录或令牌已失效")
        return {"sub": "sub_10001", "scope": "openid profile text2sql.read"}


class StubAuthz:
    def __init__(self, allowed: bool = True) -> None:
        self.allowed = allowed
        self.calls: list[list[str]] = []

    async def batch_check(
        self, sub: str, checks: list[str], token: str = ""
    ) -> tuple[list[bool], str]:
        assert token == "good-token"
        self.calls.append(checks)
        return [self.allowed for _ in checks], "8f3ac1e2"


class StubStatsService:
    """统计服务桩：只验证路由契约，SQL 口径由真库脚本覆盖。"""

    def __init__(self, subject_id: str = "") -> None:
        self.subject_id = subject_id

    async def overview(self, subject_id: str) -> StatsOverviewOut:
        self.subject_id = subject_id
        return StatsOverviewOut(
            window="today",
            total_queries=12,
            succeeded=9,
            failed=2,
            denied=1,
            success_rate=0.75,
            avg_duration_ms=1840,
            p95_duration_ms=3200,
            datasource_count=1,
            table_count=14,
            recent_failures=[
                FailedQueryOut(
                    id=7,
                    question="上个月华东的 GMV 是多少",
                    status="failed",
                    error_code="DB_TIMEOUT",
                    duration_ms=30000,
                    created_at=datetime.now(UTC),
                )
            ],
            datasources=[
                DatasourceHealthOut(
                    code="live_dw",
                    name="直播电商数仓",
                    status=1,
                    table_count=14,
                    column_count=134,
                    last_sync_at=datetime.now(UTC),
                )
            ],
        )


def _client() -> tuple[TestClient, StubAuthz, StubStatsService]:
    settings = Settings(authz_api="http://auth.invalid/api/v1")
    app = create_app(settings, verifier=StubVerifier())  # type: ignore[arg-type]
    authz = StubAuthz()
    stats = StubStatsService()
    client = TestClient(app)
    client.__enter__()
    app.state.authz = authz
    app.state.stats_service = stats
    return client, authz, stats


def test_me_permissions_returns_all_11_codes_and_hash() -> None:
    client, authz, _ = _client()
    try:
        response = client.get("/api/v1/me/permissions", headers=_AUTH)
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        assert body["sub"] == "sub_10001"
        assert len(body["permissions"]) == 11
        assert body["allowed"] == [item["code"] for item in body["permissions"]]
        assert body["policy_hash"] == "8f3ac1e2"
        assert body["ttl"] <= 60
        # 权限点必须整批一次问完，不能逐个请求
        assert authz.calls == [list(p["code"] for p in body["permissions"])]
    finally:
        client.__exit__(None, None, None)


def test_me_permissions_reflects_denied_codes() -> None:
    client, _, _ = _client()
    client.app.state.authz = StubAuthz(allowed=False)  # type: ignore[attr-defined]
    try:
        response = client.get("/api/v1/me/permissions", headers=_AUTH)
        assert response.status_code == 200
        body: dict[str, Any] = response.json()
        assert body["allowed"] == []
        assert all(item["allowed"] is False for item in body["permissions"])
    finally:
        client.__exit__(None, None, None)


def test_me_permissions_requires_login() -> None:
    client, _, _ = _client()
    try:
        assert client.get("/api/v1/me/permissions").status_code == 401
    finally:
        client.__exit__(None, None, None)


def test_stats_overview_uses_current_subject() -> None:
    client, _, stats = _client()
    try:
        response = client.get("/api/v1/stats/overview", headers=_AUTH)
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        assert body["total_queries"] == 12
        assert body["success_rate"] == 0.75
        assert body["recent_failures"][0]["error_code"] == "DB_TIMEOUT"
        assert body["datasources"][0]["table_count"] == 14
        assert stats.subject_id == "sub_10001"
    finally:
        client.__exit__(None, None, None)


def test_stats_overview_never_leaks_sql_or_rows() -> None:
    client, _, _ = _client()
    try:
        payload = client.get("/api/v1/stats/overview", headers=_AUTH).text
        assert "sql_text" not in payload
        assert "rows_returned" not in payload
    finally:
        client.__exit__(None, None, None)


def test_permission_item_shape_matches_frontend_contract() -> None:
    item = PermissionItem(code="text2sql:chat:ask", allowed=True)
    assert item.model_dump() == {"code": "text2sql:chat:ask", "allowed": True}
