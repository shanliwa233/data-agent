"""BFF 会话端点：后端完成授权码 + PKCE。

access_token 只回前端内存，refresh_token 进 HttpOnly Cookie。
前端不接触 client_secret，也不把令牌写进 localStorage/sessionStorage（红线 6）。
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from app.core.config import Settings, get_settings
from app.core.errors import ApiError

router = APIRouter(prefix="/oauth", tags=["bff-session"])

_UNAUTHORIZED_MESSAGE = "登录已过期，请重新登录"


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


async def _post_token(settings: Settings, payload: dict[str, str]) -> dict[str, Any]:
    """服务端用 client_secret 换令牌；失败统一折叠成对外错误码，不回显认证中心原始报错。"""
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            settings.token_url,
            data=payload,
            auth=httpx.BasicAuth(
                settings.auth_client_id, settings.auth_client_secret.get_secret_value()
            ),
            headers={"Accept": "application/json"},
        )
    if response.status_code >= 400:
        raise ApiError(401, "AUTH_REQUIRED", _UNAUTHORIZED_MESSAGE)
    body: dict[str, Any] = response.json()
    if "access_token" not in body:
        raise ApiError(401, "AUTH_REQUIRED", _UNAUTHORIZED_MESSAGE)
    return body


async def _fetch_userinfo(settings: Settings, access_token: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(
            settings.userinfo_url,
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        )
    if response.status_code >= 400:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心暂不可用，请稍后重试")
    body: dict[str, Any] = response.json()
    return body


def _set_session_cookie(response: Response, settings: Settings, refresh_token: str) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=refresh_token,
        max_age=settings.refresh_ttl_seconds,
        path="/oauth",
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )


def _clear_cookie(response: Response, settings: Settings, name: str) -> None:
    response.delete_cookie(key=name, path="/oauth", samesite="lax", secure=settings.cookie_secure)


def _login_failed(settings: Settings) -> RedirectResponse:
    """回调是浏览器导航：换令牌失败要回登录页给人话，不能把 401 JSON 甩在地址栏。

    认证中心不可用、授权码过期重放、客户端凭据错配都会走到这里；页面上只留
    「登录没有完成」，具体原因进日志与审计，不把上游报文透给用户。
    """
    response = RedirectResponse(f"{settings.console_url}/?login=failed", status_code=303)
    _clear_cookie(response, settings, settings.pkce_cookie_name)
    _clear_cookie(response, settings, settings.state_cookie_name)
    return response


@router.get("/login", summary="跳转认证中心（PKCE S256）")
def login() -> RedirectResponse:
    settings = get_settings()
    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(24)
    params = {
        "response_type": "code",
        "client_id": settings.auth_client_id,
        "redirect_uri": settings.auth_redirect_uri,
        "scope": settings.oauth_scope,
        "state": state,
        "nonce": secrets.token_urlsafe(16),
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    }
    response = RedirectResponse(f"{settings.authorize_url}?{urlencode(params)}", status_code=302)
    response.set_cookie(
        settings.pkce_cookie_name,
        verifier,
        max_age=600,
        path="/oauth",
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    response.set_cookie(
        settings.state_cookie_name,
        state,
        max_age=600,
        path="/oauth",
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    return response


@router.get("/callback", summary="授权码回调：换令牌并建立会话")
async def callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    settings = get_settings()
    if error:
        return RedirectResponse(f"{settings.console_url}/?login=denied", status_code=303)

    verifier = request.cookies.get(settings.pkce_cookie_name)
    expected_state = request.cookies.get(settings.state_cookie_name)
    if not code or not verifier or not state or state != expected_state:
        # 参数失效同样回登录页：浏览器地址栏里出现一段 JSON 是最差的提示方式
        return _login_failed(settings)

    try:
        tokens = await _post_token(
            settings,
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": settings.auth_redirect_uri,
                "code_verifier": verifier,
            },
        )
    except ApiError:
        return _login_failed(settings)
    refresh_token = tokens.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token:
        return _login_failed(settings)

    response = RedirectResponse(f"{settings.console_url}/dashboard?login=ok", status_code=303)
    _set_session_cookie(response, settings, refresh_token)
    _clear_cookie(response, settings, settings.pkce_cookie_name)
    _clear_cookie(response, settings, settings.state_cookie_name)
    return response


@router.post("/refresh", summary="刷新令牌（refresh 轮换，旧 refresh 由认证中心作废）")
async def refresh(request: Request) -> JSONResponse:
    settings = get_settings()
    refresh_token = request.cookies.get(settings.refresh_cookie_name)
    if not refresh_token:
        raise ApiError(401, "AUTH_REQUIRED", _UNAUTHORIZED_MESSAGE)

    tokens = await _post_token(
        settings,
        {"grant_type": "refresh_token", "refresh_token": refresh_token},
    )
    new_refresh = tokens.get("refresh_token")
    if not isinstance(new_refresh, str) or not new_refresh:
        raise ApiError(401, "AUTH_REQUIRED", _UNAUTHORIZED_MESSAGE)

    profile = await _fetch_userinfo(settings, str(tokens["access_token"]))
    response = JSONResponse(
        {
            "access_token": tokens["access_token"],
            "token_type": "Bearer",
            "expires_in": tokens.get("expires_in"),
            "sub": profile.get("sub"),
            "name": profile.get("name"),
            "org_path": profile.get("org_path"),
            "scope": tokens.get("scope"),
        }
    )
    _set_session_cookie(response, settings, new_refresh)
    return response


@router.post("/logout", status_code=204, summary="退出登录：吊销令牌并清 Cookie")
async def logout(
    authorization: str | None = Header(default=None),
) -> Response:
    settings = get_settings()
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() == "bearer" and token:
            async with httpx.AsyncClient(timeout=5.0) as client:
                await client.post(
                    settings.logout_url,
                    headers={"Authorization": f"Bearer {token}"},
                )
    response = Response(status_code=204)
    _clear_cookie(response, settings, settings.refresh_cookie_name)
    return response
