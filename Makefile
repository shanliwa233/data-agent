# InsightQL 本地工作流（P0-02）
# Windows 无 make 时用 scripts/dev/tasks.ps1 里的同名任务，参数完全一致。
SHELL := /bin/bash
COMPOSE ?= docker compose
PY := cd backend/insightql && uv run --python 3.12
DW_PY := uv run --python 3.12 --no-project --with pymysql

.PHONY: help up down logs seed migrate dw-up dw-data token verify recall-rebuild recall-eval

help:
	@echo "up       启动依赖（PG×2 / Redis×2 / MinIO / Nginx / 数仓 MySQL）并等待健康"
	@echo "down     停止并保留卷；make down-clean 连卷一起删"
	@echo "logs     跟踪全部依赖日志"
	@echo "seed     灌认证库种子数据（1 超管 / 2 角色 / 1 应用 / 11 权限点）"
	@echo "migrate  平台库 Alembic 升级到 head；migrate-uniauth 走 Flyway"
	@echo "dw-up    只起直播电商数仓 mysql-dw（3307）"
	@echo "dw-data  生成数仓数据，ARGS 可传 --orders 20000 --days 60 --reset"
	@echo "token    命令行走 PKCE 换 token（ARGS=--rotation-check 验证 refresh 轮换）"
	@echo "verify   全量静态检查 + 单测 + 迁移自检（CI 本地同款）"
	@echo "recall-rebuild  重建召回索引（schema_doc / example_qa / col_value）"
	@echo "recall-eval     跑 100 题召回评测，输出 docs/eval/w6-recall-baseline.*"
	@echo "regression  W9 安全回归（权限 54 应拦 + 注入 15），ARGS=--gate --run-id N 顺带算门禁"

up:
	$(COMPOSE) up -d --wait

down:
	$(COMPOSE) down

down-clean:
	$(COMPOSE) down -v

# 验收重放：删卷重建 + 迁移 + 种子 + 数仓；语义层由 insightql 启动时只灌 v1
dev-reset:
	pwsh scripts/dev/tasks.ps1 dev-reset

logs:
	$(COMPOSE) logs -f --tail=100

seed:
	$(COMPOSE) exec -T pg-uniauth psql -U uniauth_owner -d uniauth -v ON_ERROR_STOP=1 -f - < infra/db/uniauth/seed.sql

migrate:
	$(PY) alembic upgrade head

migrate-uniauth:
	cd backend/uniauth && ./mvnw -q flyway:migrate

dw-up:
	$(COMPOSE) up -d --wait mysql-dw

dw-data:
	$(DW_PY) scripts/gen_dw_data.py $(ARGS)

token:
	bash scripts/dev/oidc-token.sh $(ARGS)

verify:
	bash scripts/dev/verify.sh

recall-rebuild:
	$(PY) ../../scripts/dev/w6-recall-rebuild.py

recall-eval:
	$(PY) ../../scripts/dev/w6-recall-eval.py

regression:
	$(PY) ../../scripts/dev/w9-regression.py $(ARGS)
