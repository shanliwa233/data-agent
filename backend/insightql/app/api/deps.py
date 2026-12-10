"""FastAPI 依赖：已验签上下文、鉴权客户端、数据源服务、权限点拦截。"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.authz import AuthzClient
from app.core.errors import ApiError
from app.core.middleware import AuthContext
from app.core.permissions import PERMISSION_ADMIN
from app.retrieval.service import RecallEngine
from app.services.ask_service import AskService
from app.services.datasources import DatasourceService
from app.services.semantic_service import SemanticService


def get_auth(request: Request) -> AuthContext:
    auth: AuthContext | None = getattr(request.state, "auth", None)
    if auth is None:
        raise ApiError(401, "AUTH_REQUIRED", "未登录或令牌缺失")
    return auth


def get_authz_client(request: Request) -> AuthzClient:
    client: AuthzClient | None = getattr(request.app.state, "authz", None)
    if client is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "鉴权客户端未初始化")
    return client


def get_datasource_service(request: Request) -> DatasourceService:
    service: DatasourceService | None = getattr(request.app.state, "datasource_service", None)
    if service is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "数据源服务未初始化")
    return service


def get_ask_service(request: Request) -> AskService:
    service: AskService | None = getattr(request.app.state, "ask_service", None)
    if service is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "问数服务未初始化")
    return service


def get_semantic_service(request: Request) -> SemanticService:
    service: SemanticService | None = getattr(request.app.state, "semantic_service", None)
    if service is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "语义层服务未初始化")
    return service


def get_recall_engine(request: Request) -> RecallEngine:
    engine: RecallEngine | None = getattr(request.app.state, "recall_engine", None)
    if engine is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "召回引擎未初始化")
    return engine


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """请求级会话：只给轻量管理接口用，复杂流程仍走服务层自持会话。"""
    factory = getattr(request.app.state, "sessionmaker", None)
    if factory is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "数据库会话未初始化")
    async with factory() as session:
        yield session


async def is_admin(request: Request, auth: AuthContext) -> bool:
    """判断是否管理员：仍然只问认证中心，不读角色名、不看前端标记。"""
    client = get_authz_client(request)
    results, _ = await client.batch_check(auth.sub, [PERMISSION_ADMIN], auth.token)
    return bool(results[0])


def require_permission(code: str) -> Callable[[Request], Awaitable[AuthContext]]:
    """权限点拦截：只认认证中心结果，失败 403 并附 policy_hash，不猜角色。"""

    async def dependency(request: Request) -> AuthContext:
        auth = get_auth(request)
        client = get_authz_client(request)
        results, policy_hash = await client.batch_check(auth.sub, [code], auth.token)
        if not results[0]:
            raise ApiError(
                403,
                "AUTHZ_DENIED",
                f"缺少权限点 {code}",
                details={"policy_hash": policy_hash, "permission": code},
            )
        return auth

    return dependency
