#!/usr/bin/env bash
# 命令行走 PKCE S256 换 token：授权码 → 登录 → 换令牌 →（可选）验证 refresh 轮换。
# 依赖：bash + curl。用法：
#   scripts/dev/oidc-token.sh                 # 打印 token JSON
#   scripts/dev/oidc-token.sh --rotation-check  # 额外断言旧 refresh_token 已失效
set -euo pipefail

AUTH_BASE=${AUTH_BASE:-http://localhost:8081}
CLIENT_ID=${CLIENT_ID:-insightql_web}
CLIENT_SECRET=${CLIENT_SECRET:-dev-only-client-secret}
REDIRECT_URI=${REDIRECT_URI:-http://localhost:8080/oauth/callback}
SCOPE=${SCOPE:-"openid profile text2sql.read"}
USERNAME=${OIDC_USERNAME:-admin}
PASSWORD=${OIDC_PASSWORD:-Admin@12345}
ROTATION_CHECK=0

for arg in "$@"; do
  case "$arg" in
    --rotation-check) ROTATION_CHECK=1 ;;
    *) echo "未知参数: $arg" >&2; exit 2 ;;
  esac
done

need() { command -v "$1" >/dev/null 2>&1 || { echo "缺少依赖: $1" >&2; exit 2; }; }
need curl
need sed

# WSL2 默认不通 localhost 回环，改用默认网关（Windows 主机地址）。
if ! curl -sS -o /dev/null --max-time 3 "$AUTH_BASE/.well-known/jwks.json" 2>/dev/null; then
  if command -v ip >/dev/null 2>&1; then
    HOST_IP=$(ip route show default 2>/dev/null | awk '{print $3}' | head -1 || true)
    if [ -n "${HOST_IP:-}" ]; then
      AUTH_BASE="http://$HOST_IP:8081"
      echo "==> 检测到 WSL 网络，AUTH_BASE 改用 $AUTH_BASE"
    fi
  fi
fi

VERIFIER=$(openssl rand -base64 48 2>/dev/null | tr -d '\n=+/' | cut -c1-64 || true)
NONCE=$(openssl rand -hex 16 2>/dev/null || head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')
if [ -z "${VERIFIER:-}" ]; then
  VERIFIER=$(head -c 48 /dev/urandom | base64 | tr -d '\n=+/' | cut -c1-64)
fi
CHALLENGE=$(printf '%s' "$VERIFIER" | openssl dgst -sha256 -binary | openssl base64 -A | tr '+/' '-_' | tr -d '=')
if [ -z "${CHALLENGE:-}" ]; then
  echo "需要 openssl 生成 S256 challenge" >&2
  exit 2
fi

JAR=$(mktemp)
trap 'rm -f "$JAR"' EXIT

echo "==> 1/4 请求授权码（未登录会 302 到 /login）"
LOC=$(curl -sS -c "$JAR" -b "$JAR" -o /dev/null -w '%{redirect_url}' -G "$AUTH_BASE/oauth/authorize" \
  --data-urlencode "response_type=code" \
  --data-urlencode "client_id=$CLIENT_ID" \
  --data-urlencode "redirect_uri=$REDIRECT_URI" \
  --data-urlencode "scope=$SCOPE" \
  --data-urlencode "state=cli-state" \
  --data-urlencode "nonce=$NONCE" \
  --data-urlencode "code_challenge=$CHALLENGE" \
  --data-urlencode "code_challenge_method=S256")

if [ -z "$LOC" ]; then
  echo "授权端点未返回跳转，检查 $AUTH_BASE 是否已启动" >&2
  exit 1
fi
echo "    -> $LOC"

case "$LOC" in
  *"/login"*)
    echo "==> 2/4 取登录页 CSRF 并提交账号密码"
    HTML=$(curl -sS -c "$JAR" -b "$JAR" "$LOC")
    CSRF=$(printf '%s' "$HTML" | sed -n 's/.*name="_csrf" value="\([^"]*\)".*/\1/p' | head -1)
    if [ -z "$CSRF" ]; then
      echo "登录页未找到 _csrf，检查 LoginController 模板" >&2
      exit 1
    fi
    URL=$(curl -sS -c "$JAR" -b "$JAR" -o /dev/null -w '%{redirect_url}' -X POST "$AUTH_BASE/login" \
      --data-urlencode "username=$USERNAME" \
      --data-urlencode "password=$PASSWORD" \
      --data-urlencode "_csrf=$CSRF")
    echo "    -> $URL"
    ;;
  *) URL=$LOC ;;
esac

echo "==> 3/4 跟随跳转拿授权码"
CODE=""
for _ in 1 2 3 4 5; do
  LOC=$(curl -sS -c "$JAR" -b "$JAR" -o /dev/null -w '%{redirect_url}' "$URL")
  case "$LOC" in
    *"/oauth/callback"*)
      CODE=$(printf '%s' "$LOC" | sed -n 's/.*[?&]code=\([^&]*\).*/\1/p')
      break ;;
    "") echo "跳转链中断于 $URL" >&2; exit 1 ;;
    *) URL=$LOC ;;
  esac
done
if [ -z "$CODE" ]; then
  echo "未拿到授权码，最后一跳: ${LOC:-<空>}" >&2
  exit 1
fi

echo "==> 4/4 用 code + code_verifier 换令牌"
TOKENS=$(curl -sS -X POST "$AUTH_BASE/oauth/token" \
  -u "$CLIENT_ID:$CLIENT_SECRET" \
  -H "Accept: application/json" \
  --data-urlencode "grant_type=authorization_code" \
  --data-urlencode "code=$CODE" \
  --data-urlencode "redirect_uri=$REDIRECT_URI" \
  --data-urlencode "code_verifier=$VERIFIER")

printf '%s\n' "$TOKENS"

if [ "$ROTATION_CHECK" = "1" ]; then
  echo "==> 轮换校验：刷新一次后旧 refresh_token 必须失效"
  REFRESH=$(printf '%s' "$TOKENS" | sed -n 's/.*"refresh_token"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')
  if [ -z "$REFRESH" ]; then
    echo "轮换校验失败：响应无 refresh_token" >&2
    exit 1
  fi
  NEW=$(curl -sS -X POST "$AUTH_BASE/oauth/token" \
    -u "$CLIENT_ID:$CLIENT_SECRET" \
    -H "Accept: application/json" \
    --data-urlencode "grant_type=refresh_token" \
    --data-urlencode "refresh_token=$REFRESH")
  printf '%s\n' "$NEW"
  OLD_STATUS=$(curl -sS -o /dev/null -w '%{http_code}' -X POST "$AUTH_BASE/oauth/token" \
    -u "$CLIENT_ID:$CLIENT_SECRET" \
    -H "Accept: application/json" \
    --data-urlencode "grant_type=refresh_token" \
    --data-urlencode "refresh_token=$REFRESH")
  if [ "$OLD_STATUS" != "400" ]; then
    echo "轮换校验失败：旧 refresh_token 仍可用，HTTP $OLD_STATUS" >&2
    exit 1
  fi
  echo "    ok 旧 refresh_token 已失效（HTTP 400）"
fi
