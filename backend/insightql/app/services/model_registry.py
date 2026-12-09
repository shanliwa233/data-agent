"""模型注册与路由：配置只来自 `model_config`，代码不写死模型名/端点（AGENTS §7）。

路由规则（docs/02 §6.2）：
- 召回表 ≤ 1 且字段 ≤ 6 → `v3-lite`（轻量）；
- 多表 Join 或命中指标 → `v3`（主模型）；
- 主模型不可用 → 降级 `v3-lite`，结果标注 `degraded=true`。

厂商为 OpenAI 兼容接口（Qwen / DeepSeek / OpenAI / 自建 vLLM 均可），端点、模型名、
provider 由 `.env` 或 `model_config` 注入；代码不内置任何厂商密钥。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final

from app.core.errors import ApiError

PRIMARY_MODEL: Final = "sql-v3"
LITE_MODEL: Final = "sql-v3-lite"

#: 简单查询阈值：表 ≤ 1 且列 ≤ 6 走轻量模型。
SIMPLE_TABLES: Final = 1
SIMPLE_COLUMNS: Final = 6

#: 未注入环境变量时的本地兜底值；真实部署以 `model_config` / `.env` 为准。
_DEFAULT_BASE_URL: Final = "http://localhost:8000/v1"
_DEFAULT_PROVIDER: Final = "vllm"
_DEFAULT_PRIMARY: Final = "qwen2.5-coder-32b-instruct"
_DEFAULT_LITE: Final = "qwen2.5-coder-7b-instruct"


@dataclass(frozen=True)
class ModelConfig:
    """一条模型注册记录；Key 只存 KMS 引用，明文不进这里。"""

    code: str
    model_name: str
    capability: str
    endpoint: str
    secret_ref: str | None
    params: dict[str, Any] = field(default_factory=dict)
    timeout_ms: int = 30_000
    status: str = "active"
    fallback_code: str | None = None
    provider: str = "openai"


def default_models(
    *,
    base_url: str = _DEFAULT_BASE_URL,
    provider: str = _DEFAULT_PROVIDER,
    primary_model: str = _DEFAULT_PRIMARY,
    lite_model: str = _DEFAULT_LITE,
) -> list[ModelConfig]:
    """本地兜底注册：真实环境由 DB `model_config` 覆盖，结构保持一致。

    主/轻量模型名为空时回退内置兜底名；端点与厂商由调用方（Settings / DB）注入。
    """
    primary_name = primary_model or _DEFAULT_PRIMARY
    lite_name = lite_model or _DEFAULT_LITE
    return [
        ModelConfig(
            code=PRIMARY_MODEL,
            model_name=primary_name,
            capability="sql_generate",
            endpoint=base_url,
            secret_ref="kms://llm/sql-v3",
            params={"temperature": 0.1, "top_p": 0.9, "max_tokens": 1024},
            fallback_code=LITE_MODEL,
            provider=provider,
        ),
        ModelConfig(
            code=LITE_MODEL,
            model_name=lite_name,
            capability="sql_generate",
            endpoint=base_url,
            secret_ref="kms://llm/sql-v3-lite",
            params={"temperature": 0.1, "top_p": 0.9, "max_tokens": 1024},
            fallback_code=None,
            provider=provider,
        ),
    ]


class ModelRegistry:
    """按能力取模型、按复杂度路由、沿 `fallback_code` 降级。"""

    def __init__(self, models: list[ModelConfig]) -> None:
        self._models = {model.code: model for model in models}

    def get(self, code: str) -> ModelConfig:
        model = self._models.get(code)
        if model is None or model.status != "active":
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "模型配置不可用")
        return model

    def route(self, table_count: int, column_count: int, hit_metric: bool) -> ModelConfig:
        """按召回规模与是否命中指标选主模型。"""
        simple = (
            table_count <= SIMPLE_TABLES
            and column_count <= SIMPLE_COLUMNS
            and not hit_metric
        )
        return self.get(LITE_MODEL if simple else PRIMARY_MODEL)

    def fallback(self, primary: ModelConfig) -> ModelConfig | None:
        """沿注册的降级链取下一跳；无降级链返回 None（人工兜底，不静默放行）。"""
        if primary.fallback_code is None:
            return None
        candidate = self._models.get(primary.fallback_code)
        if candidate is None or candidate.status != "active":
            return None
        return candidate
