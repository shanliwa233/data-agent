"""小程序登录：微信 code 换 openid，再换成平台令牌。

两条通道，一条是目标形态、一条是过渡：

- `wechat`：`jscode2session` 换 openid → 查 `mp_binding` → 拿 `sub`。认证中心目前只有
  授权码 + PKCE，没有「小程序 code → 用户令牌」的 grant，所以即使绑定成功，这里也只能
  返回 503 并说明缺口；**不伪造令牌**，也不把 `sub` 当成已登录。
- `dev`：本地与体验版用账号密码走后端侧的授权码 + PKCE 舞蹈，拿到的令牌与 Web 同源，
  用来把 5 屏跑通。正式环境 `MP_DEV_LOGIN=false`，这条通道必须关闭。

小程序没有 HttpOnly Cookie 可用（红线 6 的例外只有这一处）：access_token 只留内存，
refresh_token 落 `uni.setStorage`，退出即清。
"""

from __future__ import annotations

import base64
import hashlib
import re
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from app.core.config import Settings
from app.core.errors import ApiError
from app.core.kms import LocalKms

_CSRF = re.compile(r'name="_csrf"\s+value="([^"]+)"')
_CODE = re.compile(r"[?&]code=([^&]+)")
_MAX_HOPS = 6
_TIMEOUT = 10.0


@dataclass(frozen=True)
class LoginResult:
    channel: str
    access_token: str
    refresh_token: str
    expires_in: int
    sub: str
    name: str
    org_path: str
    scope: str

    def as_dict(self) -> dict[str, object]:
        return {
            "channel": self.channel,
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "token_type": "Bearer",
            "expires_in": self.expires_in,
            "sub": self.sub,
            "name": self.name,
            "org_path": self.org_path,
            "scope": self.scope,
        }


def _s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def wechat_secret(settings: Settings, kms: LocalKms) -> tuple[str, str]:
    """取 appid 与 secret；任一缺失都按「未接入」处理，登录直接 503。"""
    if not settings.mp_appid:
        raise ApiError(
            503,
            "UPSTREAM_UNAVAILABLE",
            "小程序登录暂不可用：未配置微信 appid（MP_APPID），请先用账号登录",
        )
    return settings.mp_appid, kms.resolve_secret(settings.mp_secret_ref)


async def exchange_openid(appid: str, secret: str, code: str) -> str:
    """`jscode2session` 换 openid；微信返回错误码时转成 401，不把 errmsg 原样透给前端。"""
    params = {
        "appid": appid,
        "secret": secret,
        "js_code": code,
        "grant_type": "authorization_code",
    }
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.get(
            "https://api.weixin.qq.com/sns/jscode2session", params=params
        )
    if response.status_code != 200:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "微信登录服务暂时不可用，请稍后再试")
    payload = response.json()
    openid = payload.get("openid")
    if not isinstance(openid, str) or not openid:
        raise ApiError(401, "AUTH_REQUIRED", "微信登录凭证已失效，请重新进入小程序")
    return openid


async def password_login(
    settings: Settings, *, username: str, password: str
) -> LoginResult:
    """后端侧授权码 + PKCE：等价于浏览器登录，只是把表单提交搬到服务端。"""
    verifier = secrets.token_urlsafe(48)[:64]
    state = secrets.token_urlsafe(16)
    params = {
        "response_type": "code",
        "client_id": settings.auth_client_id,
        "redirect_uri": settings.auth_redirect_uri,
        "scope": settings.oauth_scope,
        "state": state,
        "nonce": secrets.token_hex(8),
        "code_challenge": _s256(verifier),
        "code_challenge_method": "S256",
    }
    authorize = f"{settings.authorize_url}?{urlencode(params)}"

    async with httpx.AsyncClient(follow_redirects=False, timeout=_TIMEOUT) as client:
        response = await client.get(authorize)
        if response.status_code not in (301, 302, 303):
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心未响应，请稍后再试")
        location = response.headers.get("location", "")
        if "/login" in location:
            page = await client.get(_absolute(settings, location))
            match = _CSRF.search(page.text)
            if not match:
                raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心登录页异常，请稍后再试")
            form = await client.post(
                f"{settings.auth_issuer.rstrip('/')}/login",
                data={"username": username, "password": password, "_csrf": match.group(1)},
            )
            if form.status_code not in (301, 302, 303):
                raise ApiError(401, "AUTH_REQUIRED", "账号或口令不正确")
            location = form.headers.get("location", "")
            # Spring Security 口令错误也会 302，只是跳回 /login?error——这里必须自己识别，
            # 否则用户看到的是含糊的「登录未完成」。
            if "error" in location:
                raise ApiError(401, "AUTH_REQUIRED", "账号或口令不正确")

        code = ""
        for _ in range(_MAX_HOPS):
            if "/oauth/callback" in location:
                match = _CODE.search(location)
                code = match.group(1) if match else ""
                break
            if not location or "/login" in location:
                break
            step = await client.get(_absolute(settings, location))
            location = step.headers.get("location", "")
        if not code:
            raise ApiError(401, "AUTH_REQUIRED", "登录未完成，请重试")

    tokens = await _post_token(
        settings,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": settings.auth_redirect_uri,
            "code_verifier": verifier,
        },
    )
    access = tokens.get("access_token")
    refresh = tokens.get("refresh_token")
    if not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh:
        raise ApiError(401, "AUTH_REQUIRED", "认证中心未返回完整令牌")
    profile = await _userinfo(settings, access)
    return LoginResult(
        channel="dev",
        access_token=access,
        refresh_token=refresh,
        expires_in=int(tokens.get("expires_in") or 0),
        sub=str(profile.get("sub") or ""),
        name=str(profile.get("name") or ""),
        org_path=str(profile.get("org_path") or ""),
        scope=str(tokens.get("scope") or ""),
    )


async def refresh(settings: Settings, refresh_token: str) -> LoginResult:
    """refresh 轮换：小程序没有 HttpOnly Cookie，refresh 只能由客户端显式提交。"""
    tokens = await _post_token(
        settings, {"grant_type": "refresh_token", "refresh_token": refresh_token}
    )
    access = tokens.get("access_token")
    new_refresh = tokens.get("refresh_token")
    if (
        not isinstance(access, str)
        or not access
        or not isinstance(new_refresh, str)
        or not new_refresh
    ):
        raise ApiError(401, "AUTH_REQUIRED", "登录已过期，请重新登录")
    profile = await _userinfo(settings, access)
    return LoginResult(
        channel="refresh",
        access_token=access,
        refresh_token=new_refresh,
        expires_in=int(tokens.get("expires_in") or 0),
        sub=str(profile.get("sub") or ""),
        name=str(profile.get("name") or ""),
        org_path=str(profile.get("org_path") or ""),
        scope=str(tokens.get("scope") or ""),
    )


async def _post_token(settings: Settings, payload: dict[str, str]) -> dict[str, object]:
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.post(
            settings.token_url,
            data=payload,
            auth=(settings.auth_client_id, settings.auth_client_secret.get_secret_value()),
        )
    if response.status_code != 200:
        raise ApiError(401, "AUTH_REQUIRED", "令牌换取失败，请重新登录")
    return dict(response.json())


async def _userinfo(settings: Settings, access_token: str) -> dict[str, object]:
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.get(
            settings.userinfo_url, headers={"Authorization": f"Bearer {access_token}"}
        )
    if response.status_code != 200:
        raise ApiError(401, "AUTH_REQUIRED", "用户信息获取失败，请重新登录")
    return dict(response.json())


def _absolute(settings: Settings, location: str) -> str:
    if location.startswith("http"):
        return location
    return f"{settings.auth_issuer.rstrip('/')}{location}"