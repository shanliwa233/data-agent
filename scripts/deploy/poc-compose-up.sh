#!/usr/bin/env bash
# InsightQL P0 POC 部署（Docker Compose 统一编排）。
#
# 拓扑（单台 POC 合并部署）：
#   有状态依赖：pg-t2sql / pg-uniauth / redis-t2sql / redis-uniauth / minio / mysql-dw
#   业务容器：  insightql（FastAPI）、uniauth（Spring Boot）、console（nginx 静态站）
#   在线 LLM：  走厂商 API（OpenAI 兼容），不在本项目托管权重。
#
# 安全边界：P0 环境只允许接脱敏副本 / 测试库，禁止接生产数据源；
# OR / CTE / 子查询绕过复核属 P1，未补齐前不得放开生产接入。
#
# 用法：
#   bash scripts/deploy/poc-compose-up.sh            # 构建并起全部服务
#   docker compose build insightql uniauth console    # 仅重建业务镜像
#   docker compose up -d --wait                      # 起已有镜像

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "${REPO_ROOT}"

command -v docker >/dev/null 2>&1 || { echo "缺少 docker"; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "缺少 docker compose 插件"; exit 1; }

echo "[1/3] 构建业务镜像（insightql / uniauth / console）"
docker compose build insightql uniauth console

echo "[2/3] 启动全部服务并等待健康检查"
docker compose up -d --wait

echo "[3/3] 就绪检查"
docker compose ps --format "table {{.Name}}\t{{.Status}}\t{{.Ports}}"

echo "部署完成：控制台 http://localhost:5173  问数 API http://localhost:8080  认证中心 http://localhost:8081"
