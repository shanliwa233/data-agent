#!/usr/bin/env bash
# InsightQL 单机生产部署脚本（Ubuntu 22.04 / x86_64 / 8C32G）
#
# 用法：
#   ./deploy.sh init      生成 .env（随机口令）并给出必填项清单
#   ./deploy.sh up        构建镜像 → 起依赖 → 迁移 → 灌种子 → 起全部 → 自检
#   ./deploy.sh health    只跑访问性自检
#   ./deploy.sh sync       同步数据源 Schema 并重建召回索引（造数后补跑一次）
#   ./deploy.sh rehost     换对外地址（IP→域名、内网→公网、上 TLS），自动同步回调
#   ./deploy.sh ps|logs|down|destroy
#   ./deploy.sh seed      重灌认证库种子并让 redirect_uri / client_secret 与 .env 对齐
#
# 这里的每一步都能重复执行（幂等）：迁移是 upgrade head，种子是 ON CONFLICT DO NOTHING，
# 应用配置是 UPDATE，所以升级代码后直接 ./deploy.sh up 即可。

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${HERE}/../.." && pwd)"
ENV_FILE="${HERE}/.env"
# 与 docker-compose.yaml 顶部的 name 一致，网络名由它派生
PROJECT="${COMPOSE_PROJECT_NAME:-insightql-prod}"
APP_IMAGE="insightql/insightql:prod"

cd "${HERE}"

log() { printf '\033[1;32m[%s]\033[0m %s\n' "$(date +%H:%M:%S)" "$*"; }
warn() { printf '\033[1;33m[%s]\033[0m %s\n' "$(date +%H:%M:%S)" "$*"; }
die() { printf '\033[1;31m[%s]\033[0m %s\n' "$(date +%H:%M:%S)" "$*" >&2; exit 1; }

need_docker() {
  command -v docker >/dev/null 2>&1 || die "未找到 docker，请先安装 Docker Engine 24+"
  docker compose version >/dev/null 2>&1 || die "未找到 docker compose v2 插件"
  docker info >/dev/null 2>&1 || die "当前用户无权访问 Docker，请把用户加入 docker 组或使用 sudo"
}

load_env() {
  [ -f "${ENV_FILE}" ] || die "缺少 .env：先执行 ./deploy.sh init"
  set -a
  # shellcheck disable=SC1090
  . "${ENV_FILE}"
  set +a
  [ -n "${PUBLIC_HOST:-}" ] && [ "${PUBLIC_HOST}" != "CHANGE_ME" ] \
    || die ".env 里的 PUBLIC_HOST 还没填（服务器 IP 或域名）"
}

rand_hex() { openssl rand -hex "${1:-16}"; }
rand_b64() { openssl rand -base64 "${1:-32}" | tr -d '\n'; }

is_private_ip() {
  case "$1" in
    10.*|192.168.*|127.*|169.254.*|172.1[6-9].*|172.2[0-9].*|172.3[0-1].*) return 0 ;;
    *) return 1 ;;
  esac
}

# 公网出口地址：云主机的默认路由源地址是内网网卡，拿它当 PUBLIC_HOST
# 会让浏览器 302 到内网 IP，所以先问外部服务要出口地址
detect_public_ip() {
  local ip url
  for url in https://api.ipify.org https://ifconfig.me/ip https://ipinfo.io/ip; do
    ip="$(curl -fsS --max-time 3 "${url}" 2>/dev/null | tr -d '[:space:]')" || ip=""
    case "${ip}" in
      [0-9]*.[0-9]*.[0-9]*.[0-9]*) printf '%s' "${ip}"; return 0 ;;
    esac
  done
  return 1
}

# ---------------------------------------------------------------------------
# init：生成 .env
# ---------------------------------------------------------------------------
cmd_init() {
  need_docker
  if [ -f "${ENV_FILE}" ] && [ "${FORCE:-0}" != "1" ]; then
    warn ".env 已存在，跳过（要重写加 FORCE=1）"
    return 0
  fi

  local public_host="${PUBLIC_HOST:-}"
  local host_note="显式指定"
  if [ -z "${public_host}" ]; then
    if public_host="$(detect_public_ip)"; then
      host_note="公网出口探测"
    else
      public_host="$(ip route get 1.1.1.1 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "src") {print $(i + 1); exit}}')"
      host_note="本机默认路由（内网地址）"
    fi
    [ -n "${public_host}" ] || public_host="$(hostname -I | awk '{print $1}')"
  fi
  [ -n "${public_host}" ] || die "无法自动识别本机地址，请用 PUBLIC_HOST=1.2.3.4 ./deploy.sh init 指定"

  local scheme="${PUBLIC_SCHEME:-http}"
  local console_port="${CONSOLE_PORT:-8080}"
  local auth_port="${AUTH_PORT:-8081}"
  local mp_port="${MP_PORT:-8082}"
  local grafana_port="${GRAFANA_PORT:-3001}"
  local langfuse_port="${LANGFUSE_PORT:-3000}"

  local lf_pk="pk-lf-insightql-prod"
  local lf_sk="sk-lf-$(rand_hex 16)"
  local lf_basic
  lf_basic="$(printf '%s:%s' "${lf_pk}" "${lf_sk}" | base64 | tr -d '\n')"

  local admin_pwd analyst_pwd
  admin_pwd="Adm-$(rand_hex 6)"
  analyst_pwd="Ana-$(rand_hex 6)"

  log "生成 ${ENV_FILE}（PUBLIC_HOST=${public_host}，来源：${host_note}）"
  cat > "${ENV_FILE}" <<EOF
# 由 deploy.sh init 生成于 $(date -Iseconds)，含明文口令：权限 600，勿提交
PUBLIC_HOST=${public_host}
PUBLIC_SCHEME=${scheme}

BIND_ADDR=0.0.0.0
CONSOLE_PORT=${console_port}
AUTH_PORT=${auth_port}
MP_PORT=${mp_port}
LANGFUSE_PORT=${langfuse_port}
GRAFANA_PORT=${grafana_port}

CONSOLE_URL=${scheme}://${public_host}:${console_port}
AUTH_PUBLIC_URL=${scheme}://${public_host}:${auth_port}
AUTHZ_API=${scheme}://${public_host}:${auth_port}/api/v1
AUTH_REDIRECT_URI=${scheme}://${public_host}:${console_port}/oauth/callback
MP_URL=${scheme}://${public_host}:${mp_port}
GRAFANA_URL=${scheme}://${public_host}:${grafana_port}
LANGFUSE_URL=${scheme}://${public_host}:${langfuse_port}

T2SQL_DB_PASSWORD=$(rand_hex 16)
UNIAUTH_DB_PASSWORD=$(rand_hex 16)
UNIAUTH_APP_DB_PASSWORD=$(rand_hex 16)
MINIO_ROOT_USER=insightql
MINIO_ROOT_PASSWORD=$(rand_hex 16)
MINIO_BUCKET=insightql

AUTH_CLIENT_ID=insightql_web
AUTH_CLIENT_SECRET=$(rand_hex 24)
INTERNAL_SERVICE_TOKEN=$(rand_hex 24)
WEBHOOK_TOKEN=$(rand_hex 24)
COOKIE_SECURE=false
UNIAUTH_ADMIN_PASSWORD=${admin_pwd}
UNIAUTH_ANALYST_PASSWORD=${analyst_pwd}

KMS_DS_LIVE_DW_RO=t2sql_ro:dev_live_dw_ro_pwd
DW_ROOT_PASSWORD=$(rand_hex 16)
DW_DB=live_dw
DW_WRITER_PASSWORD=dev_live_dw_pwd
DW_SEED_ARGS="--orders 3000 --days 30"
DATASOURCE_CODE=live_dw

LLM_PROVIDER=qwen
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_PRIMARY_MODEL=CHANGE_ME
LLM_LITE_MODEL=CHANGE_ME
KMS_LLM_SQL_V3=CHANGE_ME
KMS_LLM_SQL_V3_LITE=CHANGE_ME
VECTOR_STORE=memory

MP_APPID=
MP_DEV_LOGIN=false
KMS_MP_WECHAT=

LANGFUSE_PG_PASSWORD=$(rand_hex 16)
LANGFUSE_CLICKHOUSE_PASSWORD=$(rand_hex 16)
LANGFUSE_REDIS_PASSWORD=$(rand_hex 16)
LANGFUSE_MINIO_PASSWORD=$(rand_hex 16)
LANGFUSE_SALT=$(rand_hex 16)
LANGFUSE_ENCRYPTION_KEY=$(rand_hex 32)
LANGFUSE_NEXTAUTH_SECRET=$(rand_b64 32)
LANGFUSE_PUBLIC_KEY=${lf_pk}
LANGFUSE_SECRET_KEY=${lf_sk}
LANGFUSE_BASIC_AUTH=${lf_basic}
LANGFUSE_INIT_ORG_ID=insightql
LANGFUSE_INIT_ORG_NAME=InsightQL
LANGFUSE_INIT_PROJECT_ID=text2sql
LANGFUSE_INIT_PROJECT_NAME=text2sql
LANGFUSE_INIT_USER_EMAIL=admin@insightql.local
LANGFUSE_INIT_USER_NAME=admin
LANGFUSE_INIT_USER_PASSWORD=$(rand_hex 12)

GRAFANA_ADMIN_USER=admin
GRAFANA_ADMIN_PASSWORD=$(rand_hex 12)
GRAFANA_ANONYMOUS=true

PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
EOF
  chmod 600 "${ENV_FILE}"

  log ".env 已生成，初始账号："
  printf '    认证管理台  %s  用户 admin / %s\n' "${scheme}://${public_host}:${auth_port}" "${admin_pwd}"
  printf '    分析师账号  analyst01 / %s\n' "${analyst_pwd}"
  printf '    Langfuse   %s  用户 admin@insightql.local / %s\n' \
    "${scheme}://${public_host}:${langfuse_port}" "$(grep '^LANGFUSE_INIT_USER_PASSWORD=' "${ENV_FILE}" | cut -d= -f2)"
  printf '    Grafana    %s  用户 admin / %s\n' \
    "${scheme}://${public_host}:${grafana_port}" "$(grep '^GRAFANA_ADMIN_PASSWORD=' "${ENV_FILE}" | cut -d= -f2)"
  warn "还要手动补齐：LLM_PRIMARY_MODEL / LLM_LITE_MODEL / KMS_LLM_SQL_V3 / KMS_LLM_SQL_V3_LITE"
  warn "补齐后执行：./deploy.sh up"

  if is_private_ip "${public_host}"; then
    warn "PUBLIC_HOST=${public_host} 是内网地址：从公网访问时，登录会被 302 到这里并失败"
    warn "换成公网地址：./deploy.sh rehost <公网IP或域名>   或 PUBLIC_HOST=1.2.3.4 ./deploy.sh init"
  fi
}

# ---------------------------------------------------------------------------
# 等待与自检
# ---------------------------------------------------------------------------
wait_port() {
  local host="$1" port="$2" timeout="${3:-180}" waited=0
  log "等待 ${host}:${port} 就绪（最多 ${timeout}s）"
  while ! timeout 1 bash -c "</dev/tcp/${host}/${port}" 2>/dev/null; do
    sleep 3
    waited=$((waited + 3))
    [ "${waited}" -lt "${timeout}" ] || die "${host}:${port} 在 ${timeout}s 内没起来，看日志：./deploy.sh logs"
  done
}

# 认证中心在容器内监听 8081，宿主机只暴露 auth-web 的 80，所以不能用宿主机端口探活
wait_uniauth() {
  local timeout="${1:-180}" waited=0
  log "等待认证中心就绪（最多 ${timeout}s）"
  while ! docker compose exec -T uniauth bash -c '</dev/tcp/127.0.0.1/8081' >/dev/null 2>&1; do
    sleep 3
    waited=$((waited + 3))
    [ "${waited}" -lt "${timeout}" ] || die "认证中心 ${timeout}s 内没起来，看日志：./deploy.sh logs uniauth"
  done
}

http_get() {
  local url="$1"
  if command -v curl >/dev/null 2>&1; then
    curl -fsS --max-time 5 "${url}"
  else
    wget -qO- --timeout=5 "${url}"
  fi
}

# 有些服务起得慢（Langfuse 首次要建 ClickHouse 表），等一会儿再说；
# 超时不报错，交给后面的自检统一报 FAIL，避免把「还在初始化」当成部署失败。
wait_http() {
  local name="$1" url="$2" timeout="${3:-240}" waited=0
  log "等待 ${name} 就绪（最多 ${timeout}s）"
  while ! http_get "${url}" >/dev/null 2>&1; do
    sleep 5
    waited=$((waited + 5))
    [ "${waited}" -lt "${timeout}" ] || return 0
  done
}

cmd_health() {
  load_env
  local failed=0
  check() {
    local name="$1" url="$2"
    if http_get "${url}" >/dev/null 2>&1; then
      printf '  \033[1;32mOK\033[0m   %-12s %s\n' "${name}" "${url}"
    else
      printf '  \033[1;31mFAIL\033[0m %-12s %s\n' "${name}" "${url}"
      failed=1
    fi
  }
  log "访问性自检"
  check 问数端 "http://127.0.0.1:${CONSOLE_PORT}/healthz"
  check 认证端 "http://127.0.0.1:${AUTH_PORT}/healthz"
  check 小程序 "http://127.0.0.1:${MP_PORT}/healthz"
  check 登录页 "http://127.0.0.1:${AUTH_PORT}/login"
  check Grafana "http://127.0.0.1:${GRAFANA_PORT}/api/health"
  check Langfuse "http://127.0.0.1:${LANGFUSE_PORT}/api/public/health"

  echo
  log "外部访问入口"
  printf '    问数端    %s\n' "${CONSOLE_URL}"
  printf '    认证端    %s\n' "${AUTH_PUBLIC_URL}"
  printf '    小程序 H5 %s\n' "${MP_URL}"
  printf '    Grafana   %s\n' "${GRAFANA_URL}"
  printf '    Langfuse  %s\n' "${LANGFUSE_URL}"
  echo
  [ "${failed}" -eq 0 ] || die "有入口未通过自检，先看 ./deploy.sh logs <服务名>"
}

# ---------------------------------------------------------------------------
# 认证库初始化：角色口令、种子、OIDC 客户端与 .env 对齐
# ---------------------------------------------------------------------------
psql_uniauth() {
  docker compose exec -T pg-uniauth psql -U uniauth_owner -d uniauth -v ON_ERROR_STOP=1 "$@"
}

# 先把应用账号口令换成 .env 里的，再启动 uniauth：
# 反过来的话 uniauth 用新口令连旧角色，进不去就 crash-loop。
cmd_role() {
  load_env
  log "对齐 uniauth_app 账号口令"
  psql_uniauth <<SQL
ALTER ROLE uniauth_app WITH PASSWORD '${UNIAUTH_APP_DB_PASSWORD}';
SQL
}

# minio/minio 新版镜像已经不带 mc，minio/mc 又是独立镜像、国内常拉不动：
# 用 insightql 镜像里现成的 minio SDK 建桶。两次调用各自只接入一个网络，
# 业务网与观测网仍然不互通。
mkbucket() {
  local network="$1" endpoint="$2" ak="$3" sk="$4" bucket="$5"
  docker run --rm --network "${network}" --entrypoint /app/.venv/bin/python \
    "${APP_IMAGE}" -c \
    'import sys; from minio import Minio; e,a,s,b = sys.argv[1:5]; c = Minio(e, access_key=a, secret_key=s, secure=False); c.bucket_exists(b) or c.make_bucket(b); print("[bucket]", b, "@", e, "ready")' \
    "${endpoint}" "${ak}" "${sk}" "${bucket}"
}

cmd_seed() {
  load_env
  log "对齐应用账号口令（init 脚本用固定口令建角色，这里换成 .env 里的）"
  psql_uniauth <<SQL
ALTER ROLE uniauth_app WITH PASSWORD '${UNIAUTH_APP_DB_PASSWORD}';
SQL

  log "灌入种子：1 超管 / 2 角色 / 1 应用 / 11 权限点（幂等）"
  psql_uniauth < "${ROOT}/infra/db/uniauth/seed.sql"

  log "把 OIDC 客户端回调地址与 client_secret 换成部署值，重置初始账号口令"
  psql_uniauth <<SQL
CREATE EXTENSION IF NOT EXISTS pgcrypto;

UPDATE uniauth.app
   SET redirect_uris = ARRAY['${AUTH_REDIRECT_URI}'],
       client_secret_hash = crypt('${AUTH_CLIENT_SECRET}', gen_salt('bf', 10))
 WHERE code = 'text2sql';

UPDATE uniauth.credential
   SET password_hash = crypt('${UNIAUTH_ADMIN_PASSWORD}', gen_salt('bf', 10))
 WHERE user_id = (SELECT id FROM uniauth."user" WHERE username = 'admin');

UPDATE uniauth.credential
   SET password_hash = crypt('${UNIAUTH_ANALYST_PASSWORD}', gen_salt('bf', 10))
 WHERE user_id = (SELECT id FROM uniauth."user" WHERE username = 'analyst01');
SQL

  log "重启认证中心，丢弃 RegisteredClient 进程内缓存"
  docker compose restart uniauth >/dev/null
  wait_uniauth 120
}

# ---------------------------------------------------------------------------
# 平台库：迁移 + 首个数据源
# ---------------------------------------------------------------------------
cmd_migrate() {
  load_env
  log "平台库迁移到 head（Alembic，DDL 唯一维护方）"
  docker compose run -T --rm --no-deps insightql \
    /app/.venv/bin/alembic upgrade head

  log "登记演示数据源 live_dw（host=mysql-dw，只读账号）"
  docker compose exec -T pg-t2sql psql -U t2sql_owner -d t2sql -v ON_ERROR_STOP=1 <<'SQL'
INSERT INTO t2sql.datasource
       (code, name, db_type, host, port, db_name, account_mode, secret_ref,
        max_rows, query_timeout_s, status, created_by)
VALUES ('live_dw', '直播电商数仓', 'mysql', 'mysql-dw', 3306, 'live_dw', 'readonly',
        'kms://ds/live_dw_ro', 5000, 30, 1, 'system')
ON CONFLICT (code) DO UPDATE
   SET host = EXCLUDED.host,
       port = EXCLUDED.port,
       db_name = EXCLUDED.db_name,
       status = 1,
       updated_at = now();
SQL
}

# ---------------------------------------------------------------------------
# sync：同步数据源 Schema 并重建召回索引（表列 + 术语 + 样例 + 低基数列取值）
# ---------------------------------------------------------------------------
cmd_sync() {
  load_env
  log "同步 Schema 并重建召回索引（${DATASOURCE_CODE:-live_dw}）"
  docker compose exec -T insightql /app/.venv/bin/python - "${DATASOURCE_CODE:-live_dw}" \
    < "${ROOT}/deploy/prod/bootstrap_semantic.py"
}

# ---------------------------------------------------------------------------
# rehost：换对外地址（内网 IP 换公网 IP、换域名、上 TLS）
# ---------------------------------------------------------------------------
cmd_rehost() {
  need_docker
  local new_host="${1:-}" scheme="${2:-}"
  [ -n "${new_host}" ] || die "用法：./deploy.sh rehost <公网IP或域名> [http|https]"
  [ -f "${ENV_FILE}" ] || die ".env 不存在，先 ./deploy.sh init"
  load_env

  scheme="${scheme:-${PUBLIC_SCHEME:-http}}"
  local console_port="${CONSOLE_PORT:-8080}" auth_port="${AUTH_PORT:-8081}"
  local mp_port="${MP_PORT:-8082}" grafana_port="${GRAFANA_PORT:-3001}"
  local langfuse_port="${LANGFUSE_PORT:-3000}"
  local cookie="false"
  [ "${scheme}" = "https" ] && cookie="true"

  case "${new_host}" in
    http://*|https://*) die "只填地址本身，不带协议：./deploy.sh rehost 203.0.113.9" ;;
  esac

  log "对外地址 ${PUBLIC_HOST} → ${new_host}（${scheme}），同步 8 个 URL"
  sed -i.bak \
    -e "s#^PUBLIC_HOST=.*#PUBLIC_HOST=${new_host}#" \
    -e "s#^PUBLIC_SCHEME=.*#PUBLIC_SCHEME=${scheme}#" \
    -e "s#^CONSOLE_URL=.*#CONSOLE_URL=${scheme}://${new_host}:${console_port}#" \
    -e "s#^AUTH_PUBLIC_URL=.*#AUTH_PUBLIC_URL=${scheme}://${new_host}:${auth_port}#" \
    -e "s#^AUTHZ_API=.*#AUTHZ_API=${scheme}://${new_host}:${auth_port}/api/v1#" \
    -e "s#^AUTH_REDIRECT_URI=.*#AUTH_REDIRECT_URI=${scheme}://${new_host}:${console_port}/oauth/callback#" \
    -e "s#^MP_URL=.*#MP_URL=${scheme}://${new_host}:${mp_port}#" \
    -e "s#^GRAFANA_URL=.*#GRAFANA_URL=${scheme}://${new_host}:${grafana_port}#" \
    -e "s#^LANGFUSE_URL=.*#LANGFUSE_URL=${scheme}://${new_host}:${langfuse_port}#" \
    -e "s#^COOKIE_SECURE=.*#COOKIE_SECURE=${cookie}#" \
    "${ENV_FILE}"
  rm -f "${ENV_FILE}.bak"

  # redirect_uris 存在库里，不重跑 seed 就是 invalid_redirect_uri
  cmd_seed

  log "重建依赖新地址的容器"
  docker compose up -d --force-recreate \
    insightql console auth-web mp-web grafana langfuse-web

  if [ "${scheme}" = "https" ]; then
    warn "已按 https 写配置：确保前置 Nginx/SLB 已在 443 终止 TLS 并把流量转到 8080/8081/8082"
  fi
  if is_private_ip "${new_host}"; then
    warn "${new_host} 仍是内网地址，公网访问会失败"
  fi

  cmd_health
}

# ---------------------------------------------------------------------------
# up：一条命令从空机器到可用
# ---------------------------------------------------------------------------
cmd_up() {
  need_docker
  load_env

  if grep -qE '^(LLM_PRIMARY_MODEL|KMS_LLM_SQL_V3)=CHANGE_ME' "${ENV_FILE}"; then
    warn "LLM_* 还是 CHANGE_ME：平台能起来、能登录、能看观测，但问数会在生成 SQL 处失败"
  fi

  log "构建业务镜像（uniauth / insightql / console / auth-web / mp-web）"
  docker compose build

  log "起有状态依赖并等健康"
  docker compose up -d --wait pg-t2sql pg-uniauth redis-t2sql redis-uniauth mysql-dw minio langfuse-minio

  cmd_role

  log "建对象存储桶（业务桶 + Langfuse 桶）"
  mkbucket "${PROJECT}_edge" "minio:9000" "${MINIO_ROOT_USER}" "${MINIO_ROOT_PASSWORD}" "${MINIO_BUCKET}"
  mkbucket "${PROJECT}_obs" "langfuse-minio:9000" "minio" "${LANGFUSE_MINIO_PASSWORD}" "langfuse"

  log "起认证中心（Flyway 迁移在启动时完成）"
  docker compose up -d uniauth
  wait_uniauth 300

  cmd_seed

  cmd_migrate

  log "启动全部服务"
  docker compose up -d --wait

  log "等问数服务健康"
  wait_port 127.0.0.1 "${CONSOLE_PORT}" 180
  wait_http Langfuse "http://127.0.0.1:${LANGFUSE_PORT}/api/public/health" 300

  # 数据源行是 SQL 直接插的，绕过创建接口的同步逻辑；不补这一步 schema 快照为空，
  # 召回索引建不出来、问数缺上下文
  cmd_sync

  cmd_health

  if [ -z "${MP_APPID}" ]; then
    warn "MP_APPID 为空：小程序 H5 页面可打开，但微信登录会返回 503（未接入微信，不假装成功）"
  fi
  warn "数仓还没有数据时先造数：docker compose --profile tools run --rm dw-seed"
  warn "造数在 up 之后跑的，跑完再执行 ./deploy.sh sync 重建索引（列值召回依赖数据）"
}

cmd_ps() { load_env; docker compose ps; }
cmd_logs() { load_env; docker compose logs -f --tail=100 "$@"; }
cmd_down() { load_env; docker compose down; }
cmd_destroy() {
  load_env
  warn "这会删除全部数据卷（PG / Redis / MinIO / 数仓 / Langfuse / 观测），不可恢复"
  read -r -p "确认输入 destroy： " answer
  [ "${answer}" = "destroy" ] || die "已取消"
  docker compose down -v
}

case "${1:-}" in
  init) cmd_init ;;
  up) cmd_up ;;
  build) need_docker; load_env; docker compose build ;;
  seed) cmd_seed ;;
  role) cmd_role ;;
  migrate) cmd_migrate ;;
  sync) cmd_sync ;;
  rehost) shift; cmd_rehost "$@" ;;
  health) cmd_health ;;
  ps) cmd_ps ;;
  logs) shift; cmd_logs "$@" ;;
  down) cmd_down ;;
  destroy) cmd_destroy ;;
  *)
    sed -n '2,14p' "${HERE}/deploy.sh" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac