"""反馈归因规则与接口契约：规则顺序、原因码约束、撤销与鉴权。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import ApiError
from app.main import create_app
from app.repositories import badcase as badcase_repo
from app.repositories import feedback as feedback_repo
from app.repositories import queries as query_repo
from app.schemas.feedback import FeedbackCreate, FeedbackOut
from app.services.feedback import FeedbackService, QuerySnapshot, attribute_feedback

_AUTH = {"Authorization": "Bearer good-token"}


class StubVerifier:
    def verify(self, token: str) -> dict[str, Any]:
        if token != "good-token":
            raise ApiError(401, "AUTH_REQUIRED", "未登录或令牌已失效")
        return {"sub": "sub_10001", "scope": "openid profile text2sql.read"}


class StubFeedbackService:
    """只验证路由契约；归因规则由下面的纯函数用例覆盖。"""

    def __init__(self) -> None:
        self.submitted: list[tuple[str, FeedbackCreate]] = []
        self.revoked: list[tuple[str, int]] = []

    async def submit(self, subject_id: str, payload: FeedbackCreate) -> FeedbackOut:
        self.submitted.append((subject_id, payload))
        if payload.type != "useful" and not payload.reason_code:
            raise ApiError(422, "INVALID_ARGUMENT", "点踩或纠错必须选择原因码")
        return FeedbackOut(
            id=9,
            query_id=payload.query_id,
            type=payload.type,
            reason_code=payload.reason_code,
            comment=payload.comment,
            attributed_to="knowledge" if payload.reason_code == "EMPTY" else "semantic",
            attribution_rule="EMPTY_RESULT",
            created_at=datetime.now(UTC),
        )

    async def list_for_query(self, subject_id: str, query_id: int) -> list[FeedbackOut]:
        return [
            FeedbackOut(
                id=9,
                query_id=query_id,
                type="wrong",
                reason_code="WRONG_METRIC",
                attributed_to="semantic",
                attribution_rule="METRIC_CALIBER",
                created_at=datetime.now(UTC),
            )
        ]

    async def revoke(self, subject_id: str, feedback_id: int) -> None:
        if feedback_id != 9:
            raise ApiError(404, "QUERY_NOT_FOUND", "反馈不存在或不属于当前用户")
        self.revoked.append((subject_id, feedback_id))


def _client() -> tuple[TestClient, StubFeedbackService]:
    app = create_app(Settings(authz_api="http://auth.invalid/api/v1"), verifier=StubVerifier())  # type: ignore[arg-type]
    stub = StubFeedbackService()
    app.state.feedback_service = stub
    return TestClient(app), stub


def _query(**overrides: Any) -> QuerySnapshot:
    base: dict[str, Any] = {"status": "success", "error_code": None, "rows_returned": 12}
    base.update(overrides)
    return QuerySnapshot(**base)


def test_useful_feedback_never_enters_badcase() -> None:
    assert attribute_feedback(kind="useful", reason_code=None, query=_query()) == (
        None,
        "NO_ATTRIBUTION",
    )


def test_no_permission_is_routed_to_ops_not_attributed() -> None:
    assert attribute_feedback(kind="wrong", reason_code="NO_PERM", query=_query()) == (
        None,
        "PERMISSION_SCOPE",
    )
    assert attribute_feedback(
        kind="wrong", reason_code="EMPTY", query=_query(status="denied")
    ) == (None, "PERMISSION_SCOPE")


def test_execution_failure_attributes_to_model_first() -> None:
    assert attribute_feedback(
        kind="wrong",
        reason_code="WRONG_METRIC",
        query=_query(status="failed", error_code="DB_TIMEOUT"),
    ) == ("model", "EXECUTION_FAILED")


def test_reason_codes_map_to_semantic_layer() -> None:
    assert attribute_feedback(kind="wrong", reason_code="WRONG_TABLE", query=_query()) == (
        "semantic",
        "TABLE_SELECTION",
    )
    assert attribute_feedback(kind="useless", reason_code="WRONG_METRIC", query=_query()) == (
        "semantic",
        "METRIC_CALIBER",
    )


def test_empty_result_with_successful_sql_is_knowledge_gap() -> None:
    assert attribute_feedback(
        kind="wrong", reason_code="EMPTY", query=_query(rows_returned=0)
    ) == ("knowledge", "EMPTY_RESULT")


def test_empty_claim_with_rows_returned_points_to_filtering() -> None:
    assert attribute_feedback(
        kind="wrong", reason_code="EMPTY", query=_query(rows_returned=37)
    ) == ("semantic", "EMPTY_MISMATCH")


def test_presentation_complaints_go_to_prompt() -> None:
    assert attribute_feedback(kind="useless", reason_code=None, query=_query()) == (
        "prompt",
        "ANSWER_PRESENTATION",
    )
    assert attribute_feedback(kind="wrong", reason_code=None, query=_query()) == (
        "prompt",
        "ANSWER_PRESENTATION",
    )


def test_submit_feedback_returns_attribution() -> None:
    client, stub = _client()
    response = client.post(
        "/api/v1/feedback",
        headers=_AUTH,
        json={"query_id": 7, "type": "wrong", "reason_code": "EMPTY", "comment": "应该是空的"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["attributed_to"] == "knowledge"
    assert body["attribution_rule"] == "EMPTY_RESULT"
    assert stub.submitted[0][0] == "sub_10001"
    assert stub.submitted[0][1].query_id == 7


def test_downvote_requires_reason_code() -> None:
    client, _ = _client()
    response = client.post(
        "/api/v1/feedback", headers=_AUTH, json={"query_id": 7, "type": "useless"}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_ARGUMENT"


def test_list_and_revoke_feedback() -> None:
    client, stub = _client()
    listed = client.get("/api/v1/feedback", headers=_AUTH, params={"query_id": 7})
    assert listed.status_code == 200
    assert listed.json()["items"][0]["reason_code"] == "WRONG_METRIC"

    removed = client.delete("/api/v1/feedback/9", headers=_AUTH)
    assert removed.status_code == 204
    assert stub.revoked == [("sub_10001", 9)]

    missing = client.delete("/api/v1/feedback/77", headers=_AUTH)
    assert missing.status_code == 404


def test_feedback_requires_login() -> None:
    client, _ = _client()
    assert (
        client.post("/api/v1/feedback", json={"query_id": 7, "type": "useful"}).status_code
        == 401
    )
    assert client.get("/api/v1/feedback", params={"query_id": 7}).status_code == 401


_HEX = "1939d0b108724350ae95e804adea5e30"
_DASHED = "1939d0b1-0872-4350-ae95-e804adea5e30"


def test_query_id_accepts_every_form_the_ui_sends() -> None:
    """SSE 下发 uuid、历史页给数字；只收 int 会让前端 `Number(uuid)` 变成 NaN → 422。"""
    for value in (552, "552", _HEX, _DASHED):
        assert FeedbackCreate(query_id=value, type="useful").query_id == value

    with pytest.raises(ValidationError):
        FeedbackCreate(query_id=None, type="useful")  # type: ignore[arg-type]


class _FakeSession:
    async def __aenter__(self) -> "_FakeSession":
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    async def commit(self) -> None:
        return None


def _fake_factory() -> _FakeSession:
    return _FakeSession()


def _query_row(row_id: int = 552) -> dict[str, Any]:
    return {
        "id": row_id,
        "status": "success",
        "error_code": None,
        "rows_returned": 5,
        "question": "昨天各主播的GMV前5名",
        "sql_fingerprint": "abc12345",
    }


async def test_submit_resolves_uuid_to_numeric_query_id(monkeypatch: Any) -> None:
    """反馈落库用数字主键：uuid 入参必须先归一，否则外键对不上。"""
    captured: dict[str, Any] = {}

    async def fake_by_public_id(session: Any, *, public_id: str, subject_id: str) -> Any:
        # 归一后的 key 保留前端原样形态（hex 或带连字符），落库靠 CAST(... AS uuid)
        assert public_id.replace("-", "") == _HEX
        assert subject_id == "sub_10001"
        return _query_row()

    async def fake_upsert(session: Any, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {
            "id": 10,
            "query_id": kwargs["query_id"],
            "type": kwargs["type_"],
            "reason_code": None,
            "comment": None,
            "attributed_to": None,
            "attribution_rule": "NO_ATTRIBUTION",
            "created_at": datetime.now(UTC),
        }

    monkeypatch.setattr(query_repo, "get_query_log_by_public_id", fake_by_public_id)
    monkeypatch.setattr(feedback_repo, "upsert_feedback", fake_upsert)

    service = FeedbackService(session_factory=_fake_factory)  # type: ignore[arg-type]
    out = await service.submit("sub_10001", FeedbackCreate(query_id=_HEX, type="useful"))

    assert captured["query_id"] == 552
    assert out.query_id == 552


async def test_list_for_query_resolves_all_three_forms(monkeypatch: Any) -> None:
    seen: list[int] = []

    async def fake_by_public_id(session: Any, *, public_id: str, subject_id: str) -> Any:
        return _query_row()

    async def fake_list(session: Any, *, query_id: int, subject_id: str) -> list[Any]:
        seen.append(query_id)
        return []

    monkeypatch.setattr(query_repo, "get_query_log_by_public_id", fake_by_public_id)
    monkeypatch.setattr(feedback_repo, "list_by_query", fake_list)

    service = FeedbackService(session_factory=_fake_factory)  # type: ignore[arg-type]
    for value in (_HEX, _DASHED, "552", 552):
        assert await service.list_for_query("sub_10001", value) == []
    assert seen == [552, 552, 552, 552]


async def test_list_for_query_returns_empty_for_unknown_ref(monkeypatch: Any) -> None:
    """非法 id 不该 500，也不该泄露别人的提问存在性。"""
    service = FeedbackService(session_factory=_fake_factory)  # type: ignore[arg-type]
    with pytest.raises(ApiError):
        await service.list_for_query("sub_10001", "not-an-id")


async def test_revoke_detaches_badcase_before_delete(monkeypatch: Any) -> None:
    """反馈可能已生成待办：不先断外键引用，DELETE 会 ForeignKeyViolation → 503。"""
    calls: list[str] = []

    async def fake_detach(session: Any, *, feedback_id: int, actor: str) -> int:
        calls.append("detach:%d" % feedback_id)
        return 1

    async def fake_delete(session: Any, *, feedback_id: int, subject_id: str) -> bool:
        calls.append("delete:%d" % feedback_id)
        return True

    monkeypatch.setattr(badcase_repo, "detach_feedback", fake_detach)
    monkeypatch.setattr(feedback_repo, "delete_feedback", fake_delete)

    service = FeedbackService(session_factory=_fake_factory)  # type: ignore[arg-type]
    await service.revoke("sub_10001", 11)
    assert calls == ["detach:11", "delete:11"]