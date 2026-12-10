"""LLM 客户端：OpenAI 兼容端点、Bearer 取自 KMS 引用、无引用不带鉴权头。"""

from __future__ import annotations

import json

import httpx
import pytest

from app.clients.llm import LlmClient
from app.core.errors import ApiError
from app.core.kms import LocalKms
from app.services.model_registry import ModelConfig


class _FakeTransport(httpx.AsyncBaseTransport):
    """记录请求并返回固定响应，不发真实网络。"""

    def __init__(self, response: httpx.Response) -> None:
        self._response = response
        self.calls: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        return self._response


def _model(secret_ref: str | None = "kms://llm/sql-v3") -> ModelConfig:
    return ModelConfig(
        code="sql-v3",
        model_name="primary-online-model",
        capability="sql_generate",
        endpoint="https://example.test/v1",
        secret_ref=secret_ref,
    )


def _ok_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": "SELECT 1"}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3},
        },
    )


@pytest.mark.asyncio
async def test_posts_to_compatible_chat_endpoint() -> None:
    transport = _FakeTransport(_ok_response())
    client = LlmClient(transport=transport, kms=LocalKms(environ={}))

    completion = await client.complete(_model(secret_ref=None), "prompt", "sub_1", "q_1")

    request = transport.calls[0]
    assert str(request.url) == "https://example.test/v1/chat/completions"
    assert completion.text == "SELECT 1"
    assert completion.tokens_in == 12
    assert completion.tokens_out == 3


@pytest.mark.asyncio
async def test_bearer_token_from_kms_reference() -> None:
    transport = _FakeTransport(_ok_response())
    kms = LocalKms(environ={"KMS_LLM_SQL_V3": "sk-test-123"})
    client = LlmClient(transport=transport, kms=kms)

    await client.complete(_model(), "prompt", "sub_1", "q_1")

    request = transport.calls[0]
    assert request.headers.get("Authorization") == "Bearer sk-test-123"


@pytest.mark.asyncio
async def test_no_secret_ref_sends_no_auth_header() -> None:
    transport = _FakeTransport(_ok_response())
    client = LlmClient(transport=transport, kms=LocalKms(environ={}))

    await client.complete(_model(secret_ref=None), "prompt", "sub_1", "q_1")

    request = transport.calls[0]
    assert "Authorization" not in request.headers


@pytest.mark.asyncio
async def test_missing_key_is_503_not_empty_header() -> None:
    transport = _FakeTransport(_ok_response())
    client = LlmClient(transport=transport, kms=LocalKms(environ={}))

    with pytest.raises(ApiError) as excinfo:
        await client.complete(_model(), "prompt", "sub_1", "q_1")

    assert excinfo.value.status_code == 503
    assert transport.calls == []


@pytest.mark.asyncio
async def test_falls_back_to_default_base_url() -> None:
    transport = _FakeTransport(_ok_response())
    client = LlmClient(
        transport=transport,
        kms=LocalKms(environ={}),
        default_base_url="https://default.test/v1",
    )
    model = ModelConfig(
        code="sql-v3-lite",
        model_name="lite-model",
        capability="sql_generate",
        endpoint="",
        secret_ref=None,
    )

    await client.complete(model, "prompt", "sub_1", "q_1")

    assert str(transport.calls[0].url) == "https://default.test/v1/chat/completions"


def _truncated_response() -> httpx.Response:
    """推理模型的真实表现：reasoning 吃满预算、content 为空、finish_reason=length。"""
    return httpx.Response(
        200,
        json={
            "choices": [
                {"message": {"role": "assistant", "content": "", "reasoning_content": "先看表…"}, "finish_reason": "length"}
            ],
            "usage": {
                "prompt_tokens": 900,
                "completion_tokens": 1024,
                "completion_tokens_details": {"reasoning_tokens": 1024},
            },
        },
    )


@pytest.mark.asyncio
async def test_truncated_reasoning_raises_token_exhausted_once() -> None:
    """撞上限不能当「上游坏了」重试：温度 0 下重试只会再烧 30s。"""
    transport = _FakeTransport(_truncated_response())
    client = LlmClient(transport=transport, kms=LocalKms(environ={}))

    with pytest.raises(ApiError) as excinfo:
        await client.complete(_model(secret_ref=None), "prompt", "sub_1", "q_1")

    error = excinfo.value
    assert error.status_code == 422
    assert error.code == "MODEL_TOKEN_EXHAUSTED"
    assert len(transport.calls) == 1
    # 失败也要带回用量：否则截断调用的 token 在成本里凭空消失
    assert error.details["reasoning_tokens"] == 1024
    assert error.details["tokens_out"] == 1024


@pytest.mark.asyncio
async def test_reasoning_tokens_and_finish_reason_are_reported() -> None:
    transport = _FakeTransport(
        httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "SELECT 1"}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 40,
                    "completion_tokens_details": {"reasoning_tokens": 30},
                },
            },
        )
    )
    client = LlmClient(transport=transport, kms=LocalKms(environ={}))

    completion = await client.complete(_model(secret_ref=None), "prompt", "sub_1", "q_1")

    assert completion.reasoning_tokens == 30
    assert completion.finish_reason == "stop"
    assert completion.tokens_out == 40


@pytest.mark.asyncio
async def test_default_max_tokens_leaves_room_for_reasoning() -> None:
    """1024 会被推理吃满：默认预算必须给正文留出空间。"""
    transport = _FakeTransport(_ok_response())
    client = LlmClient(transport=transport, kms=LocalKms(environ={}))

    await client.complete(_model(secret_ref=None), "prompt", "sub_1", "q_1")

    body = json.loads(transport.calls[0].content.decode())
    assert body["max_tokens"] >= 4096
