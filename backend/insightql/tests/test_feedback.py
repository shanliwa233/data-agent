"""反馈归因规则与接口契约：规则顺序、原因码约束、撤销与鉴权。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import ApiError
from app.main import create_app
from app.schemas.feedback import FeedbackCreate, FeedbackOut
from app.services.feedback import QuerySnapshot, attribute_feedback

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