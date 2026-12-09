#!/usr/bin/env python3
"""OIDC 链路探针（P0-30 验收取证，可复跑）。

流程：授权码(PKCE S256) → 登录 → 换令牌 → introspect → 登出 → 校验 refresh 已失效。
输出每一步 HTTP 状态与关键字段；断言失败以非 0 退出。

用法：
    python scripts/dev/oidc_probe.py
    OIDC_USERNAME=analyst01 OIDC_PASSWORD=Analyst@12345 python scripts/dev/oidc_probe.py
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import secrets
import sys

import httpx

BASE = os.environ.get("AUTH_BASE", "http://localhost:8081")
CLIENT_ID = os.environ.get("CLIENT_ID", "insightql_web")
CLIENT_SECRET = os.environ.get("CLIENT_SECRET", "dev-only-client-secret")
REDIRECT_URI = os.environ.get("REDIRECT_URI", "http://localhost:8080/oauth/callback")
USERNAME = os.environ.get("OIDC_USERNAME", "admin")
PASSWORD = os.environ.get("OIDC_PASSWORD", "Admin@12345")


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def main() -> int:
    verifier = b64url(secrets.token_bytes(48))
    challenge = b64url(hashlib.sha256(verifier.encode()).digest())
    client = httpx.Client(base_url=BASE, follow_redirects=False, timeout=8)

    authorize = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT_URI,
            "scope": "openid profile text2sql.read",
            "state": "probe-state",
            "nonce": secrets.token_hex(16),
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    loc = authorize.headers.get("location")
    print(f"[1] authorize -> {authorize.status_code} {loc}")

    # 未登录时跟随到 /login，取 CSRF 后提交账号密码。
    while loc and "/login" in loc:
        login_page = client.get(loc)
        csrf_match = re.search(r'name="_csrf" value="([^"]+)"', login_page.text)
        if not csrf_match:
            print("登录页未找到 _csrf", file=sys.stderr)
            return 2
        csrf = csrf_match.group(1)
        login = client.post(
            "/login",
            data={"username": USERNAME, "password": PASSWORD, "_csrf": csrf},
        )
        loc = login.headers.get("location")
        print(f"[2] login -> {login.status_code} {loc}")

    while loc and "/oauth/callback" not in loc:
        follow = client.get(loc)
        loc = follow.headers.get("location")

    if not loc or "code=" not in loc:
        print(f"未拿到授权码，末跳: {loc}", file=sys.stderr)
        return 2
    code = re.search(r"code=([^&]+)", loc).group(1)

    token_resp = client.post(
        "/oauth/token",
        auth=(CLIENT_ID, CLIENT_SECRET),
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "code_verifier": verifier,
        },
    )
    print(f"[3] token -> {token_resp.status_code}")
    token = token_resp.json()
    if token_resp.status_code != 200 or "access_token" not in token:
        print(token, file=sys.stderr)
        return 2
    access = token["access_token"]
    refresh = token.get("refresh_token")
    print(f"    token_type={token.get('token_type')} expires_in={token.get('expires_in')}")

    intro = client.post(
        "/oauth/introspect", auth=(CLIENT_ID, CLIENT_SECRET), data={"token": access}
    )
    print(f"[4] introspect -> {intro.status_code} {intro.json()}")
    if intro.status_code != 200:
        return 2
    intro_body = intro.json()
    if not intro_body.get("active"):
        print("introspect 未标记 active", file=sys.stderr)
        return 2
    for field in ("sub", "scope", "exp"):
        if field not in intro_body:
            print(f"introspect 缺少字段 {field}", file=sys.stderr)
            return 2

    logout = client.post("/oauth/logout", headers={"Authorization": f"Bearer {access}"})
    print(f"[5] logout -> {logout.status_code}")

    if refresh:
        reuse = client.post(
            "/oauth/token",
            auth=(CLIENT_ID, CLIENT_SECRET),
            data={"grant_type": "refresh_token", "refresh_token": refresh},
        )
        print(f"[6] refresh-after-logout -> {reuse.status_code}（预期 400/401）")
        if reuse.status_code == 200:
            print("登出后 refresh_token 仍可复用，违反单点登出", file=sys.stderr)
            return 2

    print("OK: OIDC 探针通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
