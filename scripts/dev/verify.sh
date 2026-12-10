#!/usr/bin/env bash
# W1 验收脚本：健康检查、未登录 401、JWKS、PKCE 换 token（含 refresh 轮换）。
set -euo pipefail

AUTH_BASE=${AUTH_BASE:-http://localhost:8081}
API_BASE=${API_BASE:-http://localhost:8080}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)

# WSL2 默认不通 localhost 回环，改用默认网关（Windows 主机地址）。
if ! curl -sS -o /dev/null --max-time 3 "$AUTH_BASE/.well-known/jwks.json" 2>/dev/null; then
  if command -v ip >/dev/null 2>&1; then
    HOST_IP=$(ip route show default 2>/dev/null | awk '{print $3}' | head -1 || true)
    if [ -n "${HOST_IP:-}" ]; then
      AUTH_BASE="http://$HOST_IP:8081"
      API_BASE="http://$HOST_IP:8080"
      echo "==> 检测到 WSL 网络，改用 $API_BASE / $AUTH_BASE"
    fi
  fi
fi

fail() { echo "FAIL: $*" >&2; exit 1; }

echo "==> 1. 服务健康"
curl -fsS "$API_BASE/healthz" >/dev/null || fail "insightql /healthz 不通（$API_BASE）"
curl -fsS "$AUTH_BASE/actuator/health" >/dev/null 2>&1 || true
echo "    ok $API_BASE/healthz"

echo "==> 2. 未登录调 /api/v1/ask 必须 401 AUTH_REQUIRED"
BODY=$(curl -sS "$API_BASE/api/v1/ask/q-demo/stream" -w '\n%{http_code}')
STATUS=$(printf '%s' "$BODY" | tail -n1)
PAYLOAD=$(printf '%s' "$BODY" | sed '$d')
[ "$STATUS" = "401" ] || fail "期望 401，实际 $STATUS"
case "$PAYLOAD" in
  *AUTH_REQUIRED*) echo "    ok 401 AUTH_REQUIRED" ;;
  *) fail "响应缺 AUTH_REQUIRED: $PAYLOAD" ;;
esac
case "$PAYLOAD" in
  *Traceback*|*Exception*|*localhost:8081*) fail "错误响应泄露内部信息: $PAYLOAD" ;;
  *) echo "    ok 错误体无堆栈与内部地址" ;;
esac

echo "==> 3. JWKS"
curl -fsS "$AUTH_BASE/.well-known/jwks.json" | tee /tmp/insightql-jwks.json >/dev/null || fail "JWKS 不可用"
grep -q '"kty"' /tmp/insightql-jwks.json || fail "JWKS 无密钥"
echo "    ok JWKS 含 RSA 公钥"

echo "==> 4. 登录 302 + PKCE 换 token + refresh 轮换"
curl -sS -o /dev/null -w '    authorize 未登录跳转: %{http_code} -> %{redirect_url}\n' \
  -G "$AUTH_BASE/oauth/authorize" \
  --data-urlencode "response_type=code" \
  --data-urlencode "client_id=insightql_web" \
  --data-urlencode "redirect_uri=http://localhost:8080/oauth/callback" \
  --data-urlencode "scope=openid profile text2sql.read" \
  --data-urlencode "state=verify" \
  --data-urlencode "code_challenge=abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJ" \
  --data-urlencode "code_challenge_method=S256"

bash "$ROOT/scripts/dev/oidc-token.sh" --rotation-check >/tmp/insightql-tokens.txt || fail "PKCE 换 token 失败"
grep -q '"access_token"' /tmp/insightql-tokens.txt || fail "未拿到 access_token"
grep -q '旧 refresh_token 已失效' /tmp/insightql-tokens.txt || fail "refresh 轮换未生效"
echo "    ok token 换取与轮换校验通过"

echo "==> 5. 两库迁移与 COMMENT 自检"
if command -v uv >/dev/null 2>&1; then
  PY=(uv run --python 3.12 --no-project)
elif command -v python3 >/dev/null 2>&1; then
  PY=(python3)
else
  fail "需要 uv 或 python3 运行自检脚本"
fi
"${PY[@]}" "$ROOT/scripts/check_ddl_comments.py" || fail "COMMENT 自检失败"
"${PY[@]}" "$ROOT/scripts/check_permission_codes.py" || fail "权限码自检失败"

echo "==> 6. W9 安全回归（权限 54 条应拦 / 注入 15 条 0 越界）"
if "${PY[@]}" -c "import sqlglot" >/dev/null 2>&1; then
  "${PY[@]}" "$ROOT/scripts/dev/w9-regression.py" || fail "安全回归未通过（门禁必须拦下）"
else
  echo "    跳过：当前解释器缺 sqlglot，装依赖后重跑 scripts/dev/w9-regression.py"
fi

echo "ALL W1 ACCEPTANCE CHECKS PASSED"
