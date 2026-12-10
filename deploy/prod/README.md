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

# 1. 生成 .env（随机口令 + 自动探测公网出口地址推导 8 个访问地址）
#    云主机默认路由拿到的是内网 IP，所以 init 先问外部服务要出口地址；
#    若探测不准（NAT 网关、前置 SLB），用 rehost 一步改掉全部地址
cd deploy/prod
chmod +x deploy.sh
./deploy.sh init

# 2. 填 4 个真值：LLM_PRIMARY_MODEL / LLM_LITE_MODEL / KMS_LLM_SQL_V3 / KMS_LLM_SQL_V3_LITE
vi .env

# 3. 一条命令起全套（构建 → 迁移 → 种子 → 启动 → 同步 Schema/索引 → 自检）
./deploy.sh up

# 4. 造演示数仓数据（21 张表，默认 30 天 3000 单）；再造一次索引，列值文档才有内容
docker compose --profile tools run --rm dw-seed
./deploy.sh sync
```

想省一次 `sync`，就把造数提到 `up` 之前：`docker compose up -d --wait mysql-dw` 先建表，`docker compose --profile tools run --rm dw-seed` 造数，再 `./deploy.sh up`（`up` 末尾会自动补索引）。

`./deploy.sh up` 的顺序是刻意排的，每一步都能重复跑：

1. 起 PG / Redis / MySQL / MinIO 并等健康；
2. 把 `uniauth_app` 账号口令换成 `.env` 里的（init 脚本建角色时用的是固定口令，不换则 uniauth 连不上会 crash-loop）；
3. 起认证中心，Flyway 建表；
4. 灌种子（1 超管 / 2 角色 / 1 应用 / 11 权限点），把 OIDC 客户端回调地址、client_secret、两个初始账号口令改成部署值，重启认证中心丢掉进程内客户端缓存；
5. `alembic upgrade head` 建平台库，登记数据源 `live_dw`（`host=mysql-dw`，只读账号）；
6. 起全部服务，等控制台可访问后同步数据源 Schema 并重建召回索引，最后跑自检。

首次启动 Langfuse 要跑 ClickHouse 建表，通常 1–3 分钟才出登录页。

## 4. 三类数据从哪来

### 数仓（MySQL `live_dw`）

21 张表由 `infra/db/dw/01-schema.sql` 在数据卷首次初始化时建（`mysql-dw` 的 initdb），`02-ro-user.sql` / `03-writer-user.sql` 建两个账号：`t2sql_ro` 只读 14 张 dim/dws/ads，`dw_writer` 可写。**表结构有、数据为空**，靠造数脚本填：

```bash
docker compose --profile tools run --rm dw-seed
# 换规模：改 .env 里的 DW_SEED_ARGS（"…" 必须有），再跑同一条命令
```

编排里 `dw-seed` 是一次性容器（`python:3.12-slim` + `pip install pymysql`），挂 `scripts/` 跑 `gen_dw_data.py`，参数 `--orders/--days` 控制订单量与回溯天数，默认 3000 单 / 30 天。默认只补齐不删表，要重来加 `--reset`。造数是幂等之外的操作：重复跑会累加订单，换规模前先 `--reset`。

### 召回索引（口语里的「向量库」）

单机**没有 Milvus**，`VECTOR_STORE=memory`，索引在 insightql 进程内存里、不落盘。它的内容不是单独灌的，而是从四处现算：

| 来源 | 取自 |
| --- | --- |
| 表列文档 | `t2sql.datasource_table/column`（数据源 Schema 快照） |
| 术语 | `semantic_term`（语义层同义词） |
| 样例问答 | `semantic_sample`（最多 200 条） |
| 列值文档 | 直连数仓对低基数列做 `DISTINCT` 限量取样 |

所以关键动作是**先有 Schema 快照**。`datasource` 行是 SQL 直接插的，绕过了创建接口的同步逻辑，`./deploy.sh sync` 补这一步（容器内跑 `bootstrap_semantic.py`：`sync` → `rebuild`），`up` 末尾会自动执行一次。

索引是懒加载的：进程重启后第一次问数自动重建，TTL 30 分钟。也可以手动重建 —— 管理台「召回索引」页，或 `POST /api/v1/recall/rebuild`（需 manage 权限，浏览器会话即可）。状态查询 `GET /api/v1/recall/status` 会给出 tables / columns / terms / examples / values 与当前 embedder、store 模式。

Embedding 默认走本地哈希兜底（`EMBEDDING_BASE_URL` 为空），能用但语义召回弱；配了 OpenAI 兼容的 bge-m3 端点后自动切 HTTP。要真正持久化向量，起一个 Milvus 再把 `VECTOR_STORE` 改 `auto`、填 `MILVUS_URI`，索引仍然可重建，不要当成有状态数据备份。

**造数在 `up` 之后跑的，记得补一次 `./deploy.sh sync`**，否则列值文档是空的。

### 账号

认证中心是唯一身份源，平台库只存 `subject_id`，不建 user/role 表。

- 种子在 `infra/db/uniauth/seed.sql`：超管 `admin`（`sub_10001`）、分析师 `analyst01`（`sub_10002`）、2 个角色、应用 `insightql_web`、11 个权限点，全部 `ON CONFLICT DO NOTHING`。
- 口令不是种子里那个 `dev` 值：`init` 时随机生成写进 `.env`（`UNIAUTH_ADMIN_PASSWORD` / `UNIAUTH_ANALYST_PASSWORD`），`up` 用 `pgcrypto` 的 `crypt(..., gen_salt('bf', 10))` 把 `uniauth.credential` 改写成 bcrypt。`init` 结束时会把登录地址和口令直接打印出来。
- 后续加人走管理台（302 到认证中心）或 `POST /api/v1/users`，权限点按 `应用:资源:动作` 注册，不要在前端写角色判断。
- 外围账号各自独立：Grafana `admin`、Langfuse `admin@insightql.local`，口令同样在 `.env`。忘了就 `grep -E 'PASSWORD' .env`。

## 5. 部署后必须验证的 4 件事

```bash
./deploy.sh health          # 5 个入口 + 登录页全绿
```

1. **登录闭环**：浏览器打开 `http://<PUBLIC_HOST>:8080` → 302 到 `:8081/login` → 登录 → 回调回控制台。回到控制台失败，多半是 `uniauth.app.redirect_uris` 与 `.env` 的 `AUTH_REDIRECT_URI` 不一致。
2. **令牌验签**：`curl http://<PUBLIC_HOST>:8081/.well-known/jwks.json` 能返回 keys。这个地址漏配，所有请求都是 401。
3. **权限 60s 生效**：管理台把某用户 `region` 从「华东」改「华南」，60s 内下一次提问的 `WHERE` 条件必须变化。这是唯一能证明「权限缓存 TTL + `policy.changed` 订阅」真的接对了的办法。
4. **观测三连**：Grafana 打开三张盘有数据；Langfuse 有一条 `t2sql.ask` 的 trace；控制台「链路」页点 Loki / Tempo 深链能落到同一次 `trace_id`。

## 6. 运维

```bash
./deploy.sh ps                 # 容器状态
./deploy.sh logs insightql     # 单服务日志
./deploy.sh down               # 停服务，保留数据卷
./deploy.sh destroy            # 连数据卷一起删（要输入 destroy 确认）
```

换 IP 或换域名用 rehost，不要手改 .env —— 它要同时改 9 个值并重灌回调地址：

```bash
./deploy.sh rehost 203.0.113.9          # 换地址（沿用当前 scheme）
./deploy.sh rehost bi.example.com https # 上 TLS（前置 Nginx/SLB 终止）
```

它做三件事：改 `PUBLIC_HOST` + 6 个派生 URL + `COOKIE_SECURE`；重跑 `seed` 把 `uniauth.app.redirect_uris` 换成新地址；强制重建 insightql / console / auth-web / mp-web / grafana / langfuse-web。注意 `seed` 会用 `.env` 里的口令重置 `admin` / `analyst01`。

升级代码：`git pull && ./deploy.sh up`。迁移是 `upgrade head`，种子与客户端配置都是幂等写，重复执行不会产生脏数据。

跨服务发布顺序按 docs/03 §9.2：认证中心向后兼容优先，平台后发；回滚先回平台再回认证中心。

备份最小集（其余都可重建）：

```bash
docker compose exec -T pg-t2sql  pg_dump -U t2sql_owner -d t2sql   | gzip > t2sql-$(date +%F).sql.gz
docker compose exec -T pg-uniauth pg_dump -U uniauth_owner -d uniauth | gzip > uniauth-$(date +%F).sql.gz
```

## 7. 已知取舍

- **默认 HTTP**：`COOKIE_SECURE=false`、`AUTH_REDIRECT_URI` 为 `http://`。生产对外必须在前置 SLB / Nginx 上做 TLS，然后把 `.env` 里的 `PUBLIC_SCHEME` 改 `https`、`COOKIE_SECURE` 改 `true`，重跑 `./deploy.sh seed` 让回调地址与客户端注册同步。
- **`PUBLIC_HOST` 用 IP 还是域名**：容器内会把 `PUBLIC_HOST` 解析到宿主机网关（`extra_hosts`），所以公网 IP、内网 IP、域名都成立。前提是这台机器就是 `PUBLIC_HOST` 指向的那台；如果前面还有一层负载均衡，需要把 `extra_hosts` 换掉。`init` 默认问外部服务要出口 IP，云主机 NAT 场景下这就是浏览器该访问的地址；探测不准时用 `./deploy.sh rehost` 覆盖。
- **Grafana 匿名 Viewer**：控制台的 Loki / Tempo 深链要能直接点开，默认 `GRAFANA_ANONYMOUS=true`。站点要暴露到不可信网络时改 `false`，用 `admin` + `.env` 里的口令登录。
- **数仓是演示数据**：`t2sql_ro` / `dw_writer` 的口令由 `infra/db/dw/*.sql` 固定，只授权 14 张 dim/dws/ads 表。接真实数仓时把 `KMS_DS_LIVE_DW_RO` 换成真实只读账号，并在数据源页面改 host。
- **小程序**：`MP_APPID` 为空时 `/api/v1/mp/login` 的微信渠道不可用，H5 页面能打开但只能走账号口令登录，且需要 `MP_DEV_LOGIN=true`（否则返回 403 `AUTHZ_DENIED`，这是默认值）。微信小程序包用 `pnpm --filter @insightql/mini build:mp-weixin` 单独上传，不走这套容器。
- **单点**：所有中间件单实例，没有主备。适合 POC、内部上线与客户演示；要 HA 按 docs/03 §6.3 拆机部署。

## 8. 本目录文件

| 文件 | 作用 |
| --- | --- |
| `docker-compose.yaml` | 全部服务的编排（业务 + 边缘 + 观测），资源上限与健康检查 |
| `.env.example` | 配置模板；实际 `.env` 由 `deploy.sh init` 生成，权限 600 |
| `deploy.sh` | init / up / seed / migrate / sync / health / logs / down / destroy |
| `bootstrap_semantic.py` | 容器内执行：同步数据源 Schema → 重建召回索引 |
| `nginx/console.conf` | 问数端站点（SSE 关缓冲、长超时） |
| `nginx/auth.conf` | 认证端站点（管理台 + OIDC + `/.well-known`） |
| `nginx/mp.conf` | 小程序 H5 站点 |
| `observability/prometheus.yml` | 生产抓取目标（容器网络名，`env=prod`） |

复用而非复制：Tempo / Loki / Collector 配置、Grafana 数据源与三张盘、告警规则、数据库初始化 SQL 都直接挂 `infra/` 下已有多年的那份，避免两套配置漂移。

前端镜像新增两个 Dockerfile：`frontend/Dockerfile.admin`（管理台）、`frontend/Dockerfile.mini`（uni-app H5）。