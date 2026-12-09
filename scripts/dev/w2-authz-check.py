"""W2 评审点自动化：策略改了，平台 60s 内必须跟着变。

链路：analyst 取 data-scope → 管理员 PATCH 策略 region 华东→华南 → 平台立即再取
（验证 policy.changed webhook 清掉了平台缓存，而不是等 TTL 自然过期）。

用法（在 backend/insightql 下）：uv run python ../../scripts/dev/w2-authz-check.py
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import time

import httpx

AUTH = os.environ.get("AUTH_BASE", "http://localhost:8081")
PLATFORM = os.environ.get("PLATFORM_BASE", "http://localhost:8080")
CLIENT = "insightql_web"
SECRET = "dev-only-client-secret"
REDIRECT = "http://localhost:8080/oauth/callback"
SCOPE = "openid profile text2sql.read"
PASSWORD = "Admin@12345"
DATASOURCE_ID = 1
POLICY_ID = 1

failures: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail else ""))
    if not ok:
        failures.append(label)


def login(username: str) -> str:
    """走一遍授权码 + PKCE，拿用户访问令牌（aud=text2sql）。"""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode().rstrip("=")
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    with httpx.Client(follow_redirects=False, timeout=10) as client:
        resp = client.get(
            f"{AUTH}/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": CLIENT,
                "redirect_uri": REDIRECT,
                "scope": SCOPE,
                "state": "w2-check",
                "nonce": secrets.token_hex(6),
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            },
        )
        login_url = resp.headers.get("location", "")
        page = client.get(login_url).text
        marker = 'name="_csrf" value="'
        csrf = page.split(marker, 1)[1].split('"', 1)[0]
        resp = client.post(
            f"{AUTH}/login",
            data={"username": username, "password": PASSWORD, "_csrf": csrf},
        )
        url = resp.headers.get("location", "")
        for _ in range(5):
            if "code=" in url:
                break
            resp = client.get(url)
            url = resp.headers.get("location", "")
        code = url.split("code=", 1)[1].split("&", 1)[0]
        token = client.post(
            f"{AUTH}/oauth/token",
            auth=(CLIENT, SECRET),
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT,
                "code_verifier": verifier,
            },
        )
        token.raise_for_status()
        return str(token.json()["access_token"])


def scope_of(token: str) -> httpx.Response:
    return httpx.get(
        f"{PLATFORM}/api/v1/datasources/{DATASOURCE_ID}/scope",
        headers={"Authorization": f"Bearer {token}"},
        timeout=10,
    )


def main() -> int:
    analyst = login("analyst01")
    admin = login("admin")

    before = scope_of(analyst)
    check("平台 scope 返回 200", before.status_code == 200, str(before.status_code))
    body = before.json()
    print("  before:", {k: body.get(k) for k in ("tables", "row_filter", "deny_columns")})
    check("行级条件是华东", "华东" in (body.get("row_filter") or ""), body.get("row_filter") or "")
    check("城市等级列被禁", "city_level" in body.get("deny_columns", []))
    check("昵称脱敏为 name", body.get("mask_columns", {}).get("nickname") == "name")
    check("policy_hash 为 8 位", len(body.get("policy_hash") or "") == 8, body.get("policy_hash", ""))
    hash_before = body.get("policy_hash")

    # 权限点：analyst 没有 datasource:manage，admin 有
    resp = httpx.post(
        f"{AUTH}/api/v1/authz/batch-check",
        headers={"Authorization": f"Bearer {analyst}"},
        json={"sub": "sub_10002", "app": "text2sql",
              "checks": ["text2sql:chat:ask", "text2sql:datasource:manage"]},
        timeout=10,
    )
    check("batch-check 200", resp.status_code == 200, str(resp.status_code))
    results = resp.json().get("results", [])
    check("analyst 有权问数", bool(results and results[0]))
    check("analyst 无权管数据源", results[1:] == [False], str(results))
    resp = httpx.post(
        f"{AUTH}/api/v1/authz/batch-check",
        headers={"Authorization": f"Bearer {analyst}"},
        json={"sub": "sub_10001", "checks": ["text2sql:admin"]},
        timeout=10,
    )
    check("不能替他人鉴权（403）", resp.status_code == 403, str(resp.status_code))

    # analyst 改策略应被拒
    resp = httpx.patch(
        f"{AUTH}/api/v1/policies/{POLICY_ID}",
        headers={"Authorization": f"Bearer {analyst}"},
        json={"condition": "region IN ('华南')"},
        timeout=10,
    )
    check("analyst 改策略 403", resp.status_code == 403, str(resp.status_code))

    # 管理员改成华南
    started = time.monotonic()
    resp = httpx.patch(
        f"{AUTH}/api/v1/policies/{POLICY_ID}",
        headers={"Authorization": f"Bearer {admin}"},
        json={"condition": "region IN ('华南')"},
        timeout=10,
    )
    check("admin 改策略 200", resp.status_code == 200, str(resp.status_code))
    if resp.status_code == 200:
        print("  patched:", resp.json())

    after = scope_of(analyst)
    elapsed = time.monotonic() - started
    body_after = after.json() if after.status_code == 200 else {}
    print("  after :", {k: body_after.get(k) for k in ("tables", "row_filter", "deny_columns")})
    check("平台 60s 内看到新条件", "华南" in (body_after.get("row_filter") or ""),
          f"{elapsed:.2f}s")
    check("policy_hash 已变化", body_after.get("policy_hash") not in (None, hash_before),
          f"{hash_before} -> {body_after.get('policy_hash')}")

    # 还原，保持种子状态可重复
    resp = httpx.patch(
        f"{AUTH}/api/v1/policies/{POLICY_ID}",
        headers={"Authorization": f"Bearer {admin}"},
        json={"condition": "region IN ('华东')"},
        timeout=10,
    )
    check("策略已还原为华东", resp.status_code == 200, str(resp.status_code))
    restored = scope_of(analyst).json().get("row_filter") or ""
    check("还原后平台立刻回到华东", "华东" in restored, restored)

    print("\n结论：" + ("全部通过" if not failures else f"{len(failures)} 项失败 {failures}"))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())