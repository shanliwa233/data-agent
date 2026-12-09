"""P1-34 OIDC 基础一致性核对：discovery、JWKS、PKCE 强制、令牌、userinfo、introspect。

不是完整 OpenID conformance suite，只覆盖本项目依赖的 6 条链路；每条都打真实
8081，结果写 `docs/eval/w8-oidc-conformance.json`，任一失败退出码 1。
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import secrets
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
AUTH = "http://localhost:8081"
CLIENT_ID = "insightql_web"
CLIENT_SECRET = "dev-only-client-secret"
REDIRECT = "http://localhost:8080/oauth/callback"
SCOPE = "openid profile text2sql.read"


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def login(client: httpx.Client, user: str, password: str) -> tuple[str, str]:
    """走授权码 + PKCE，返回 (access_token, id_token)。"""
    verifier = b64(secrets.token_bytes(48))
    challenge = b64(hashlib.sha256(verifier.encode()).digest())
    response = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT,
            "scope": SCOPE,
            "state": "conformance",
            "nonce": secrets.token_hex(8),
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    location = response.headers.get("location", "")
    for _ in range(3):
        if "/login" not in location:
            break
        page = client.get(location)
        csrf = re.search(r'name="_csrf" value="([^"]+)"', page.text)
        if csrf is None:
            raise RuntimeError("登录页缺少 CSRF 字段")
        response = client.post(
            "/login", data={"username": user, "password": password, "_csrf": csrf.group(1)}
        )
        location = response.headers.get("location", "")
    for _ in range(5):
        if "/oauth/callback" in location:
            break
        location = client.get(location).headers.get("location", "")
    match = re.search(r"code=([^&]+)", location)
    if match is None:
        raise RuntimeError(f"未拿到授权码，最后跳转：{location}")
    token = client.post(
        "/oauth/token",
        auth=(CLIENT_ID, CLIENT_SECRET),
        data={
            "grant_type": "authorization_code",
            "code": match.group(1),
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
        },
    )
    if token.status_code != 200:
        raise RuntimeError(f"换令牌失败：{token.status_code} {token.text}")
    body = token.json()
    return body["access_token"], body.get("id_token", "")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user", default="analyst01")
    parser.add_argument("--password", default="Analyst@12345")
    args = parser.parse_args()

    checks: dict[str, dict[str, object]] = {}
    with httpx.Client(base_url=AUTH, follow_redirects=False, timeout=30) as client:
        discovery = client.get("/.well-known/openid-configuration")
        meta = discovery.json() if discovery.status_code == 200 else {}
        checks["discovery"] = {
            "passed": discovery.status_code == 200
            and meta.get("issuer") == AUTH
            and meta.get("jwks_uri", "").endswith("/.well-known/jwks.json")
            and "S256" in meta.get("code_challenge_methods_supported", []),
            "status": discovery.status_code,
        }

        jwks_response = client.get("/.well-known/jwks.json")
        keys = jwks_response.json().get("keys", []) if jwks_response.status_code == 200 else []
        checks["jwks"] = {
            "passed": jwks_response.status_code == 200
            and bool(keys)
            and all(key.get("kty") == "RSA" and key.get("kid") for key in keys)
            and all("d" not in key for key in keys),
            "status": jwks_response.status_code,
            "key_count": len(keys),
        }

        no_pkce = client.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": CLIENT_ID,
                "redirect_uri": REDIRECT,
                "scope": SCOPE,
                "state": "no-pkce",
            },
        )
        checks["pkce_required"] = {"passed": no_pkce.status_code == 400, "status": no_pkce.status_code}

        try:
            access, id_token = login(client, args.user, args.password)
            checks["authorization_code"] = {"passed": bool(access and id_token), "status": 200}
        except RuntimeError as exc:
            checks["authorization_code"] = {"passed": False, "error": str(exc)}
            access = ""

        if access:
            headers = {"Authorization": f"Bearer {access}"}
            userinfo = client.get("/oauth/userinfo", headers=headers)
            body = userinfo.json() if userinfo.status_code == 200 else {}
            checks["userinfo"] = {
                "passed": userinfo.status_code == 200 and body.get("sub") == "sub_10002",
                "status": userinfo.status_code,
                "sub": body.get("sub"),
            }
            introspect = client.post(
                "/oauth/introspect",
                auth=(CLIENT_ID, CLIENT_SECRET),
                data={"token": access, "token_type_hint": "access_token"},
            )
            introspected = introspect.json() if introspect.status_code == 200 else {}
            checks["introspect"] = {
                "passed": introspect.status_code == 200 and introspected.get("active") is True,
                "status": introspect.status_code,
            }
        else:
            checks["userinfo"] = {"passed": False, "error": "无令牌"}
            checks["introspect"] = {"passed": False, "error": "无令牌"}

    report = {
        "target": AUTH,
        "checks": checks,
        "passed": all(item.get("passed") for item in checks.values()),
    }
    out = ROOT / "docs" / "eval" / "w8-oidc-conformance.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"报告：{out}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())