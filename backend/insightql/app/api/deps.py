"""FastAPI 依赖：从 request.state 取已验签上下文。"""

from fastapi import Request

from app.core.errors import ApiError
from app.core.middleware import AuthContext


def get_auth(request: Request) -> AuthContext:
    auth: AuthContext | None = getattr(request.state, "auth", None)
    if auth is None:
        raise ApiError(401, "AUTH_REQUIRED", "未登录或令牌缺失")
    return auth
