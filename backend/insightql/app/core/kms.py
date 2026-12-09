"""KMS 凭据解析：平台只存 `kms://` 引用，运行时换真实账号口令（红线 7）。

本地没有 KMS，用环境变量替身：`kms://ds/live_dw_ro` → `KMS_DS_LIVE_DW_RO`。
变量值支持两种写法：`用户:口令` 或 JSON `{"user": "...", "password": "..."}`。
切换真 KMS 时只替换本模块实现，`datasource.secret_ref` 不动。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Final

from app.core.errors import ApiError

_SCHEME: Final = "kms://"
_DOTENV: dict[str, str | None] | None = None


def _dotenv_value(key: str) -> str | None:
    """按需读一次 `.env`；缺失或读不到都返回 None，不影响 503 语义。"""
    global _DOTENV
    if _DOTENV is None:
        from dotenv import dotenv_values

        _DOTENV = dict(dotenv_values(".env"))
    return _DOTENV.get(key)


@dataclass(frozen=True)
class Credential:
    """解析后的数据库账号；`__repr__` 不含口令，避免日志泄露。"""

    user: str
    password: str

    def __repr__(self) -> str:
        return f"Credential(user={self.user!r}, password='***')"


def ref_to_env_key(ref: str) -> str:
    """`kms://ds/live_dw_ro` → `KMS_DS_LIVE_DW_RO`；同一映射保证可复现。"""
    if not ref.startswith(_SCHEME):
        raise ApiError(422, "INVALID_ARGUMENT", "凭据引用格式不正确，应为 kms://<域>/<名称>")
    path = ref[len(_SCHEME) :].strip("/")
    if not path or path.count("/") > 1:
        raise ApiError(422, "INVALID_ARGUMENT", "凭据引用格式不正确，应为 kms://<域>/<名称>")
    return "KMS_" + path.replace("/", "_").replace("-", "_").upper()


def parse_secret(raw: str) -> Credential:
    """解析凭据原文：JSON 优先，其次 `用户:口令`。"""
    text = raw.strip()
    if text.startswith("{"):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "凭据内容无法解析，请检查 KMS") from exc
        user = str(payload.get("user", "")).strip()
        password = str(payload.get("password", ""))
        if not user or not password:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "凭据缺少账号或口令")
        return Credential(user=user, password=password)
    user, sep, password = text.partition(":")
    if not sep or not user.strip() or not password:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "凭据格式应为 用户:口令 或 JSON")
    return Credential(user=user.strip(), password=password)


class LocalKms:
    """环境变量替身 KMS；缺失即 503，绝不回退到空口令。

    进程环境变量优先；没有时读 `.env`（与 pydantic-settings 读同一个文件），
    这样 `cp .env.example .env` 后重启即可，不必每次在 shell 里 export。
    """

    def __init__(self, environ: dict[str, str] | None = None) -> None:
        self._environ = environ

    def _read(self, key: str) -> str | None:
        if self._environ is not None:
            return self._environ.get(key)
        import os

        return os.environ.get(key) or _dotenv_value(key)

    def resolve(self, ref: str) -> Credential:
        key = ref_to_env_key(ref)
        raw = self._read(key)
        if not raw:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "数据源凭据不可用，请检查 KMS 配置")
        return parse_secret(raw)

    def resolve_secret(self, ref: str) -> str:
        """解析单个 Bearer 密钥（LLM API Key）：原文即令牌，不拆 `用户:口令`。

        缺失即 503，不回退空串；调用方负责把它放进 Authorization 头，不写日志。
        """
        key = ref_to_env_key(ref)
        raw = self._read(key)
        if not raw:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "模型 API Key 不可用，请检查 KMS 配置")
        return raw.strip()
