#!/usr/bin/env bash
# InsightQL P0 POC 3 台部署（Helm 骨架）。
#
# 拓扑：
#   node-1：Ingress / Nginx + 前端静态资源
#   node-2：insightql（BFF + 流水线 + Guard + 执行器，单副本）+ uniauth
#   node-3：PostgreSQL(t2sql/uniauth) + Redis + MinIO + MySQL 数仓（POC 合并部署）
#   LLM/vLLM 为外部 GPU 节点，本骨架不纳入；P0 环境只接脱敏副本，禁止接生产数据源。
#
# 前置：helm 3.16+、kubectl 1.29+、已登录可达集群；镜像已推送到 .Values.image.*.repository。
# 密钥通过环境变量注入 Secret，不落盘、不写进 values（红线 7）。
#
# 用法：
#   DATABASE_URL=postgresql+asyncpg://... \
#   UNIAUTH_DB_USER=uniauth_owner UNIAUTH_DB_PASSWORD=*** \
#   WEBHOOK_TOKEN=*** AUTH_CLIENT_SECRET=*** \
#   bash scripts/deploy/poc-3node-up.sh [--values values-poc.yaml]

set -euo pipefail

NAMESPACE="${NAMESPACE:-insightql-poc}"
RELEASE="${RELEASE:-insightql}"
CHART_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../infra/helm/insightql" && pwd)"
VALUES="${VALUES:-${CHART_DIR}/values.yaml}"

echo "[1/5] 前置检查"
command -v helm >/dev/null 2>&1 || { echo "缺少 helm"; exit 1; }
command -v kubectl >/dev/null 2>&1 || { echo "缺少 kubectl"; exit 1; }
kubectl cluster-info >/dev/null 2>&1 || { echo "当前 kubeconfig 不可达集群"; exit 1; }

echo "[2/5] 命名空间 ${NAMESPACE}"
kubectl get ns "${NAMESPACE}" >/dev/null 2>&1 || kubectl create ns "${NAMESPACE}"

echo "[3/5] 注入 Secret（不写镜像与 values）"
: "${DATABASE_URL:?未设置 DATABASE_URL}"
: "${UNIAUTH_DB_USER:?未设置 UNIAUTH_DB_USER}"
: "${UNIAUTH_DB_PASSWORD:?未设置 UNIAUTH_DB_PASSWORD}"
: "${WEBHOOK_TOKEN:?未设置 WEBHOOK_TOKEN}"
: "${AUTH_CLIENT_SECRET:?未设置 AUTH_CLIENT_SECRET}"
kubectl create secret generic insightql-secrets \
  --namespace "${NAMESPACE}" \
  --from-literal=database-url="${DATABASE_URL}" \
  --from-literal=uniauth-db-user="${UNIAUTH_DB_USER}" \
  --from-literal=uniauth-db-password="${UNIAUTH_DB_PASSWORD}" \
  --from-literal=webhook-token="${WEBHOOK_TOKEN}" \
  --from-literal=auth-client-secret="${AUTH_CLIENT_SECRET}" \
  --dry-run=client -o yaml | kubectl apply -f -

echo "[4/5] Helm install/upgrade（等待就绪）"
helm upgrade --install "${RELEASE}" "${CHART_DIR}" \
  --namespace "${NAMESPACE}" \
  --values "${VALUES}" \
  --wait --timeout 180s

echo "[5/5] 工作负载就绪检查"
kubectl rollout status "deploy/${RELEASE}" --namespace "${NAMESPACE}" --timeout 120s
kubectl rollout status "deploy/${RELEASE}-uniauth" --namespace "${NAMESPACE}" --timeout 120s

echo "部署完成：bi.text2sql.local / auth.idp.local"
