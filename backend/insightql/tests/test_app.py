"""API 契约测试：未登录 401、错误体不含堆栈、健康检查可用。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_healthz() -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_unauthenticated_ask_returns_auth_required() -> None:
    response = client.get("/api/v1/ask/q-demo/stream")
    assert response.status_code == 401
    body = response.json()
    assert body["code"] == "AUTH_REQUIRED"
    assert body["trace_id"]
    assert "Traceback" not in response.text
    assert "localhost:8081" not in response.text
    assert response.headers["X-Trace-Id"] == body["trace_id"]


def test_bad_bearer_is_401_without_internal_details() -> None:
    response = client.get(
        "/api/v1/ask/q-demo/stream", headers={"Authorization": "Bearer not-a-jwt"}
    )
    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_REQUIRED"
    assert "PyJWT" not in response.text
