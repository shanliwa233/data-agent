"""模型注册与路由：身份字段（端点/模型名/厂商）只来自 `.env`，代码不写死（AGENTS §7）。

`model_config` 是 `.env` 的镜像（供配置页展示与价格/权重维护），不反向覆盖运行时路由。

路由规则（docs/02 §6.2）：
- 召回表 ≤ 1 且字段 ≤ 6 → `v3-lite`（轻量）；
- 多表 Join 或命中指标 → `v3`（主模型）；
- 主模型不可用 → 降级 `v3-lite`，结果标注 `degraded=true`。

厂商为在线 LLM API（Qwen / DeepSeek / OpenAI 等，OpenAI 兼容协议），项目不自建推理节点；
端点、模型名、provider 由 `.env` 或 `model_config` 注入；代码不内置任何厂商密钥。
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

#: 未注入环境变量时的本地兜底值；真实部署以 `model_config` / `.env` 为准，端点为空时不发起调用。
_DEFAULT_BASE_URL: Final = ""
_DEFAULT_PROVIDER: Final = "qwen"
_DEFAULT_PRIMARY: Final = ""
_DEFAULT_LITE: Final = ""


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
            params={"temperature": 0.0, "top_p": 1.0, "max_tokens": 1024},
            fallback_code=LITE_MODEL,
            provider=provider,
        ),
        ModelConfig(
            code=LITE_MODEL,
            model_name=lite_name,
            capability="sql_generate",
            endpoint=base_url,
            secret_ref="kms://llm/sql-v3-lite",
            params={"temperature": 0.0, "top_p": 1.0, "max_tokens": 1024},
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
