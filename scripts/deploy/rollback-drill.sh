#!/usr/bin/env bash
# P0-36 回滚演练：回滚到上一个 deployed 版本，计时并门禁 < 5min（300s）。
#
# 用法：
#   bash scripts/deploy/rollback-drill.sh
#   NAMESPACE=insightql-poc RELEASE=insightql bash scripts/deploy/rollback-drill.sh
#
# 输出：控制台时间线 + docs/eval/w4-rollback.json（elapsed_seconds / target_revision / pass）。
# 说明：本机无集群时无法实测；在 POC 集群上执行本脚本即形成回滚记录。

set -euo pipefail

NAMESPACE="${NAMESPACE:-insightql-poc}"
RELEASE="${RELEASE:-insightql}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT_JSON="${REPO_ROOT}/docs/eval/w4-rollback.json"

command -v helm >/dev/null 2>&1 || { echo "缺少 helm"; exit 1; }
command -v kubectl >/dev/null 2>&1 || { echo "缺少 kubectl"; exit 1; }

echo "[回滚] helm history ${RELEASE} (ns=${NAMESPACE})"
helm history "${RELEASE}" --namespace "${NAMESPACE}"

# 取倒数第二个 deployed revision（当前为最后一个 deployed）。
PREV="$(helm history "${RELEASE}" --namespace "${NAMESPACE}" -o json \
  | jq -r '.[] | select(.status=="deployed") | .revision' \
  | sort -n | tail -2 | head -1)"

if [ -z "${PREV}" ] || [ "${PREV}" = "null" ]; then
  echo "[回滚] 无可回滚的历史版本" >&2
  exit 1
fi

echo "[回滚] 目标 revision ${PREV}，开始计时"
START=$(date +%s)

helm rollback "${RELEASE}" "${PREV}" --namespace "${NAMESPACE}" --wait --timeout 180s

kubectl rollout status "deploy/${RELEASE}" --namespace "${NAMESPACE}" --timeout 120s
kubectl rollout status "deploy/${RELEASE}-uniauth" --namespace "${NAMESPACE}" --timeout 120s

END=$(date +%s)
ELAPSED=$((END - START))
PASS=false
[ "${ELAPSED}" -lt 300 ] && PASS=true

echo "[回滚] 完成，耗时 ${ELAPSED}s（门禁 <300s）pass=${PASS}"

mkdir -p "$(dirname "${OUT_JSON}")"
cat > "${OUT_JSON}" <<EOF
{
  "mode": "helm",
  "release": "${RELEASE}",
  "namespace": "${NAMESPACE}",
  "target_revision": ${PREV},
  "elapsed_seconds": ${ELAPSED},
  "threshold_seconds": 300,
  "pass": ${PASS}
}
EOF
echo "记录写入：${OUT_JSON}"

[ "${PASS}" = "true" ]
