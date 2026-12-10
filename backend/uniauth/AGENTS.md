# AGENTS.md · 认证服务（UniAuth / Spring Boot）

> **作用域**：`backend/uniauth/`。本文件补充 `../../AGENTS.md`，红线以根文件为准。
>
> **对齐依据**：`docs/02-功能详细设计.md` §3（认证与权限接入约束）、§10.3（审计事件清单）、§11（认证中心定位、数据模型、RBAC+ABAC、页面）、§12.3（认证库 `uniauth`，13 张表）；`docs/03-系统架构设计.md` §4（接口契约）、§5（技术栈）、§6.1（独立部署）；`docs/01-需求分析说明书.md` §5.2 FR-02；原型 `prototype/text2sql-prototype.html` 中 `auth/*` 8 页。
>
> **服务定位**：统一身份与授权中心。独立数据库、独立域名端口、独立发布节奏。它是**授权决策的唯一来源**：签发令牌、判定权限点、计算数据范围、写审计。它**不存业务数据**，不读业务库，不参与问数链路。

---

## 1. 技术栈（锁定版本，不自行升级大版本）

| 组件 | 版本 | 用途 |
| --- | --- | --- |
| Temurin JDK | 21 LTS | 运行时，可用 record / sealed / pattern matching |
| Spring Boot | 3.5.x | 应用框架 |
| Spring Authorization Server | 1.4.x | OIDC / OAuth 2.1、PKCE、令牌签发与吊销 |
| Spring Security | 6.5.x | 资源服务器、方法级鉴权、密码编码 |
| MyBatis-Plus | 3.5.x | 数据访问（不用 JPA） |
| Flyway | 11.x | 库结构版本化，**唯一** DDL 入口 |
| HikariCP | 6.x | 连接池，读超时 30s |
| springdoc-openapi | 2.8.x | 对外接口文档与 SDK |
| Logback + logstash-encoder | 1.5.x / 8.x | JSON 日志 |
| PostgreSQL | 17.x | 独立实例，不与其他系统共用 |

构建：**Maven**（`pom.xml` + Maven Wrapper `./mvnw`，依赖版本由 Spring Boot BOM 锁定），不引入 Gradle、不混用。常用命令：`./mvnw -q verify`（含单测与静态检查）、`./mvnw spring-boot:run`（本地起服务）、`./mvnw -q flyway:validate`（迁移校验）。静态检查：Checkstyle + SpotBugs；新代码不允许 `@SuppressWarnings` 掩盖真实问题。

**为什么不用 Keycloak**：核心价值是「授权决策 + 数据权限表达式求值 + 策略模拟器 + 冲突检测」，这些在 Keycloak 授权模型之外。标准 OIDC 用 Spring Authorization Server，策略引擎自己写；代价是必须用官方 conformance 用例回归。

---

## 2. 目录与分层

```
backend/uniauth/
├─ src/main/java/com/insightql/uniauth/
│  ├─ UniauthApplication.java
│  ├─ config/          # SecurityFilterChain、SAS、MyBatis、Jackson、OTel
│  ├─ auth/            # authorize / token / jwks / introspect / userinfo / logout / session
│  ├─ identity/        # user / org / group / role / permission / app
│  ├─ policy/          # 表达式 AST、求值器、冲突检测、policy_hash
│  ├─ audit/           # event、outbox、relay、reconcile、partition 维护
│  ├─ api/             # /api/v1：authz、data-scope、audit、apps、webhooks
│  └─ common/          # 错误码、异常、工具、常量
├─ src/main/resources/
│  ├─ db/migration/    # Flyway：V1__init.sql、V2__index.sql ...
│  └─ application.yml
└─ src/test/java/...
```

**依赖方向**：`api → application(service) → domain → infrastructure(mapper)`。`policy` 是纯领域模块，**不得**依赖 Spring Web、MyBatis、Redis；它只接收「主体 + 资源 + 上下文」并返回决策，这样策略求值才能脱离容器做单元测试，也才能被模拟器复用。

**分层纪律**：

- Controller 只做参数绑定、调用 application service、返回 DTO；不写业务分支。
- 事务边界在 application service 的 `@Transactional` 方法上，不在 Controller、不在 Mapper。
- 对外 DTO 与数据库实体分离；不允许把 `UserEntity` 直接序列化成响应。
- 领域异常统一抛 `BusinessException(code, message)`，由 `@RestControllerAdvice` 转成统一响应体。

---

## 3. 数据模型与迁移

认证库 13 张表：`app`、`app_permission`、`org`、`user`、`credential`、`user_org`、`role`、`role_permission`、`user_role`、`policy`、`session`、`audit_event`、`audit_outbox`。字段定义以 `docs/02-功能详细设计.md` §12.3.2–12.3.5 为准，每列都有 COMMENT，改列必须同步 COMMENT。

规则：

- 建表、加列、加索引一律写 Flyway 脚本，命名 `V{n}__{snake_case_desc}.sql`；禁止 `flyway:clean` 上生产。
- 禁止软删除列：用 `status`（1 启用 / 0 停用）表达生命周期，历史靠审计表留痕。
- 组织树用 `org.path` 前缀匹配做子树授权，`path` 变更必须在同一事务内批量重写子树。
- `policy` 的条件存规范化文本，读写时都走同一个解析器；不要在两处各写一套解析。
- `audit_event` 按月分区，只能 `INSERT`；应用账号没有 `UPDATE/DELETE` 权限，这条要在建库脚本里 `REVOKE`。
- 索引：`audit_event(subject, ts DESC)` 与 `audit_event(object, ts DESC)` 两个必须存在，分别支撑「这个人干了什么」和「这份数据被谁看过」（字段名以 `docs/02-功能详细设计.md` §12.3.5 为准，不用 `subject_id` / `resource`）。

---

## 4. 对外接口契约

### 4.1 OIDC / OAuth 2.1

| 端点 | 约束 |
| --- | --- |
| `GET /oauth/authorize` | 必须 PKCE（`S256`）；`redirect_uri` 与注册值**精确匹配**，不做前缀匹配 |
| `POST /oauth/token` | 支持 `authorization_code`、`refresh_token`；refresh 必须轮换，旧的立即失效 |
| `POST /oauth/introspect` | 只对已注册 client 开放；返回 `sub`、`scope`、`exp`、`app` |
| `GET /oauth/userinfo` | 只返回 `openid`、`name`、`org_path`；不返回邮箱以外的敏感字段 |
| `POST /oauth/logout` | 吊销该会话的全部令牌，并写 `session.kick` 或 `token.revoke` 审计 |
| `GET /oauth/end-session` | 浏览器登出：清 HttpSession + 吊销该主体全部授权，写 `session.logout` 审计；`post_logout_redirect_uri` 只认白名单 origin，匿名可达 |
| `GET /.well-known/jwks.json` | 公钥轮换期间同时保留新旧 kid，至少重叠 24h |

### 4.2 鉴权与管理 API

| 用途 | 方法 | 路径 | 说明 |
| --- | --- | --- | --- |
| 权限点批量校验 | POST | `/api/v1/authz/batch-check` | 请求 `{sub, app, checks[]}`，响应 `{results[], ttl, policy_hash}` |
| 数据范围 | GET | `/api/v1/data-scope` | 返回 `tables`、`row_filter`、`deny_columns`、`mask_columns`、`expires_in`、`policy_hash` |
| 审计上报 | POST | `/api/v1/audit/events` | 批量、幂等（按 `event_id`），返回逐条接受结果 |
| 权限点注册 | PUT | `/api/v1/apps/{appId}/permissions` | 应用启动或发布时上报，幂等 upsert |
| 事件订阅 | POST | `/api/v1/webhooks` | 注册回调地址与事件类型，回调必须验签 |

约束：所有 `/api/v1/*` 都要求 client 凭证（`client_credentials` 或 mTLS），**不接受**用户 token 直接调用管理接口；`batch-check` 的 `app` 必须与 client 绑定一致，防止跨应用越权探测。

---

## 5. 授权模型实现（RBAC + ABAC）

- RBAC 管「能不能进这个功能」：菜单、按钮、API 权限点。权限点编码 `应用:资源:动作`，全小写，由应用注册上报，认证中心不硬编码。
- ABAC 管「能看到哪些数据」：表达式形如 `domain.field op value`，支持 `org_path` 前缀、时间窗、`MASK`（脱敏）、`DENY`（显式拒绝）。
- 求值顺序：**DENY 优先于 ALLOW**；多条 ALLOW 取并集；同优先级冲突时在控制台提示，不静默覆盖。
- 求值结果要能解释：返回 `matched_policy_ids` 与 `policy_hash`，让「为什么看不见」可回答。
- 策略模拟器：输入 `sub` + 资源 + 上下文，输出「命中哪条策略、最终 allow/deny、生成的 row_filter」，与真实求值**共用同一份代码**，禁止另写一套模拟逻辑。

`policy_hash` 计算规则（全系统唯一实现）：

1. 取生效策略集合，按 `policy.id` 升序；
2. 每条策略序列化为 `{id, effect, priority, resource, condition}`，键按字典序排序、去空白；
3. 整体包成数组后 `sha256`，取前 8 位十六进制。

同一个用户在同一时刻、同一 `app` 下必须得到同一个 `policy_hash`；否则平台侧审计无法复盘。

缓存：

- `batch-check` 与 `data-scope` 结果缓存 TTL ≤ 60s；`policy.changed` 事件触发后按 `app` 全量失效。
- 缓存键 `uniauth:authz:{app}:{sub}:{policyHash}`，禁止只按 `sub` 缓存而忽略策略版本。
- 敏感资源（`deny_columns` 非空的场景）不缓存，或 TTL 降到 10s。

---

## 6. 安全红线（认证服务是最后一道闸）

1. `client_secret` 只存 BCrypt 哈希；日志、响应、错误信息中不得回显。
2. 令牌、授权码、refresh_token 一律不落日志；异常堆栈里出现也要在 handler 层脱敏。
3. 签名私钥放 KMS，内存中只保留句柄；轮换不重启、JWKS 平滑过渡。
4. 登录失败计数与锁定：同一账号 5 次失败锁 15 分钟，按 IP 与账号双维度限流；锁定事件写审计。
5. 管理接口必须校验操作者权限点（如 `uniauth:policy:update`），并记录 `operator`。
6. 所有写操作（授权、策略、应用、停用用户）必须留审计，含 `before` / `after`；审计失败时业务事务回滚（同事务 outbox）。
7. CORS 白名单按 `app.redirect_uris` 派生，禁止 `*`；管理台单独域名。
8. 响应头固定：`Strict-Transport-Security`、`X-Content-Type-Options: nosniff`、`Content-Security-Policy`（登录页）。
9. 密码策略：长度 ≥ 12，禁用常见弱口令表；MFA 对管理员强制。
10. 禁止在认证库中存任何业务数据（订单、指标、查询记录）；平台只通过 API 取授权结果。

---

## 7. 审计：outbox + 哈希链 + 对账

写入链路固定：

```
业务事务 ──► audit_outbox（同库同事务）──► relay worker ──► 批量 INSERT audit_event
                    │                          │
                    └ 失败指数退避 ≤ 24h        └ 每 5 分钟对账条数
```

- relay 取任务用 `SELECT ... WHERE sent_at IS NULL AND retry < 20 ORDER BY id LIMIT 500 FOR UPDATE SKIP LOCKED`，多实例安全。
- 哈希链：`hash = sha256(prev_hash || canonical_json(payload))`，`prev_hash` 取上一条（按 `id` 升序）；链的起点用全零字节。任何补写、改时间戳都会断链。
- 分区：按月 `CREATE TABLE ... PARTITION OF`；满 180 天 `DETACH PARTITION` → 校验和 → 写 MinIO WORM → 删除分区本体。**禁止 `DELETE` 历史**（锁表且破坏链）。
- 对账：每日按 `app + event` 比对「业务侧应产生」与「审计侧入库」，差异非 0 即 P1；对账 SQL 与阈值见 `docs/02-功能详细设计.md` §10.4。
- 审计事件 13 个：`login.success` / `login.failed`、`mfa.verify`、`token.issue` / `token.revoke`、`session.kick` / `session.logout`、`role.grant` / `role.revoke`、`policy.create` / `policy.update`、`app.scope.change`、`user.disable`。新增事件必须同步文档与对账口径。

---

## 8. 编码规范

- 构造器注入，禁止字段注入（`@Autowired` 打在字段上）；禁止 `new` 出依赖。
- DTO 用 `record`；可变实体用普通类 + 显式 getter/setter，不滥用 Lombok（允许 `@Getter`，禁止 `@Data` 打在实体上）。
- 可空性用 `Optional` 表达返回值，禁止返回 `null` 集合（返回空集合）。
- 时间统一 `Instant` + UTC 存储；展示层再转 `Asia/Shanghai`。禁止 `Date`、禁止 `LocalDateTime` 落库。
- 金额、计数用 `BigDecimal` / `long`，禁止 `double`。
- 异常分层：`BusinessException`（可预期，带错误码）与 `SystemException`（不可预期）；禁止吞异常后返回 `null`。
- 事务里禁止远程调用（webhook、邮件）；先落库，再异步发。
- SQL 写在 Mapper XML 或注解里，禁止在 Service 拼字符串；动态条件用 `#{}`，禁止 `${}`。
- 日志用占位符（`log.info("...{}", x)`），禁止字符串拼接；敏感字段在 encoder 层统一脱敏。
- 命名：包全小写；类 `PascalCase`；常量 `UPPER_SNAKE`；数据库 `snake_case`。

---

## 9. 可观测

- Java Agent 自动埋点 + 手工 span：`uniauth.oauth.token`、`uniauth.oauth.authorize`、`uniauth.authz.check`、`uniauth.policy.eval`、`uniauth.audit.write`。属性带 `app`、`sub`（哈希后）、`policy_hash`、`result`。
- 指标（约定命名，新增需登记）：`uniauth_authz_requests_total{result,app}`、`uniauth_policy_eval_seconds`、`uniauth_token_issued_total{grant}`、`uniauth_login_failed_total{reason}`、`uniauth_audit_outbox_pending`、`uniauth_audit_relay_lag_seconds`、`uniauth_audit_reconcile_diff`。
- 指标标签禁止 `sub`、`session_id`、`trace_id`；需要下钻走 exemplar。
- 审计日志**不进 Loki**：它走独立 PG 分区表。Loki 只留运行日志（14 天）。
- 认证中心挂掉不能拖垮业务：平台侧本地验签 JWKS 缓存，已签发令牌继续可用；这条要在压测里验证。

---

## 10. 性能与容量

- 峰值业务 3 QPS，但鉴权调用是每次请求 1~2 次，按 20 QPS 设计余量。
- `batch-check` 目标：缓存命中 p95 ≤ 30ms，冷路径 p95 ≤ 120ms；单次最多 50 个权限点。
- 策略求值禁止 N+1：一次查询取齐「用户 → 角色 → 权限点 → 策略」，在内存里做集合运算。
- 连接池按 2 副本 × 20 连接规划，`maxLifetime` 小于 PG 侧超时，避免僵死连接。
- 令牌签发不依赖本地会话粘性，双活任意节点可服务。

---

## 11. 测试与门禁

| 类型 | 要求 |
| --- | --- |
| 单元 | 策略求值矩阵：ALLOW/DENY 冲突、优先级、`org_path` 前缀、时间窗、MASK、空策略 |
| 哈希链 | 插入 N 条后校验全链；篡改中间一条必须能被检测 |
| outbox | 并发 relay 不重复投递；失败重试到上限后进死信并告警 |
| OIDC | 用官方 conformance 用例回归；PKCE 错误、`redirect_uri` 不匹配必须拒绝 |
| 集成 | Testcontainers PG 17；Flyway 从空库迁移到最新版本 |
| 权限回归 | 平台提供的越权用例集，100% 返回 deny |

CI 门禁：单测 + 集成测试 + `flyway validate` + 依赖漏洞扫描（CVSS ≥ 7 阻断）+ OpenAPI diff（破坏性变更需人工确认）。

---

## 12. 禁止清单（本服务）

1. 不存业务数据、不读业务库、不做业务逻辑判断。
2. 不把角色/权限硬编码在代码里；权限点由应用注册。
3. 不允许 `redirect_uri` 通配、不允许隐式流、不允许无 PKCE 的授权码流。
4. 不允许明文存 `client_secret`、不允许把 token 写进日志或数据库明文字段。
5. 不允许改审计历史、不允许 `DELETE` 分区数据、不允许把审计写进 Loki 或 Kafka 直发。
6. 不允许绕过 `policy_hash` 计算（例如直接返回缓存里的旧 hash 而不校验策略版本）。
7. 不允许在事务中做远程调用。
8. 不允许用 `${}` 拼 SQL。
9. 不允许把管理接口暴露给普通用户 token。
10. 不允许「为了兼容」保留旧的隐式流或密码模式（password grant）。

---

## 13. 交付前自检

- [ ] 新端点有权限点校验与审计事件，且事件在文档 10.6 中已登记。
- [ ] 新策略字段能被求值器解析、能被模拟器解释、能参与 `policy_hash`。
- [ ] Flyway 脚本可从空库顺序执行成功，含 COMMENT 与索引。
- [ ] 令牌、密钥、密码相关路径无日志泄露。
- [ ] `batch-check` / `data-scope` 响应字段与平台侧契约测试通过。
- [ ] 审计 outbox 与 relay 指标已接入，积压与对账差异有告警。
- [ ] 并发与故障场景验证过：relay 重启、PG 主备切换、JWKS 轮换。