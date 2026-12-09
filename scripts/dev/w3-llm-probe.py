"""临时连通性探针：用 .env 里的 LLM 配置打一次最小 `/chat/completions`。

只打印状态、模型回片片段与用量；不打印 API Key、不回显完整 Prompt。
用法（在 backend/insightql 下）：`uv run python ../../scripts/dev/w3-llm-probe.py`
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx

INSIGHTQL = Path(__file__).resolve().parents[2] / "backend" / "insightql"
sys.path.insert(0, str(INSIGHTQL))

from app.core.config import get_settings  # noqa: E402
from app.core.kms import LocalKms  # noqa: E402


def _candidates(raw_base: str) -> list[str]:
    parsed = urlparse(raw_base)
    host = parsed.netloc or parsed.path
    variants = [
        f"https://{host}/v1",
        f"https://{host}/compatible-mode/v1",
        f"https://{host}",
    ]
    if raw_base.startswith("http"):
        variants.insert(0, raw_base.rstrip("/"))
    return variants


async def probe(client: httpx.AsyncClient, base: str, key: str, model: str) -> None:
    url = f"{base}/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "只回答数字：1+1=?"}],
        "max_tokens": 256,
        "temperature": 0.1,
    }
    try:
        response = await client.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {key}"},
            timeout=20.0,
        )
    except httpx.HTTPError as exc:
        print(f"[FAIL] {urlparse(url).netloc}{urlparse(url).path} -> 传输错误: {type(exc).__name__}: {exc}")
        return

    if response.status_code not in {200, 201}:
        body = response.text[:300]
        print(f"[FAIL] {urlparse(url).netloc}{urlparse(url).path} -> HTTP {response.status_code}: {body}")
        return

    body = response.json()
    try:
        text = body["choices"][0]["message"]["content"]
        usage = body.get("usage", {})
    except (KeyError, IndexError, TypeError, ValueError):
        print(f"[FAIL] {urlparse(url).netloc}{urlparse(url).path} -> 响应结构异常: {response.text[:300]}")
        return
    print(
        f"[ OK ] {urlparse(url).netloc}{urlparse(url).path} model={body.get('model', model)} "
        f"content={text!r} usage={usage}"
    )


async def main() -> None:
    settings = get_settings()
    kms = LocalKms()
    key = kms.resolve_secret("kms://llm/sql-v3")
    print(f"provider={settings.llm_provider} configured_base={settings.llm_base_url}")
    print(f"primary={settings.llm_primary_model} lite={settings.llm_lite_model}")

    async with httpx.AsyncClient() as client:
        for base in _candidates(settings.llm_base_url):
            for model in (settings.llm_primary_model, settings.llm_lite_model):
                await probe(client, base, key, model)


if __name__ == "__main__":
    asyncio.run(main())
