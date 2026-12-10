# AGENTS.md · 问数服务（InsightQL / FastAPI）

> **作用域**：`backend/insightql/`。本文件补充 `../../AGENTS.md`，红线以根文件为准。
>
> **对齐依据**：`docs/02-功能详细设计.md` §5（召回）、§6（生成与校验）、§8.4（Badcase 闭环）、§9（模型与提示词）、§3.5（集成约束）、§10.3（审计事件）、§12.2（平台库 `t2sql`，22 张表，含 `audit_outbox` 与 `export_job`）；`docs/03-系统架构设计.md` §3.1（调用链）、§5（技术栈）、§8（可观测与审计）；`docs/01-需求分析说明书.md` §5.2；原型 `prototype/text2sql-prototype.html` 中 `app/*` 16 页。
>
> **服务定位**：Text2SQL 平台侧唯一业务后端。承担会话与 BFF、七步编排（七个 span）、召回、SQL 生成与 Guard、只读执行、洞察、评测、看板订阅。**不承担**身份认证、角色定义、密码校验、数据可见性判定。

---

## 1. 技术栈（版本按 `docs/03-系统架构设计.md` §5.1 锁定，不自行升级大版本）

| 组件 | 版本 | 用途 |
| --- | --- | --- |
| Python | 3.12 | 运行时 |
| FastAPI + Uvicorn | 0.115.x / 0.34.x | HTTP + SSE |
| Pydantic | 2.10.x | 请求、响应、模型输出结构校验 |
| SQLAlchemy | 2.0.x | 元数据库访问、只读执行、分页、超时中断 |
| sqlglot | 26.x | AST 解析、方言转换、行级条件注入、危险语句拦截 |
| Jinja2 | 3.1.x（`StrictUndefined`） | Prompt 渲染 |
| LangGraph | 0.2.x | 七步流水线状态机（与 7 个 span 对齐） |
| pymilvus | 2.5.x | Schema / 样例 / 值三级检索 |
| FlagEmbedding | 1.3.x | bge-m3 + bge-reranker |
| openai SDK | 1.x | 访问在线厂商 LLM 的 OpenAI 兼容接口（不自建推理节点） |
| Celery | 5.4.x | 评测、导出、订阅推送 |
| structlog | 24.x | JSON 日志 |
| OTel SDK | 1.2x | trace / metric / log |

包管理与工具：`uv` 或 `pip-tools` 锁定依赖，`ruff` + `mypy --strict`（新代码必须过），`pytest` + `pytest-asyncio`。禁止引入未在文档登记的重型框架（Django、Flask、Airflow 等）。

---

## 2. 目录与分层

```
backend/insightql/
├─ app/
│  ├─ main.py                 # 应用装配：路由、中间件、OTel、异常处理
│  ├─ api/v1/                 # 路由层：鉴权、校验、调 service、组装响应
│  │  ├─ ask.py               # POST /api/v1/ask（SSE）
│  │  ├─ queries.py           # 历史、详情、反馈、导出、取消
│  │  ├─ datasources.py       # 数据源与 Schema 同步
│  │  ├─ semantic.py          # 语义模型、指标、Join、发布
│  │  ├─ knowledge.py         # 术语、样例、文档
│  │  ├─ models.py            # 模型注册表与路由
│  │  ├─ prompts.py           # 模板与版本、门禁
│  │  ├─ eval.py              # 评测集、评测运行、报告
│  │  ├─ badcases.py          # Badcase 待办池：列表、详情、认领、状态推进
│  │  ├─ dashboards.py        # 看板、订阅（含立即试跑）
│  │  ├─ exports.py           # 导出任务：创建、查询、下载地址
│  │  └─ audit.py             # 审计对账 /api/v1/audit/reconcile
│  ├─ pipeline/               # LangGraph：状态、节点、条件边、回退
│  ├─ services/               # 领域服务：linking / prompt / generate / guard / execute / insight / audit /
│  │                          #   badcase / dashboard / export / channels / cron / scope_runner / reconcile
│  ├─ clients/                # uniauth、llm、milvus、redis、kafka、minio
│  ├─ repositories/           # SQLAlchemy 2.0 仓储，只此层写 SQL
│  ├─ schemas/                # Pydantic 模型（请求/响应/内部 DTO 分开）
│  ├─ core/                   # 配置、日志（JSON + 脱敏）、OTel、异常、权限码常量、指纹算法
│  ├─ workers/                # Celery：eval_run、export、dashboard_refresh、subscribe_push
│  └─ prompts/                # 6 个 Jinja2 模板的代码内骨架（线上以 DB 版本为准）
├─ migrations/                # Alembic，平台库 t2sql 的唯一 DDL 来源
├─ tests/
│  ├─ unit/  integration/  contract/  security/  evals/
└─ pyproject.toml
```

**依赖方向**：`api → services → repositories/clients`。反向依赖一律禁止；`pipeline` 可以被 `services` 调用，但 pipeline 不直接碰 HTTP 请求对象。跨层偷懒（在路由里写 SQL、在仓储里拼 Prompt）视为缺陷。

**DDL 归属**：平台库 `t2sql` 的迁移只由 `migrations/` 维护，禁止 `Base.metadata.create_all()`，禁止手工改表。认证库 `uniauth` 由认证服务用 Flyway 管理，本服务**不得直连**。

---

## 3. 配置与依赖注入

环境变量（与 `docs/03-系统架构设计.md` §6.6 一致）：

```
AUTH_ISSUER=https://auth.idp.local:8443
AUTH_CLIENT_ID=insightql_web
AUTH_CLIENT_SECRET=****
AUTH_REDIRECT_URI=https://bi.text2sql.local:8443/oauth/callback
AUTHZ_API=https://auth.idp.local:8443/api/v1
AUTHZ_CACHE_TTL=60
DATABASE_URL=postgresql+asyncpg://...
REDIS_URL=redis://...
MILVUS_URI=...
LLM_BASE_URL=https://<在线厂商域名>/compatible-mode/v1
OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318
INTERNAL_SERVICE_TOKEN=<服务身份令牌：后台订阅/导出取 data-scope 时带 X-Service-Token>
MINIO_ENDPOINT=localhost:9000 / MINIO_ACCESS_KEY / MINIO_SECRET_KEY / MINIO_BUCKET / MINIO_SECURE
EXPORT_TTL_DAYS=7 / EXPORT_ROW_LIMIT=100000
DASHBOARD_SCHEDULER_INTERVAL=30 / DASHBOARD_SCHEDULER_BATCH=10
FEISHU_SIGN_SECRET=**** / SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASSWORD / SMTP_FROM
OTEL_TRACE_SAMPLE_RATIO=1.0
```

- 配置用 `pydantic-settings` 定义 `Settings`，启动时校验必填项，缺配置**启动失败**而不是运行到一半报错。
- 配置对象通过 FastAPI `Depends` 注入，不在模块顶层 `os.getenv`。
- `AUTHZ_CACHE_TTL` 硬性上限 60，代码里再校验一次（`min(cfg, 60)`）。
- 数据库连接池分两类：**元数据库可写**、**数据源只读**。只读池必须设置 `default_transaction_read_only=on` 与语句超时，禁止与元数据库共用。

---

## 4. 认证与授权集成（最容易被写错的部分）

一次问数的顺序固定，不许并行跳过：

1. 网关/中间件验签 JWT（`aud=text2sql`、`exp`），本地 JWKS 缓存，禁止每次请求 introspection。
2. `authz.check("text2sql:chat:ask")`，失败返回 403 `AUTHZ_DENIED`。
3. `GET /api/v1/data-scope` 拿 `tables` / `row_filter` / `deny_columns` / `mask_columns` / `policy_hash`。
4. 用 `tables` **裁剪后的 Schema 子集**做召回；`deny_columns` 从上下文里删掉，不是提示模型「不要用」。
5. Guard 把 `row_filter` 注入 AST 的 `WHERE`。
6. 执行前把 `policy_hash` 写进 `query_log` 与审计事件。

硬性要求：

- 业务代码里只允许出现权限码常量（`core/permissions.py` 集中定义 11 个），不允许出现角色名（`analyst`、`admin`）判断。
- 授权失败、`data-scope` 超时、`policy_hash` 缺失 → **拒绝执行**，不允许「降级为无过滤查询」。
- 缓存键 `t2sql:authz:{app}:{sub}`，TTL ≤ 60s，收到 `policy.changed` 后按 `app` 全量清空；不得只清当前用户。
- `mask_columns` 在结果序列化层统一处理，禁止各接口各写一套脱敏。

当前 11 个权限点：`text2sql:chat:ask`、`text2sql:sql:view`、`text2sql:query:export`、`text2sql:query:cancel`、`text2sql:datasource:manage`、`text2sql:semantic:edit`、`text2sql:semantic:publish`、`text2sql:knowledge:manage`、`text2sql:eval:run`、`text2sql:audit:read`、`text2sql:admin`。

---

## 5. 七步流水线契约（七个 span）

状态机状态：`received → authz → linking → generating → guarding → executing → insight → done`，异常分支 `clarify` / `failed` / `denied`。

| 步 | 节点职责 | 失败处理 |
| --- | --- | --- |
| ① 意图解析 | 只对指标口径缺失澄清；时间按近 7 天、维度按全站汇总兜底 | 指标听不出来 → `clarify` 反问，不硬答 |
| ② 两阶段 Schema Linking | 先选表（≤ 8 张），再在表内选字段（≤ 30 列），值检索补枚举 | 无命中 → 二次召回；仍无 → 提示换问法 |
| ③ 权限注入 | 行级条件、禁用列、掩码规则进入上下文与 AST | 缺 `row_filter` → 拒绝 |
| ④ SQL 生成 | 按复杂度路由模型，Jinja2 渲染模板 | 超时/限流 → 降级路由 |
| ⑤ AST 校验 | 语法、方言、只读、单语句、禁用表列、强制 LIMIT | 失败回灌修正，**最多 2 次**，超限返回 `SQL_REJECTED` |
| ⑥ 只读执行 | 超时 30s、扫描 200 万行熔断、分页返回 | 熔断提示缩小范围，不重试大查询 |
| ⑦ 结果与洞察 | 表格 + 图表 + ≤ 3 条结论 | 洞察失败不影响表格返回 |

**不许把整库 Schema 塞进上下文**。召回上下文有硬上限（表 ≤ 8、列 ≤ 30、Few-shot 3~5 条），超限裁剪而不是截断字符串。

**Span 名固定七个业务步**：`t2sql.authz`、`t2sql.schema_link`、`t2sql.prompt_render`、`t2sql.generate`、`t2sql.guard`、`t2sql.exec`、`t2sql.insight`。外层只允许两个容器 span：`t2sql.http`（请求根）与 `t2sql.ask`（一次问数父节点），七个业务 span 必须挂在其下形成单 trace；不要自创 `step1`、`llm_call` 这类名字。属性名见 `docs/03-系统架构设计.md` §8.3。

**`query_log.step_ms` 的键固定为** `decode`、`recall`、`generate`、`guard`、`execute`（与 DDL 注释一致），用于回填各阶段耗时；前端时间线只展示 6 步（意图/召回/生成/校验/执行/洞察），审计上报是异步的、不设 span。span、指标 `step`、前端 6 步、`step_ms` 5 键的对应关系见 `docs/04-开发计划/00-总览与口径裁定.md` §3.2，新增阶段必须同时改这四处与看板。

---

## 6. Prompt 规范

- 一个阶段一个模板，共 6 个：`intent_parse`、`schema_link`、`sql_generate`、`sql_fix`、`insight_summary`、`refusal`。业务代码禁止出现任何 Prompt 文本。
- 变量白名单 8 个：`question`、`dialect`、`schema`、`metrics`、`row_filter`、`deny_columns`、`examples`、`history`。出现白名单外变量 → 渲染失败返回 500，**不许静默降级**。
- `question` 只能作为变量值插入，禁止拼进系统段；这是防提示注入的第一道闸。
- 模板渲染失败、版本不存在、变量缺失，都按 `PROMPT_RENDER_FAILED` 处理并记录 `prompt.template`、`prompt.version`。
- 模板变更走四道门禁：私有集 EX ≥ 线上 -0.5pt、权限回归 100%、注入用例 0 越界、成本增量 ≤ 5%。发布记 `prompt.publish` 审计。
- 模板版本编码形如 `sql_generate@v12`，写进 `query_log.prompt_version`，缺这个字段的查询无法归因。

---

## 7. 模型调用与路由

- 模型元数据只在 `t2sql.model_config` 里，代码里禁止写死模型名、endpoint、单价。
- Key 只存 `kms://...` 引用，运行时由 KMS 客户端解析；日志、异常、Prompt 上下文都不出现明文。
- 路由规则：召回表 ≤ 1 且字段 ≤ 6 → `v3-lite`；多表 Join 或命中指标 → `v3`；Guard 失败重试 → `v3`。
- 降级链路必须显式配置：`v3 → v3-lite → 人工`；外网模型默认禁用。
- 调用必须带 `gen_ai.*` 属性与 `user.id`、`session.id`；超时、重试次数来自配置，不写死。
- 模型输出先过 JSON Schema / Pydantic 校验，再进 Guard。**模型输出永远不可信**：不解析就直接执行的路径不存在。

---

## 8. SQL Guard 与执行（安全底线）

Guard 用 `sqlglot` 做 AST 级检查，禁止用正则「大概看一下」：

- 单语句；出现分号分隔的多语句直接拒绝。
- 只允许 `SELECT` / `WITH`；出现 `INSERT/UPDATE/DELETE/DDL/GRANT/CALL` 拒绝，记 `sql.blocked`。
- 表与列必须在本次召回的 Schema 白名单内；出现 `deny_columns` 拒绝。
- 强制 `LIMIT`：缺省取 `datasource.max_rows`（默认 5000），硬上限 10000；禁止 `SELECT *` 直接下发。
- 注入 `row_filter` 后再做一次 AST 复核，确认条件没被 `OR` 或子查询绕过。
- 方言适配（Doris / MySQL / PostgreSQL / ClickHouse）通过 `sqlglot` dialect 参数，不手工拼字符串。
- 执行走只读连接池：`statement_timeout=30s`，扫描行数超 200 万熔断，`EXPLAIN` 预检拒绝笛卡尔积。
- 结果返回前按 `mask_columns` 脱敏；单元格值不写日志、不进 trace，只记 `db.rows_returned` 与 `db.scan_rows`。
- SQL 指纹算法（去字面量、去空白、小写归一 → sha256 前 32 位）只允许有一份实现，供 `query_log` 与审计共用。

**绝对禁止**：`text(sql)` 拼接、f-string 拼 SQL、把用户问题当表名/列名、把 LLM 原始输出直接 `execute`、为「临时排查」开只读绕过开关。

---

## 9. 数据与异步

- 元数据库表名以 `docs/02-功能详细设计.md` §12.2 为准：`datasource`、`ds_table`、`ds_column`、`semantic_model`、`metric`、`join_path`、`term`、`sample_qa`、`prompt_template`、`prompt_version`、`model_config`、`query_log`、`feedback`、`badcase`、`dashboard`、`dashboard_subscription`、`eval_dataset`、`eval_case`、`eval_run`、`eval_case_result`、`export_job`、`audit_outbox`（平台侧审计投递队列，与业务变更同事务）。新增表先改文档。
- Redis 键统一 `t2sql:{domain}:{id}`，必须设置 TTL；会话态、结果缓存、权限缓存分开前缀，禁止 `KEYS *` 扫描。
- Milvus 集合按用途拆：`schema_doc`、`col_value`、`example_qa`（与 `docs/02-功能详细设计.md` §5.2 一致）；写入必须带 `datasource_id` 与 `model_version`，便于重建。
- Celery 任务必须幂等：评测按 `eval_run_id` 去重，导出按 `query_id` 去重，订阅推送按 `(dashboard_id, period)` 去重。
- 长任务不占 HTTP 连接：导出、评测、看板刷新一律异步，接口只返回任务 ID。
- **后台任务取数一律走 `scope_runner.run_scoped()`**：先取 data-scope（服务身份 `sub` + `X-Service-Token`）→ 快照列白名单 → Guard → 只读执行。禁止在后台任务里绕开 Guard 直连数据源，也禁止「取不到范围就降级为全量」。
- 看板订阅按 `dashboard_subscription.created_by` 执行，导出按 `export_job.subject_id` 执行；不得用服务账号身份查业务数据（否则行级过滤失效，等价越权）。
- 通道推送失败：订阅连续 3 次置 `dead` 并停用并告警，导出写 `error_code` 不回显内部错误；`target` 以 `dry://` 开头或凭据缺失时走 dry-run，只在本地与演练使用。
- 看板 `sql_text` 原样执行，不做占位符替换；需要按时间刷新就在查询里写死口径，改口径即改 SQL 并留版本。

---

## 10. 审计（transactional outbox）

- 审计事件与业务变更**同事务**写入 `t2sql` 的 outbox 表，再由 relay 批量投递认证中心 `/api/v1/audit/events`；禁止直接 `producer.send()` 或后台线程随手发。
- 平台侧 11 个事件：`data.query`、`data.deny`、`data.export`、`sql.blocked`、`semantic.publish`、`prompt.publish`、`model.config.change`、`datasource.create`、`datasource.delete`、`dashboard.share`（未启用）、`dashboard.push`。
- `data.query` 必填：`subject`、`datasource`、`tables`、`sql_fingerprint`、`rows_returned`、`policy_hash`、`trace_id`。审计里只放指纹，不放完整 SQL；完整 SQL 留在 `query_log.sql_text`，用 `trace_id` 关联。
- 事件必须带稳定 `event_id`（UUIDv7）用于幂等；relay 失败指数退避，最多重试 24h。
- 新增事件 → 同步更新文档 10.6 节与对账口径，否则等于没写。

---

## 11. API 与流式返回

- 路径风格：`/api/v1/{resource}`，动作用子路径（`/queries/{id}/feedback`），不用动词当资源名。
- 提交与流式分离：`POST /api/v1/ask` 只返回 `query_id` 与流式地址；`GET /api/v1/ask/{id}/stream` 走 SSE（`EventSource` 不能带 Authorization 头，前端用 `fetch` + `ReadableStream`）。
- SSE 事件类型固定 6 + 1：`recall`、`generate`、`guard`、`execute`、`insight`、`done`，失败为 `error`；每帧统一 `{event, stage, elapsed_ms, payload}`，`meta`（query_id、session_id）、`sql`（生成 SQL 与 Guard 结果）、`table`（列定义 + 分页游标）、`chart`（类型 + 配置）都在 `payload` 内，**不单列为事件类型**（与 `docs/02-功能详细设计.md` §2.2 一致）。
- SSE 每帧 `data` 为 JSON，带 `seq` 单调递增；客户端断线重连按 `seq` 续传，不允许重跑整条流水线。
- 列表接口统一游标分页（`cursor` + `limit`），不用 `offset` 翻大页。
- 响应字段用 `snake_case`；对外暴露的枚举值固定小写（`success` / `denied` / `failed` / `timeout`）。
- OpenAPI 由代码生成，`/api/v1/openapi.json` 供前端生成类型；破坏性变更必须升版本并在文档登记。

---

## 12. 日志、指标、告警

- `structlog` JSON，固定字段 `ts`、`level`、`service=insightql`、`trace_id`、`sub`、`event`、`duration_ms`、`error_code`。
- 指标命名与标签严格按 `docs/03-系统架构设计.md` §8.4：`t2sql_ask_total`、`t2sql_pipeline_step_seconds`（`step` 只允许 7 个固定值，与 7 个 span 同名）、`t2sql_sql_exec_seconds`、`t2sql_llm_tokens_total`、`t2sql_authz_deny_total`、`t2sql_eval_ex_ratio`、`t2sql_audit_outbox_pending`、`t2sql_audit_relay_lag_seconds`、`t2sql_audit_reconcile_diff`。
- 标签禁止 `user_id`、`query_id`、`trace_id`；下钻用 exemplar 跳 trace。
- 日志中禁止：完整 SQL 参数、结果单元格、Authorization、Prompt 原文（只记模板名与版本）。

---

## 13. 测试与质量门禁

| 类型 | 要求 |
| --- | --- |
| 单元 | Guard 的拦截矩阵（DDL、DML、多语句、`SELECT *`、越权列、`OR` 绕过）、指纹稳定性、脱敏函数 |
| 集成 | 用 Testcontainers 起 PG + Redis；Milvus 可用 mock；LLM 用固定响应的 stub |
| 契约 | `data-scope` / `batch-check` 响应用 JSON Schema 校验，字段缺失即失败 |
| 安全 | 提示注入用例（要求忽略规则、要求输出其他表）、越权列、超时熔断 |
| 评测 | 私有集 EX 回归，低于基线 -0.5pt 阻断合并 |

`ruff check` + `ruff format --check` + `mypy app` 必须全绿；新增公共函数必须有类型标注与 docstring（中文，说明业务口径）。

---

## 14. 禁止清单（本服务）

1. 不建 `user` / `role` / `permission` 表，不自建登录、不发密码。
2. 不在业务代码硬编码角色名、模型名、表名白名单。
3. 不允许无 `row_filter` 执行、不允许 `deny_columns` 仅靠 Prompt 约束。
4. 不允许字符串拼 SQL、不允许执行模型原始输出。
5. 不允许把完整 Schema、完整结果集、完整 SQL 写进日志或 trace。
6. 不允许跳过 Guard 的「快速通道」，也不允许为性能关掉熔断。
7. 不允许把审计塞进 Kafka 直发或 Loki。
8. 不允许在 `query_log` 存姓名、工号、手机号（问题文本先脱敏）。
9. 不允许 `SELECT *` 直接下发、不允许无 `LIMIT` 查询。
10. 不允许修改 `docs/` 之外的口径定义（指标口径只在语义层与文档里）。

---

## 15. 交付前自检

- [ ] 新接口带权限点，且权限码在 `core/permissions.py` 中已登记并被认证中心注册。
- [ ] 涉及数据返回的接口已应用 `mask_columns`。
- [ ] 失败路径有明确错误码，不返回 200 + 空数据。
- [ ] 新增 span / 指标已接 OTel，名称符合约定。
- [ ] 涉及写操作（发布、配置变更、导出）已写审计事件与 outbox。
- [ ] `query_log` 能回答：谁、问了什么、用了哪个模型与模板版本、耗时、成本、当时 `policy_hash`。
- [ ] 测试覆盖新增分支，`mypy` 与 `ruff` 通过。