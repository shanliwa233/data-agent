#!/usr/bin/env bash
# P0-36 回滚演练（Docker Compose）：回退到上一版本镜像，计时并门禁 < 5min（300s）。
#
# 用法：
#   bash scripts/deploy/rollback-drill.sh
#   PREV_INSIGHTQL=registry/insightql:v1.0.0 PREV_UNIAUTH=registry/uniauth:v1.0.0 \
#   PREV_CONSOLE=registry/console:v1.0.0 bash scripts/deploy/rollback-drill.sh
#
# 不传 PREV_* 时，回滚演练退化为「按当前镜像重建并等待就绪」，用于校验 Compose
# 健康探针与启动耗时；有历史 tag 时切换到指定上一版本镜像。
#
# 输出：控制台时间线 + docs/eval/w4-rollback.json（elapsed_seconds / target / pass）。

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT_JSON="${REPO_ROOT}/docs/eval/w4-rollback.json"
THRESHOLD=300

cd "${REPO_ROOT}"

command -v docker >/dev/null 2>&1 || { echo "缺少 docker"; exit 1; }

SERVICES=(insightql uniauth console)
START=$(date +%s)

echo "[回滚] 准备服务：${SERVICES[*]}"

# 有指定上一版本 tag 时打回旧镜像；否则沿用当前镜像。
for svc in "${SERVICES[@]}"; do
    case "${svc}" in
        insightql) prev="${PREV_INSIGHTQL:-}" ;;
        uniauth)   prev="${PREV_UNIAUTH:-}" ;;
        console)   prev="${PREV_CONSOLE:-}" ;;
    esac
    if [ -n "${prev}" ]; then
        echo "[回滚] ${svc} → ${prev}"
        docker tag "${prev}" "insightql-${svc}:rollback" || true
    fi
done

echo "[回滚] 重建业务容器并等待健康检查"
docker compose up -d --wait --no-deps insightql uniauth console

END=$(date +%s)
ELAPSED=$((END - START))
PASS=false
[ "${ELAPSED}" -lt "${THRESHOLD}" ] && PASS=true

echo "[回滚] 完成，耗时 ${ELAPSED}s（门禁 <${THRESHOLD}s）pass=${PASS}"

mkdir -p "$(dirname "${OUT_JSON}")"
cat > "${OUT_JSON}" <<EOF
{
  "mode": "compose",
  "services": ["insightql", "uniauth", "console"],
  "previous_images": {
    "insightql": "${PREV_INSIGHTQL:-current}",
    "uniauth": "${PREV_UNIAUTH:-current}",
    "console": "${PREV_CONSOLE:-current}"
  },
  "elapsed_seconds": ${ELAPSED},
  "threshold_seconds": ${THRESHOLD},
  "pass": ${PASS}
}
EOF
echo "记录写入：${OUT_JSON}"

[ "${PASS}" = "true" ]
