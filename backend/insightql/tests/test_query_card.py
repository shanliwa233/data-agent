"""历史结果卡：控制台回放读的是同一份快照，只给本人、只给 TTL 内。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_session
from app.core.config import Settings
from app.main import create_app
from app.repositories.mini import SnapshotRow
from app.services import query_card as query_card_service

_AUTH = {"Authorization": "Bearer good-token"}
_QUERY_ID = "67c6f35525cc42b2baaee09d5d197de9"


class StubVerifier:
    def verify(self, token: str) -> dict[str, Any]:
        if token != "good-token":
            from app.core.errors import ApiError

            raise ApiError(401, "AUTH_REQUIRED", "未登录或令牌已失效")
        return {"sub": "sub_10001", "scope": "openid profile text2sql.read"}


class StubAuthz:
    def __init__(self, allowed: bool = True) -> None:
        self.allowed = allowed

    async def batch_check(
        self, sub: str, checks: list[str], token: str = ""
    ) -> tuple[list[bool], str]:
        return [self.allowed for _ in checks], "8f3ac1e2"


def _snapshot(**overrides: Any) -> SnapshotRow:
    payload: dict[str, Any] = {
        "query_id": _QUERY_ID,
        "question": "10 月华东区各品类销售额同比",
        "headline": ["华东区 10 月销售额 2.59 亿，同比 +14.2%"],
        "columns": ["品类", "销售额"],
        "rows": [["手机通讯", "8,264.3 万"]],
        "chart": {"type": "bar", "x": "品类", "y": "销售额"},
        "total_rows": 28,
        "created_at": "2026-12-10 15:42",
    }
    payload.update(overrides)
    return SnapshotRow(**payload)


def _build_client(allowed: bool = True) -> TestClient:
    app = create_app(Settings(authz_api="http://auth.invalid/api/v1"), verifier=StubVerifier())  # type: ignore[arg-type]
    test_client = TestClient(app)
    test_client.__enter__()
    app.state.authz = StubAuthz(allowed=allowed)

    async def _session() -> AsyncIterator[None]:
        yield None

    app.dependency_overrides[get_session] = _session
    return test_client


@pytest.fixture
def client() -> TestClient:
    return _build_client()


async def test_load_card_marks_truncated_when_snapshot_clipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _load(*_: Any, **__: Any) -> SnapshotRow:
        return _snapshot()

    monkeypatch.setattr(query_card_service.mini_repo, "load_snapshot", _load)

    card = await query_card_service.load_card(
        None, query_id=_QUERY_ID, subject_id="sub_10001", ttl_days=30  # type: ignore[arg-type]
    )
    assert card is not None
    assert card.truncated is True  # 28 行结果只剩 1 行快照
    assert card.total_rows == 28
    assert card.headline and card.chart is not None


async def test_load_card_passes_subject_and_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    """越权与过期都靠仓储层的 subject + ttl 过滤，服务层不许放宽。"""
    seen: dict[str, Any] = {}

    async def _load(*_: Any, **kwargs: Any) -> None:
        seen.update(kwargs)
        return None

    monkeypatch.setattr(query_card_service.mini_repo, "load_snapshot", _load)

    card = await query_card_service.load_card(
        None, query_id=_QUERY_ID, subject_id="sub_10001", ttl_days=30  # type: ignore[arg-type]
    )
    assert card is None
    assert seen == {"query_id": _QUERY_ID, "subject_id": "sub_10001", "ttl_days": 30}


def test_query_card_returns_snapshot_fields(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _load(*_: Any, **__: Any) -> SnapshotRow:
        return _snapshot()

    monkeypatch.setattr(query_card_service.mini_repo, "load_snapshot", _load)

    response = client.get(f"/api/v1/queries/{_QUERY_ID}/card", headers=_AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["total_rows"] == 28
    assert body["truncated"] is True
    assert body["rows"] == [["手机通讯", "8,264.3 万"]]
    assert body["chart"]["type"] == "bar"


def test_query_card_missing_snapshot_is_404(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """过期与不是本人的记录都返回 404，不区分原因。"""

    async def _load(*_: Any, **__: Any) -> None:
        return None

    monkeypatch.setattr(query_card_service.mini_repo, "load_snapshot", _load)

    response = client.get(f"/api/v1/queries/{_QUERY_ID}/card", headers=_AUTH)
    assert response.status_code == 404
    assert response.json()["code"] == "QUERY_NOT_FOUND"


def test_query_card_requires_chat_ask_permission() -> None:
    client = _build_client(allowed=False)
    response = client.get(f"/api/v1/queries/{_QUERY_ID}/card", headers=_AUTH)
    assert response.status_code == 403
    assert response.json()["code"] == "AUTHZ_DENIED"