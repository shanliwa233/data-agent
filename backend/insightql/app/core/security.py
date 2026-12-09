"""JWT 验签：本地 JWKS 缓存 + RS256 + iss/aud/exp 强校验，禁止每次请求 introspection。"""

from typing import Any

import jwt
from jwt import PyJWKClient

from app.core.config import Settings
from app.core.errors import ApiError


class JwtVerifier:
    """访问令牌校验器；JWKS 由 PyJWKClient 缓存（默认 5 分钟刷新，未知 kid 会重新拉取）。"""

    def __init__(self, settings: Settings) -> None:
        self._issuer = settings.auth_issuer.rstrip("/")
        self._audience = settings.auth_audience
        self._jwks = PyJWKClient(settings.jwks_url, cache_keys=True, lifespan=300)

    def verify(self, token: str) -> dict[str, Any]:
        """校验签名与声明，失败抛 ApiError：令牌问题 401，JWKS 不可达 503。"""
        try:
            signing_key = self._jwks.get_signing_key_from_jwt(token)
        except jwt.PyJWKClientConnectionError as exc:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心暂不可用，请稍后重试") from exc
        except jwt.PyJWTError as exc:
            raise ApiError(401, "AUTH_REQUIRED", "令牌无法验证，请重新登录") from exc

        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                audience=self._audience,
                issuer=self._issuer,
                options={"require": ["exp", "sub", "iss", "aud"]},
                leeway=30,
            )
        except jwt.PyJWTError as exc:
            raise ApiError(401, "AUTH_REQUIRED", "未登录或令牌已失效") from exc
        return claims
