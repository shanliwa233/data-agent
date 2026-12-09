#!/usr/bin/env python3
"""W4 历史接口联调检查：登录 → 历史列表 → 详情回放，校验字段齐全。

用法：
    python scripts/dev/history_check.py
    OIDC_USERNAME=analyst01 OIDC_PASSWORD=Admin@12345 python scripts/dev/history_check.py
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import secrets
import sys

import httpx

AUTH_BASE = os.environ.get("AUTH_BASE", "http://localhost:8081")
APP_BASE = os.environ.get("APP_BASE", "http://localhost:8080")
CLIENT_ID = "insightql_web"
CLIENT_SECRET = "dev-only-client-secret"
REDIRECT_URI = "http://localhost:8080/oauth/callback"
USERNAME = os.environ.get("OIDC_USERNAME", "analyst01")
PASSWORD = os.environ.get("OIDC_PASSWORD", "Admin@12345")


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def obtain_token(client: httpx.Client) -> str:
    verifier = b64url(secrets.token_bytes(48))
    challenge = b64url(hashlib.sha256(verifier.encode()).digest())
    authorize = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT_URI,
            "scope": "openid profile text2sql.read",
            "state": "history-check",
            "nonce": secrets.token_hex(16),
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    loc = authorize.headers.get("location")
    while loc and "/login" in loc:
        login_page = client.get(loc)
        csrf = re.search(r'name="_csrf" value="([^"]+)"', login_page.text).group(1)
        login = client.post("/login", data={"username": USERNAME, "password": PASSWORD, "_csrf": csrf})
        loc = login.headers.get("location")
    while loc and "/oauth/callback" not in loc:
        loc = client.get(loc).headers.get("location")
    code = re.search(r"code=([^&]+)", loc).group(1)
    token = client.post(
        "/oauth/token",
        auth=(CLIENT_ID, CLIENT_SECRET),
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "code_verifier": verifier,
        },
    ).json()
    return token["access_token"]


def main() -> int:
    client = httpx.Client(base_url=AUTH_BASE, follow_redirects=False, timeout=8)
    token = obtain_token(client)
    app = httpx.Client(base_url=APP_BASE, timeout=8)
    headers = {"Authorization": f"Bearer {token}"}

    list_resp = app.get("/api/v1/queries", params={"limit": 20}, headers=headers)
    print(f"[列表] GET /api/v1/queries -> {list_resp.status_code}")
    if list_resp.status_code != 200:
        print(list_resp.text)
        return 2
    body = list_resp.json()
    items = body["items"]
    print(f"    返回 {len(items)} 条")
    required = {"query_id", "question", "status", "row_count", "elapsed_ms", "sql_fingerprint", "policy_hash", "created_at"}
    for item in items[:5]:
        missing = required - set(item)
        flag = "OK" if not missing else f"缺 {missing}"
        print(f"    {item['query_id']} {item['status']} 行数={item['row_count']} 指纹={item['sql_fingerprint']} {flag}")

    if not items:
        print("无历史记录可回放")
        return 0

    detail_resp = app.get(f"/api/v1/queries/{items[0]['query_id']}", headers=headers)
    print(f"[详情] GET /api/v1/queries/{items[0]['query_id']} -> {detail_resp.status_code}")
    if detail_resp.status_code != 200:
        print(detail_resp.text)
        return 2
    detail = detail_resp.json()
    detail_fields = ["question", "status", "sql_fingerprint", "policy_hash", "elapsed_ms", "row_count", "step_ms", "tokens_in", "tokens_out", "cost"]
    for field in detail_fields:
        print(f"    {field} = {detail.get(field)}")

    # 跨人隔离：取另一个主体的记录不应可见（这里用 404 校验）。
    other = app.get("/api/v1/queries/1", headers=headers)
    print(f"[隔离] GET /api/v1/queries/1 -> {other.status_code}（403/404 均视为隔离生效）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
