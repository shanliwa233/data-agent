"""走生产装配路径复验 LLM：Settings → 注册表 → KMS → LlmClient。

不连 DB/认证，只验证模型端点、Key 解析、降级链在真实装配下能出片。
只打印回片文本与 token 用量，不打印 Key 与完整 Prompt。
用法（在 backend/insightql 下）：`uv run python ../../scripts/dev/w3-llm-stack-check.py`
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

INSIGHTQL = Path(__file__).resolve().parents[2] / "backend" / "insightql"
sys.path.insert(0, str(INSIGHTQL))

from app.clients.llm import LlmClient  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.kms import LocalKms  # noqa: E402
from app.services.model_registry import (  # noqa: E402
    PRIMARY_MODEL,
    ModelRegistry,
    default_models,
)


async def main() -> None:
    settings = get_settings()
    kms = LocalKms()
    models = default_models(
        base_url=settings.llm_base_url,
        provider=settings.llm_provider,
        primary_model=settings.llm_primary_model,
        lite_model=settings.llm_lite_model,
    )
    registry = ModelRegistry(models)
    llm = LlmClient(kms=kms, default_base_url=settings.llm_base_url)

    primary = registry.get(PRIMARY_MODEL)
    print(f"primary: code={primary.code} endpoint={primary.endpoint} model={primary.model_name}")
    completion = await llm.complete(
        primary, "只回答一个数字：1+1 等于几？", "sub_probe", "probe-1"
    )
    print(
        f"回片: text={completion.text!r} model_code={completion.model_code} "
        f"tokens_in={completion.tokens_in} tokens_out={completion.tokens_out} degraded={completion.degraded}"
    )

    fallback = registry.fallback(primary)
    assert fallback is not None
    print(f"降级链: {primary.code} -> {fallback.code} ({fallback.model_name})")


if __name__ == "__main__":
    asyncio.run(main())
