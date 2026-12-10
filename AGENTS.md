# AGENTS.md · InsightQL 项目总控规则

> **作用域**：本文件对仓库内所有目录生效。各子目录的 `AGENTS.md` 只能补充，不得放宽本文红线。
>
> **事实来源与优先级**：`docs/01-需求分析说明书.md`（需求与验收口径）→ `docs/02-功能详细设计.md`（模块设计与数据模型）→ `docs/03-系统架构设计.md`（技术栈、部署、接口契约、可观测）→ `prototype/text2sql-prototype.html`（29 页高保真原型）→ 本文件 → 通用工程经验。
>
> 文档之间冲突时按主题归属判定：需求范围与指标看 `01`，字段口径看 `02` 第 12 章，技术栈 / 部署 / 接口契约看 `03` 第 4、5、6 章；判完**顺手修正另一份**，不允许两套说法并存。本文与三份文档冲突时，以文档为准并回头修本文。

---

## 1. 项目定位

把「业务人员用一句话问数」做成可信、可治理、可运营的产品，而不是一个 Prompt Demo。四个硬指标决定一切架构取舍：

| 目标 | 量化口径 | 判定方式 |
| --- | --- | --- |
| 准 | 私有评测集执行准确率（EX）≥ 85% | 评测中心跑私有集，门禁低于线上 -0.5pt 禁止发布 |
| 快 | P95 端到端 ≤ 4s | `t2sql_pipeline_step_seconds` 定位到步 |
| 安全 | 越权查询拦截率 100% | 权限回归集必须全绿 |
| 可运营 | Badcase 闭环 ≤ 3 天 | 点赞/纠错 → 归因 → 补语义层 → 回归 |

三条不可动摇的判断，任何设计取舍先对照它：

1. **语义层优先于 Prompt 技巧**：准确率上限由元数据质量决定，模板只负责「选对象」。
2. **权限在生成前注入**：行级条件进 `WHERE`，无权限列根本不进模型上下文；不是查完再遮。
3. **准确率靠闭环**：Badcase → 补术语/样例/语义层 → 回归 → 灰度，这条链路的效率决定三个月后的准确率。

---

## 2. 仓库结构与服务边界

```
text2sql/
├─ AGENTS.md                  # 本文件：全局规则
├─ README.md                  # 项目说明与文档地图
├─ docs/
│  ├─ 01-需求分析说明书.md      # 定位、硬指标、角色场景、FR 清单、非功能、验收（唯一需求源）
│  ├─ 02-功能详细设计.md        # 十模块流程、Prompt 与模型路由、认证中心、审计事件、页面清单、三库表结构
│  └─ 03-系统架构设计.md        # 架构决策、分层与调用链、接口契约、技术栈、部署拓扑、容量、可观测
├─ prototype/
│  └─ text2sql-prototype.html  # 高保真原型（双系统 + 小程序，交互与文案基准）
├─ backend/
│  ├─ insightql/AGENTS.md      # 问数服务（Python 3.12 + FastAPI）
│  └─ uniauth/AGENTS.md        # 认证服务（JDK 21 + Spring Boot 3.5）
└─ frontend/AGENTS.md          # Vue 3.5 + TypeScript 5.7 前端与小程序
```

| 目录 | 服务 | 技术栈 | 本地端口 | 域名 |
| --- | --- | --- | --- | --- |
| `backend/insightql` | 问数服务（Text2SQL 平台 API） | Python 3.12 · FastAPI · LangGraph · sqlglot | 8080 | bi.text2sql.local |
| `backend/uniauth` | 认证服务（统一身份认证中心） | JDK 21 · Spring Boot 3.5 · Spring Authorization Server · Maven | 8081 | auth.idp.local |
| `frontend` | 控制台 + 认证管理台 + 微信小程序 | Vue 3.5 · TS 5.7 · Vite 7 · uni-app 3 | 5173 | 静态资源由 Nginx 托管 |

**边界规则（违反即视为架构缺陷，不是风格问题）**：

- 两套服务**独立数据库、独立 Redis、独立发布流水线**；不共享表，不做跨库 JOIN。
- 平台库 `t2sql` 中**不得出现** `user` / `role` / `permission` 表，只允许 `subject_id` 字符串外键。
- 唯一允许的通信方式：OIDC/OAuth2.1、认证中心 `/api/v1/*`、OTLP 单向推送。认证中心不回写业务库、不参与业务请求链路，挂掉不影响已签发令牌的使用（只影响登录）。
- 前端不做授权判定：菜单裁剪可以，但必须由后端返回的权限点驱动；不得在前端写「管理员可见」这类角色判断。

---

## 3. 全局红线（所有目录、所有语言通用）

| # | 红线 | 为什么 |
| --- | --- | --- |
| 1 | 平台库不建 `user` / `role` / `permission` 表，不自建登录表单 | 认证中心是唯一身份源，双份账号体系必然不同步 |
| 2 | 登录入口一律 302 到认证中心；禁止密码校验、禁止本地 session 表 | 同上 |
| 3 | 权限判断只能走 `authz.check(code)` / `batch-check`；禁止在业务分支硬编码角色名 | 权限回收要能立刻生效 |
| 4 | 执行 SQL 前必须拿到 `row_filter`、`deny_columns`、`policy_hash`；无权限列不进 Prompt 上下文 | 这是「安全」指标的实现方式 |
| 5 | 只读执行：单语句、无 DDL/DML、强制 `LIMIT`、超时 30s、扫描行数 200 万熔断 | 防止一个大查询拖垮数仓 |
| 6 | Token 只放内存 + HttpOnly Cookie，刷新失败即跳登录；禁止 `localStorage` / `sessionStorage` | XSS 直接等于账号泄露 |
| 7 | LLM / 数据源凭据只存 KMS 引用（`kms://llm/sql-v3`），代码、日志、Prompt 中不得出现明文 | 轮换凭据不应改代码 |
| 8 | 审计表 append-only：禁止 `UPDATE` / `DELETE`；审计日志不得写进 Loki | 日志栈会按时删数据，无法举证 |
| 9 | Prompt 只能从模板库渲染（Jinja2 `StrictUndefined`），禁止代码内拼 Prompt 字符串 | 变量白名单是防注入的第一道闸 |
| 10 | 指标标签禁止 `user_id` / `query_id` / `trace_id`；Loki label 禁止 `trace_id` | 高基数会打爆 Prometheus 与 Loki 索引 |
| 11 | 结果集单元格值、完整 SQL 参数、Authorization 头不得进日志与链路；只记行数、列名、SQL 指纹 | 观测数据本身也是泄露面 |
| 12 | 权限缓存 TTL 不得超过 60s，且必须订阅 `policy.changed` 主动失效 | 否则权限回收有最长 1 分钟窗口 |

需要「临时绕过」以上任一条时：先改文档、走评审，不接受在代码里加开关或 TODO。

---

## 4. 跨服务契约（唯一真相见 `docs/03-系统架构设计.md` 第 4 章）

### 4.1 平台 → 认证中心

| 用途 | 方法 | 路径 | 关键约束 |
| --- | --- | --- | --- |
| 授权码登录 | GET | `/oauth/authorize` | 必须带 PKCE，`redirect_uri` 精确匹配 |
| 换令牌 | POST | `/oauth/token` | `authorization_code` / `refresh_token` |
| 令牌校验 | POST | `/oauth/introspect` | 返回 `sub`、`scope`、`exp` |
| 用户信息 | GET | `/oauth/userinfo` | `openid`、`name`、`org_path` |
| 单点登出 | POST | `/oauth/logout` | 吊销会话 |
| 权限点校验 | POST | `/api/v1/authz/batch-check` | 批量，返回 `results[]`、`ttl`、`policy_hash` |
| 数据范围 | GET | `/api/v1/data-scope` | 返回 `tables` / `row_filter` / `deny_columns` / `mask_columns` / `policy_hash` |
| 审计上报 | POST | `/api/v1/audit/events` | 批量、异步、幂等，按 `event_id` 去重 |
| 事件订阅 | POST | `/webhooks` | `user.created` / `user.disabled` / `role.changed` / `policy.changed` |

### 4.2 认证中心 → 平台

只通过 webhook 推送上述四类事件；平台收到 `policy.changed` 后必须清空本进程与 Redis 的权限缓存，不做增量猜测。

### 4.3 统一标识

- 用户标识统一用 `sub`（如 `sub_10231`），业务库只存这个字符串；不存用户名、邮箱、手机号。
- 应用标识固定 `app=text2sql`；权限点命名 `应用:资源:动作`，全小写。
- `policy_hash`：对策略快照做规范化 JSON（键排序、去空白）后 `sha256` 取前 8 位十六进制，必须可复现；审计与响应里用同一个值。
- 链路追踪统一 W3C `traceparent`，跨服务透传，日志字段名 `trace_id`。

### 4.4 错误语义

| 场景 | HTTP | 业务码 |
| --- | --- | --- |
| 未登录 / 令牌失效 | 401 | `AUTH_REQUIRED` |
| 无权限点 / 数据范围拒绝 | 403 | `AUTHZ_DENIED`（附 `policy_hash`） |
| 语义模型版本冲突 | 409 | `SEMANTIC_VERSION_CONFLICT` |
| 参数或 SQL 不合规 | 422 | `INVALID_ARGUMENT` / `SQL_REJECTED` |
| 限流 | 429 | `RATE_LIMITED` |
| 模型或数据源不可用 | 503 | `UPSTREAM_UNAVAILABLE`（必须说明降级路径） |

响应体统一：`{ "code", "message", "trace_id", "details" }`；`message` 面向用户，禁止回显堆栈、SQL 全文、内部地址。

### 4.5 时间、编码、金额

- 存储一律 UTC（`timestamptz` / `Instant`），展示按 `Asia/Shanghai`；接口时间用 ISO 8601 带时区。
- 全链路 UTF-8，禁止 GBK 文件；金额用 `DECIMAL` 或最小货币单位整数，禁止 `float`。

---

## 5. 通用工程规范

### 5.1 命名

| 对象 | 规范 | 示例 |
| --- | --- | --- |
| Python 包/模块 | `snake_case` | `schema_linking.py` |
| Java 包/类 | `com.insightql.uniauth.*` / `PascalCase` | `PolicyEvaluator` |
| REST 路径 | 小写复数、连字符 | `/api/v1/eval-runs` |
| 数据库表/列 | `snake_case`，表名单数 | `query_log`、`deny_columns` |
| 审计事件 | 点分层级 | `data.query`、`policy.update` |
| 指标 | `t2sql_` 前缀 + 单位后缀 | `t2sql_sql_exec_seconds` |
| Span | `t2sql.<step>` 固定七个 | `t2sql.guard` |

### 5.2 配置与密钥

- 12-Factor：配置只从环境变量 / 配置中心读，不在代码里写死 host、端口、模型名。
- 每个服务提交 `.env.example`，字段与 `docs/03-系统架构设计.md` §6.6–6.7 保持一致；`.env` 进 `.gitignore`。
- 凭据只存 KMS 引用；日志里 `secret`、`token`、`password`、`authorization` 一律脱敏。

### 5.3 日志与可观测

四类数据四个去向，不准混用：

| 数据 | 去向 | 保留 |
| --- | --- | --- |
| Trace / Span | Langfuse（LLM）+ Tempo（系统） | 30 天 |
| Metrics | Prometheus | 15 天 + 降采样 1 年 |
| 运行日志 | Loki | 14 天 |
| 审计 | PostgreSQL 分区表 | 180 天 + WORM 归档 |

- 日志统一 JSON，固定字段：`ts`、`level`、`service`、`trace_id`、`sub`、`event`、`duration_ms`、`error_code`。
- LLM 调用必须带 `gen_ai.system`、`gen_ai.request.model`、`gen_ai.usage.input_tokens`、`gen_ai.usage.output_tokens`、`user.id`、`session.id`；缺一项就算不出成本、串不起会话。
- 新功能上线必须同时给出：至少一个 span、一个指标、一条告警或看板入口。

### 5.4 审计

- 写入方式是 **transactional outbox**（与业务变更同事务提交），不是 `producer.send()` 直发。
- 平台侧 11 个事件、认证侧 13 个事件，清单见 `docs/02-功能详细设计.md` §10.3；新增事件必须同时定义必填字段与对账口径。
- 每日对账：业务侧应产生条数 vs 审计侧入库条数，差异非 0 即 P1 告警。

### 5.5 代码与提交

- 提交信息用 Conventional Commits：`feat(insightql): ...`、`fix(uniauth): ...`、`docs: ...`。
- 一个 PR 只做一件事；跨服务改动必须拆成两个 PR 并说明上线顺序（认证中心先做向后兼容）。
- 不提交构建产物、`node_modules`、本地日志、导出文件、真实用户数据。
- 生成代码（OpenAPI 类型、SQL 迁移脚本）必须能由命令重新生成，不手改。

### 5.6 测试与门禁

| 层 | 要求 |
| --- | --- |
| 单元测试 | 新增逻辑必须有；策略求值、SQL Guard、Prompt 渲染为重点 |
| 契约测试 | 两服务接口用同一份 OpenAPI / JSON Schema 校验 |
| 权限回归 | 越权用例 100% 拦截，缺一条不许合并 |
| 注入用例 | 提示注入、SQL 注入用例 0 越界 |
| 端到端 | 登录 → 问数 → 结果 → 审计上报，主链路可跑通 |

---

## 6. 本地联调

```bash
# 0. 直播电商数仓（MySQL 8.0，宿主 3307，库 live_dw）：21 张表 + 演示数据
#    只读账号 t2sql_ro 只可见 6 dim + 5 dws + 3 ads 共 14 张；口径与参数见 docs/05-development/dw-dataset.md
docker compose up -d --wait mysql-dw && make dw-data

# 1. 认证中心（8081，JDK 21 + Spring Boot 3.5 + Spring Authorization Server，Maven）
#    种子数据含 1 个超管、2 个角色、1 个应用 insightql_web
#    JAVA_HOME 必须指向 JDK 21（以 JAVA_HOME 为准，不看 PATH 上的 java），否则 mvnw 报「不支持发行版本 21」
cd backend/uniauth && ./mvnw spring-boot:run -Dspring-boot.run.arguments=--server.port=8081

# 2. 问数服务（8080，Python 3.12 + FastAPI）
uvicorn insightql.main:app --port 8080

# 3. 管理台（5174）：Vite 把 /api /login /logout /oauth /css 代理到 8081，浏览器视角同源
cd frontend && pnpm --filter @insightql/admin dev

# 4. 浏览器访问 http://localhost:8080 → 302 到 8081 登录 → 回调换 token → 回业务页
#    管理台访问 http://localhost:5174，同样走 8081 登录
#
# 全容器方式（可选）：`docker compose up -d --wait` 同时构建并起业务镜像与有状态依赖。
# 在线 LLM 的 base_url / 模型名 / Key 引用由 `backend/insightql/.env` 注入，仓库与日志不写明文。
```

验证集成是否真的生效，用最快的办法：在认证中心把某用户的 `region` 策略从「华东」改成「华南」，业务侧 60s 内下一次提问的 `WHERE` 条件必须随之变化。没变就是缓存或订阅没接对。

---

## 7. 改动前必须回答的五个问题

1. 这个改动影响哪个权限点？权限点是否需要新注册（当前 11 个，见 `frontend/AGENTS.md`）？
2. 是否改变数据可见范围？`row_filter` / `deny_columns` / `policy_hash` 的语义有没有变？
3. 是否新增审计事件或字段？outbox 与对账口径是否同步？
4. 是否影响评测口径？需要跑哪套回归集，门禁阈值是多少？
5. 上线顺序是什么？先发认证中心还是先发平台，回滚怎么做？

答不上来就先别写代码，回去补文档。

---

## 8. 完成的定义（DoD）

- 代码 + 单测 + 契约测试通过；权限回归与注入用例全绿。
- 新增能力已接入 OTel（span / 指标），能在观测大盘看到。
- 涉及数据的操作已写审计事件，并有对账口径。
- 接口、DDL、事件、页面四处文档与实际实现一致。
- 仓库与日志中无密钥、无 token、无真实用户数据、无完整结果集。

---

## 9. 明确不做的事

`docs/02-功能详细设计.md` §12.1 与 §12.5 已定，不要在实现阶段「顺手加上」：

- 不做多租户（无 `tenant_id`）；不做 EAV 元模型；不做软删除列（用 `status`）；不做通用审批流；不做 ODS；不为审计建字典表。
- 小程序只做问数、看结果、订阅；建模、数据源、评测、权限管理不上移动端。
- 不在 Grafana 里重建 Prompt 查看器，也不在 Langfuse 里做聚合大盘。
- 不把 Kafka 塞进只有单一消费方的链路；等真需要多消费方再从 relay 下游切换。