# InsightQL · Text2SQL 平台设计（InsightQL + UniAuth + 可观测栈）

一个可以参考落地的 Text2SQL 产品设计包：需求、功能详细设计、系统架构，配双系统高保真原型、小程序端评估、可观测与审计方案。

## 文档地图

三份文档按「需求 → 功能 → 架构」递进，各管一层，冲突时以主题归属文档为准。

| 文档 | 内容 | 什么时候看 |
| --- | --- | --- |
| [docs/01-需求分析说明书.md](docs/01-需求分析说明书.md) | 定位、四个硬指标、角色与场景、FR-01~FR-10 功能需求、非功能需求、端形态、验收与边界 | 讨论「做什么、做到什么程度」 |
| [docs/02-功能详细设计.md](docs/02-功能详细设计.md) | 十模块流程与状态、Prompt 与模型路由、认证中心功能、审计事件、页面清单、三库表结构（含 DDL 与字段注释） | 写代码、写测试、查字段口径 |
| [docs/03-系统架构设计.md](docs/03-系统架构设计.md) | 架构决策、分层视图、调用链、接口契约、技术栈、部署拓扑与机器清单、容量、可观测与审计、容灾 | 部署、评审、排障 |
| [docs/04-开发计划/](docs/04-开发计划/) | P0 最小闭环、WBS、W1–W4 任务与 DoD | 排期、验收 |
| [docs/contracts/](docs/contracts/) | OpenAPI 草案、SSE 帧 Schema、错误码、契约冻结记录 | 前后端联调、契约测试 |
| [docs/eval/](docs/eval/) | 50 题题库、标准 SQL、口径疑问清单 | 评测、出题、口径对齐 |
| [docs/05-development/branching.md](docs/05-development/branching.md) | 分支策略与合并规则 | 提交 PR 前 |
| [docs/05-development/dw-dataset.md](docs/05-development/dw-dataset.md) | 直播电商数仓表清单、口径、账号与生成参数 | 造数、比对口径 |
| [docs/05-development/w2-delivery.md](docs/05-development/w2-delivery.md) | W2 交付：数据源接入、策略引擎、评审点复验命令 | W2 验收、交接 |
| [docs/05-development/w3-delivery.md](docs/05-development/w3-delivery.md) | W3 交付：编排状态机、SSE 通道、Prompt 与模型、轻量召回 | W3 验收、交接 |
| [docs/05-development/w4-acceptance.md](docs/05-development/w4-acceptance.md) | W4/P0 验收：Guard 与只读执行、安全回归、基线评测、部署回滚骨架、P1 遗留清单 | P0 阶段评审 |

## 目录

```
text2sql/
├─ docs/
│  ├─ 01-需求分析说明书.md      # 需求与验收口径
│  ├─ 02-功能详细设计.md        # 模块设计 + 数据库设计（平台库 20 / 认证库 13 / 数仓 21 张表）
│  ├─ 03-系统架构设计.md        # 架构 / 部署 / 可观测
│  ├─ 04-开发计划/              # P0 最小闭环与 WBS
│  ├─ 05-development/           # 分支策略、数仓数据集、W2 交付说明
│  ├─ contracts/                # OpenAPI、SSE、错误码
│  └─ eval/                     # 题库、SQL 规范、口径疑问
├─ prototype/
│  └─ text2sql-prototype.html   # 高保真原型（单文件，29 个页面，可直接双击打开）
├─ deploy/
│  └─ prod/                     # 单机生产部署（compose + 5 个站点 + 观测栈），见 deploy/prod/README.md
├─ backend/
│  ├─ insightql/                # 问数服务（Python 3.12 + FastAPI）
│  └─ uniauth/                  # 认证服务（JDK 21 + Spring Boot 3.5）
└─ frontend/                    # Vue 3.5 + TypeScript 5.7（Web 控制台 + 小程序）
```

## 本地起全栈（30 分钟）

前置：Docker Desktop、JDK 21（`JAVA_HOME` 指向 21）、Python 3.12 + uv、Node 22 + pnpm 10。

```bash
cp .env.example .env                       # 本地默认口令，勿用于生产
# 全容器方式：docker compose up -d --wait 同时构建并起业务镜像（insightql / uniauth / console）与有状态依赖
docker compose up -d --wait                # PG 17 ×2、Redis 7.4 ×2、MinIO、Nginx、业务容器

# 1) 认证库：Flyway 建 13 张表，再灌种子（1 超管 / 2 角色 / 1 应用 / 11 权限点）
cd backend/uniauth && ./mvnw -q flyway:migrate && cd ../..
docker compose exec -T pg-uniauth psql -U uniauth_owner -d uniauth -f - < infra/db/uniauth/seed.sql

# 2) 平台库：Alembic 建 P0 九张表
cd backend/insightql && uv sync --extra dev && uv run alembic upgrade head && cd ../..

# 3) 直播电商数仓（MySQL 8.0，3307）：21 张表 + 3000 单演示数据
docker compose up -d --wait mysql-dw
make dw-data                               # = uv run ... scripts/gen_dw_data.py

# 4) 认证中心 8081 + 问数服务 8080 + 控制台 5173
cd backend/uniauth && ./mvnw spring-boot:run -Dspring-boot.run.arguments=--server.port=8081
cd backend/insightql && uv run uvicorn app.main:app --port 8080
cd frontend && pnpm install && pnpm dev:console

# 5) 验收：302 → 登录 → 回调换 token → 11 个权限点
bash scripts/dev/verify.sh
bash scripts/dev/oidc-token.sh --rotation-check
```

`make up / make migrate / make seed / make dw-up / make dw-data / make token / make verify` 与上面等价（Windows 无 make 时执行 `pwsh scripts/dev/tasks.ps1 dw-data "--orders 3000"` 或直接跑 uv 命令）。

数仓的表清单、指标口径、账号权限与生成参数见 `docs/05-development/dw-dataset.md`。

## 快速开始（只看原型）

直接用浏览器打开 `prototype/text2sql-prototype.html`，顶部深色条可切换三套环境：

| 环境 | 模拟地址 | 页面 |
| --- | --- | --- |
| Text2SQL 平台 | bi.text2sql.local:8080 | 工作台、对话问数、看板、历史、数据源、语义模型、术语库、模型配置、提示词管理、评测、权限、模块地图、架构图、技术栈与部署、观测大盘、链路与日志 |
| 统一认证中心 | auth.idp.local:8081 | 登录、用户、组织、角色权限点、应用接入、数据权限策略、会话、审计（含 outbox 与对账） |
| 小程序 | 375×812 | 首页、问数、结果、看板、我的 |

## 设计主张

1. **语义层优先于 Prompt 技巧**——准确率的上限由元数据质量决定，不是模型。
2. **权限在生成前注入**——行级条件进 WHERE，无权限列不进上下文，而不是查完再遮。
3. **认证中心是授权决策的唯一来源**——业务系统不存密码、不定义角色，只做校验与执行。
4. **小程序只做三件事**——问数、看结果、订阅；建模与权限管理留在桌面端。
5. **四类数据不混存**——链路进 Langfuse / Tempo、指标进 Prometheus、运行日志进 Loki、审计进 PostgreSQL 分区表。
6. **模型与 Prompt 也是配置**——模型走注册表 + 路由 + 灰度，Prompt 走模板 + 变量白名单 + 四道发布门禁，两者都留审计。

## 说明

- 原型中的所有数据为演示数据，交互以页面跳转与状态展示为主，未接后端。
- 认证中心已落地 P0 骨架（`backend/uniauth`）：OIDC + PKCE S256、refresh 轮换、JWKS、种子数据与审计哈希链；完整管理台与数据范围求值排 P1/W2。
- 可观测与审计方案见 `docs/03-系统架构设计.md` 第 8 节：OTel Collector 四路导出、Prometheus 指标与告警、Loki 日志、审计 outbox + 哈希链。
- 表结构见 `docs/02-功能详细设计.md` 第 12 章：平台库 20 张、认证库 13 张、数仓 21 张，每张表与每个字段都有数据库级注释。
- 工程规则与红线见 `AGENTS.md`，各子目录的实现约束见对应目录下的 `AGENTS.md`。