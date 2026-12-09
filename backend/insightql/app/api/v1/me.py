"""『我是谁、我能干什么』：权限点自助查询。

前端登录后只调这一个接口拿权限点（BFF 代取），不在浏览器里算角色，
也不把 11 个码在前端复制一份当真相——真相始终在认证中心。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_auth, get_authz_client
from app.clients.authz import AuthzClient
from app.core.middleware import AuthContext
from app.core.permissions import ALL_PERMISSIONS
from app.schemas.stats import MyPermissionsOut, PermissionItem

router = APIRouter(prefix="/api/v1", tags=["me"])

_Auth = Annotated[AuthContext, Depends(get_auth)]
_Authz = Annotated[AuthzClient, Depends(get_authz_client)]


@router.get(
    "/me/permissions",
    response_model=MyPermissionsOut,
    summary="当前登录人的权限点（认证中心 batch-check 代取，前端缓存 60s）",
)
async def my_permissions(auth: _Auth, authz: _Authz) -> MyPermissionsOut:
    checks = list(ALL_PERMISSIONS)
    results, policy_hash = await authz.batch_check(auth.sub, checks, auth.token)
    items = [
        PermissionItem(code=code, allowed=allowed)
        for code, allowed in zip(checks, results, strict=True)
    ]
    return MyPermissionsOut(
        sub=auth.sub,
        permissions=items,
        allowed=[item.code for item in items if item.allowed],
        policy_hash=policy_hash,
        ttl=60,
    )
