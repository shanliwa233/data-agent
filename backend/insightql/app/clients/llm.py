"""LLM 调用客户端：OpenAI 兼容接口，超时与降级由模型注册表控制。

对接在线厂商 LLM（Qwen DashScope / DeepSeek / OpenAI 等，OpenAI 兼容协议，
均走 `/chat/completions`），项目不自建推理节点：
- 端点取 `model.endpoint`，缺省回退到 Settings 的 `llm_base_url`；
- API Key 只从 KMS 引用解析（`kms://llm/...` → 环境变量），作为 Bearer 头；
  无 `secret_ref` 视为内网无鉴权，不凭空造密钥；
- 日志只记模型编码与 token 用量，不记 Prompt 原文、补全文与 Key（红线 7、11）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

import httpx

from app.core.errors import ApiError
from app.core.kms import LocalKms
from app.services.model_registry import ModelConfig

_HTTP_TIMEOUT_S: Final = 30.0


@dataclass(frozen=True)
class LlmCompletion:
    text: str
    model_code: str
    tokens_in: int
    tokens_out: int
    degraded: bool = False


class LlmClient:
    """对 OpenAI 兼容推理服务的唯一出口；传输可注入便于测试。"""

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        kms: LocalKms | None = None,
        default_base_url: str | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            timeout=_HTTP_TIMEOUT_S, transport=transport
        )
        self._kms = kms
        self._default_base_url = default_base_url

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self, model: ModelConfig) -> dict[str, str]:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if not model.secret_ref:
            return headers
        if self._kms is None:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "模型凭据解析器未初始化")
        api_key = self._kms.resolve_secret(model.secret_ref)
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    async def complete(
        self,
        model: ModelConfig,
        prompt: str,
        sub: str,
        session_id: str,
        degraded: bool = False,
    ) -> LlmCompletion:
        base = (model.endpoint or self._default_base_url or "").rstrip("/")
        if not base:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "模型端点未配置")
        payload: dict[str, Any] = {
            "model": model.model_name,
            "messages": [{"role": "user", "content": prompt}],
            # 评测与线上同口径：温度 0、top_p 1，让同一题重复跑给出同一条 SQL。
            # 之前的 0.1/0.9 让同一份 30 题在 33%~47% 之间跳，门禁阈值无从谈起。
            "temperature": model.params.get("temperature", 0.0),
            "top_p": model.params.get("top_p", 1.0),
            "max_tokens": model.params.get("max_tokens", 1024),
        }
        for attempt in range(2):
            try:
                response = await self._client.post(
                    f"{base}/chat/completions",
                    json=payload,
                    headers=self._headers(model),
                )
            except httpx.HTTPError as exc:
                raise ApiError(503, "UPSTREAM_UNAVAILABLE", "模型服务暂不可用") from exc
            if response.status_code not in {200, 201}:
                raise ApiError(503, "UPSTREAM_UNAVAILABLE", "模型服务返回异常")
            body = response.json()
            try:
                text = str(body["choices"][0]["message"]["content"])
                usage = body.get("usage", {})
                tokens_in = int(usage.get("prompt_tokens", 0))
                tokens_out = int(usage.get("completion_tokens", 0))
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise ApiError(503, "UPSTREAM_UNAVAILABLE", "模型返回结构不正确") from exc
            if text.strip():
                break
            if attempt == 1:
                raise ApiError(503, "UPSTREAM_UNAVAILABLE", "模型返回为空")
        return LlmCompletion(
            text=text.strip(),
            model_code=model.code,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            degraded=degraded,
        )
