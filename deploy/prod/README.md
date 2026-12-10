# InsightQL 单机生产部署（Ubuntu 22.04 / x86_64 / 8C32G）

一台机器跑完整套：认证中心、问数服务、三个前端站点、PostgreSQL ×3、Redis ×3、MySQL 数仓、MinIO、Langfuse、Prometheus / Loki / Tempo / Grafana / OTel Collector。

## 1. 对外入口

| 站点 | 默认端口 | 内容 | 反代去向 |
| --- | --- | --- | --- |
| 问数端 | 8080 | 控制台 SPA（`apps/console`） | `/api`、`/oauth` → `insightql:8080` |
| 认证端 | 8081 | 管理台 SPA（`apps/admin`）+ 认证中心 | `/api`、`/login`、`/logout`、`/oauth`、`/.well-known`、`/css` → `uniauth:8081` |
| 小程序 H5 | 8082 | uni-app H5 产物（`apps/mini`） | `/api` → `insightql:8080` |
| Grafana | 3001 | 三张盘 + Explore 深链 | Prometheus / Tempo / Loki |
| Langfuse | 3000 | LLM 单次追查（prompt / token / 成本） | 自带 PG / ClickHouse / Redis / MinIO |

管理台必须和认证中心**同源**（`JSESSIONID` + `XSRF-TOKEN` 才成立，docs/03 §6.6），所以认证端独占一个端口，而不是挂在问数端的某个路径下。三个站点各自的 `/api` 前缀互不冲突。

## 2. 资源分配（单机 8C32G）

| 组 | 服务 | 内存上限 |
| --- | --- | --- |
| 业务数据 | pg-t2sql 2G、pg-uniauth 1G、MySQL 1.5G、MinIO 0.5G | ~5G |
| 缓存 | redis-t2sql / redis-uniauth 各 384M | 0.75G |
| 应用 | insightql 2G、uniauth 1.75G、三个 Nginx 各 128M | ~4G |
| 观测 | ClickHouse 4G、Prometheus 1.5G、Tempo 1G、Loki 1G、Grafana 0.5G、Collector 0.5G | ~8.5G |
| Langfuse | web 1.5G、worker 1G、PG 1G、Redis 0.5G、MinIO 0.5G | ~4.5G |

合计约 23G，留 9G 给系统页缓存与构建缓存。容器日志按 50MB × 3 轮转。

单机不托管 Milvus 与 Kafka：`VECTOR_STORE=memory` 时召回退化为内存索引，功能可用；接入外部向量库后改 `auto` 即可。

## 3. 部署

```bash
# 0. 前置：Docker Engine 24+ 与 compose v2；当前用户可执行 docker
sudo apt-get update && sudo apt-get install -y curl openssl
sudo usermod -aG docker "$USER" && newgrp docker

# 1. 生成 .env（随机口令 + 按本机 IP 推导 5 个访问地址）
cd deploy/prod
chmod +x deploy.sh
./deploy.sh init

# 2. 填 4 个真值：LLM_PRIMARY_MODEL / LLM_LITE_MODEL / KMS_LLM_SQL_V3 / KMS_LLM_SQL_V3_LITE
vi .env

# 3. 一条命令起全套（构建 → 迁移 → 种子 → 启动 → 自检）
./deploy.sh up

# 4. 可选：造演示数仓数据（21 张表，默认 30 天 3000 单）
docker compose --profile tools run --rm dw-seed
```

`./deploy.sh up` 的顺序是刻意排的，每一步都能重复跑：

1. 起 PG / Redis / MySQL / MinIO 并等健康；
2. 把 `uniauth_app` 账号口令换成 `.env` 里的（init 脚本建角色时用的是固定口令，不换则 uniauth 连不上会 crash-loop）；
3. 起认证中心，Flyway 建表；
4. 灌种子（1 超管 / 2 角色 / 1 应用 / 11 权限点），把 OIDC 客户端回调地址、client_secret、两个初始账号口令改成部署值，重启认证中心丢掉进程内客户端缓存；
5. `alembic upgrade head` 建平台库，登记数据源 `live_dw`（`host=mysql-dw`，只读账号）；
6. 起全部服务，等控制台可访问后跑自检。

首次启动 Langfuse 要跑 ClickHouse 建表，通常 1–3 分钟才出登录页。

## 4. 部署后必须验证的 4 件事

```bash
./deploy.sh health          # 5 个入口 + 登录页全绿
```

1. **登录闭环**：浏览器打开 `http://<PUBLIC_HOST>:8080` → 302 到 `:8081/login` → 登录 → 回调回控制台。回到控制台失败，多半是 `uniauth.app.redirect_uris` 与 `.env` 的 `AUTH_REDIRECT_URI` 不一致。
2. **令牌验签**：`curl http://<PUBLIC_HOST>:8081/.well-known/jwks.json` 能返回 keys。这个地址漏配，所有请求都是 401。
3. **权限 60s 生效**：管理台把某用户 `region` 从「华东」改「华南」，60s 内下一次提问的 `WHERE` 条件必须变化。这是唯一能证明「权限缓存 TTL + `policy.changed` 订阅」真的接对了的办法。
4. **观测三连**：Grafana 打开三张盘有数据；Langfuse 有一条 `t2sql.ask` 的 trace；控制台「链路」页点 Loki / Tempo 深链能落到同一次 `trace_id`。

## 5. 运维

```bash
./deploy.sh ps                 # 容器状态
./deploy.sh logs insightql     # 单服务日志
./deploy.sh down               # 停服务，保留数据卷
./deploy.sh destroy            # 连数据卷一起删（要输入 destroy 确认）
```

升级代码：`git pull && ./deploy.sh up`。迁移是 `upgrade head`，种子与客户端配置都是幂等写，重复执行不会产生脏数据。

跨服务发布顺序按 docs/03 §9.2：认证中心向后兼容优先，平台后发；回滚先回平台再回认证中心。

备份最小集（其余都可重建）：

```bash
docker compose exec -T pg-t2sql  pg_dump -U t2sql_owner -d t2sql   | gzip > t2sql-$(date +%F).sql.gz
docker compose exec -T pg-uniauth pg_dump -U uniauth_owner -d uniauth | gzip > uniauth-$(date +%F).sql.gz
```

## 6. 已知取舍

- **默认 HTTP**：`COOKIE_SECURE=false`、`AUTH_REDIRECT_URI` 为 `http://`。生产对外必须在前置 SLB / Nginx 上做 TLS，然后把 `.env` 里的 `PUBLIC_SCHEME` 改 `https`、`COOKIE_SECURE` 改 `true`，重跑 `./deploy.sh seed` 让回调地址与客户端注册同步。
- **`PUBLIC_HOST` 用 IP 还是域名**：容器内会把 `PUBLIC_HOST` 解析到宿主机网关（`extra_hosts`），所以公网 IP、内网 IP、域名都成立。前提是这台机器就是 `PUBLIC_HOST` 指向的那台；如果前面还有一层负载均衡，需要把 `extra_hosts` 换掉。
- **Grafana 匿名 Viewer**：控制台的 Loki / Tempo 深链要能直接点开，默认 `GRAFANA_ANONYMOUS=true`。站点要暴露到不可信网络时改 `false`，用 `admin` + `.env` 里的口令登录。
- **数仓是演示数据**：`t2sql_ro` / `dw_writer` 的口令由 `infra/db/dw/*.sql` 固定，只授权 14 张 dim/dws/ads 表。接真实数仓时把 `KMS_DS_LIVE_DW_RO` 换成真实只读账号，并在数据源页面改 host。
- **小程序**：`MP_APPID` 为空时 `/api/v1/mp/login` 返回 503，H5 页面能打开但登录不了；微信小程序包用 `pnpm --filter @insightql/mini build:mp-weixin` 单独上传，不走这套容器。
- **单点**：所有中间件单实例，没有主备。适合 POC、内部上线与客户演示；要 HA 按 docs/03 §6.3 拆机部署。

## 7. 本目录文件

| 文件 | 作用 |
| --- | --- |
| `docker-compose.yaml` | 全部服务的编排（业务 + 边缘 + 观测），资源上限与健康检查 |
| `.env.example` | 配置模板；实际 `.env` 由 `deploy.sh init` 生成，权限 600 |
| `deploy.sh` | init / up / seed / migrate / health / logs / down / destroy |
| `nginx/console.conf` | 问数端站点（SSE 关缓冲、长超时） |
| `nginx/auth.conf` | 认证端站点（管理台 + OIDC + `/.well-known`） |
| `nginx/mp.conf` | 小程序 H5 站点 |
| `observability/prometheus.yml` | 生产抓取目标（容器网络名，`env=prod`） |

复用而非复制：Tempo / Loki / Collector 配置、Grafana 数据源与三张盘、告警规则、数据库初始化 SQL 都直接挂 `infra/` 下已有多年的那份，避免两套配置漂移。

前端镜像新增两个 Dockerfile：`frontend/Dockerfile.admin`（管理台）、`frontend/Dockerfile.mini`（uni-app H5）。