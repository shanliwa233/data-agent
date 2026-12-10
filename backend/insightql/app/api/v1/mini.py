"""小程序端接口：登录与结果卡。

只做两件事，其余（问数、看板、订阅）复用既有 `/api/v1/*`——小程序不是第二套后端。

- `POST /api/v1/mp/login`：微信 code 或账号密码换令牌。前者当前受认证中心 grant 缺失限制。
- `GET /api/v1/mp/queries/{query_id}/card`：按 query_id 回看结果卡，只能看自己的。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_auth, get_session, require_permission
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.core.kms import LocalKms
from app.core.middleware import AuthContext
from app.core.permissions import PERMISSION_CHAT_ASK
from app.repositories import mini as mini_repo
from app.schemas.mini import MpCardOut, MpLoginOut
from app.services import mp_login

router = APIRouter(prefix="/api/v1/mp", tags=["mini"])

_Auth = Annotated[AuthContext, Depends(get_auth)]
_Session = Annotated[AsyncSession, Depends(get_session)]
_AskAuth = Annotated[AuthContext, Depends(require_permission(PERMISSION_CHAT_ASK))]


class MpLoginIn(BaseModel):
    """登录入参：`channel=wechat` 时带 `code`，`channel=dev` 时带账号口令。"""

    channel: str = Field(default="wechat", pattern="^(wechat|dev)$")
    code: str | None = Field(default=None, max_length=256)
    username: str | None = Field(default=None, max_length=64)
    password: str | None = Field(default=None, max_length=128)


def _kms(request: Request) -> LocalKms:
    kms: LocalKms | None = getattr(request.app.state, "kms", None)
    if kms is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "凭据服务未初始化")
    return kms


def _settings() -> Settings:
    return get_settings()


class MpRefreshIn(BaseModel):
    """刷新入参：refresh_token 只由客户端保管（小程序无 HttpOnly Cookie）。"""

    refresh_token: str = Field(min_length=16, max_length=512)


@router.post(
    "/login",
    response_model=MpLoginOut,
    summary="小程序登录：微信 code 换令牌（未开通时 503）/ 本地账号密码换令牌",
)
async def mp_login_endpoint(
    payload: MpLoginIn, request: Request, session: _Session
) -> MpLoginOut:
    settings = _settings()
    if payload.channel == "dev":
        if not settings.mp_dev_login:
            raise ApiError(
                403,
                "AUTHZ_DENIED",
                "小程序本地登录未开启（MP_DEV_LOGIN=false），请使用微信登录",
            )
        if not payload.username or not payload.password:
            raise ApiError(422, "INVALID_ARGUMENT", "请填写账号与口令")
        result = await mp_login.password_login(
            settings, username=payload.username, password=payload.password
        )
        return MpLoginOut(**result.as_dict())

    if not payload.code:
        raise ApiError(422, "INVALID_ARGUMENT", "缺少微信登录凭证 code")
    appid, secret = mp_login.wechat_secret(settings, _kms(request))
    openid = await mp_login.exchange_openid(appid, secret, payload.code)
    subject = await mini_repo.find_subject_by_openid(session, openid)
    await session.commit()
    if not subject:
        raise ApiError(
            403,
            "AUTHZ_DENIED",
            "该微信未绑定账号，请先在电脑端「我的」页绑定后再登录",
        )
    # 认证中心尚无「小程序 code → 用户令牌」的 grant，绑定成功也发不出令牌。
    # 这里显式失败而不是伪造令牌：小程序登录不能绕过认证中心（红线 2）。
    raise ApiError(
        503,
        "UPSTREAM_UNAVAILABLE",
        "微信登录暂不可用：认证中心尚未支持小程序令牌换取，请先用账号登录",
    )


@router.post(
    "/refresh",
    response_model=MpLoginOut,
    summary="小程序刷新令牌（refresh 轮换，旧 refresh 由认证中心作废）",
)
async def mp_refresh(payload: MpRefreshIn) -> MpLoginOut:
    result = await mp_login.refresh(_settings(), payload.refresh_token)
    return MpLoginOut(**result.as_dict())


@router.get(
    "/queries/{query_id}/card",
    response_model=MpCardOut,
    summary="结果卡回看（仅本人、仅 TTL 内；分享打开时用它）",
)
async def query_card(
    query_id: str, auth: _AskAuth, session: _Session
) -> MpCardOut:
    snapshot = await mini_repo.load_snapshot(
        session,
        query_id=query_id,
        subject_id=auth.sub,
        ttl_days=_settings().mp_card_ttl_days,
    )
    if snapshot is None:
        raise ApiError(
            404,
            "QUERY_NOT_FOUND",
            "结果已过期或不属于当前账号，请重新提问",
        )
    return MpCardOut(
        query_id=snapshot.query_id,
        question=snapshot.question,
        headline=snapshot.headline,
        columns=snapshot.columns,
        rows=snapshot.rows,
        chart=snapshot.chart,
        total_rows=snapshot.total_rows,
        truncated=snapshot.total_rows > len(snapshot.rows),
        created_at=snapshot.created_at,
    )