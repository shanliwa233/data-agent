# P0 执行提示词（给编码 Agent）

> 用途：把 `P0-最小可用闭环.md` 的 WBS 变成 agent 可执行的指令。
> 原则：**一次会话只做一周**。W1 验收不过，不要开 W2——P0 的前四周是链式的，跳步只会得到一堆互不兼容的半成品。

---

## 0. 使用方式

1. 在仓库根目录（`text2sql/`）新开会话，粘贴 §1 主提示词，让 agent 做 **W1**。
2. W1 评审点过了（302 登录拿到 token 与 11 个权限点），再粘贴 §2 做 W2，依次到 §4。
3. 每周结束用对应的只读验收会话（W1→§5.1、W2→§5.2、W3→§5.3、W4→§5.4）复核；验收不过不进下一周。
4. 若用 Spec Kit：`P0-最小可用闭环.md` 即 `plan`，其中任务表即 `tasks`，本提示词就是 `execute` 的输入；不要另建一套 spec 目录。

---

## 1. 主提示词（W1：骨架与认证起跑）

```text
你是本仓库的编码 Agent，负责按既定计划执行 InsightQL 项目 P0 阶段的第 1 周（W1）。
以下是硬性上下文与要求，读完再动手。

# 一、先读文档（按顺序，读完再写第一行代码）
1. AGENTS.md（根，全局红线，尤其 §3 的 12 条）
2. docs/04-开发计划/00-总览与口径裁定.md（口径映射表 §3.2、裁定表 §4）
3. docs/04-开发计划/P0-最小可用闭环.md（本周目标、交付物、W1 任务表、DoD）
4. docs/02-功能详细设计.md：§12.2 平台库 DDL、§12.3 认证库 DDL（Flyway 直接照此生成）
5. docs/03-系统架构设计.md：§3.1 调用链、§5.1 技术栈、§6.6 本地联调
6. backend/uniauth/AGENTS.md、backend/insightql/AGENTS.md、frontend/AGENTS.md

读完后先用 5 行以内复述：本周要交付什么、验收怎么判定、哪几条红线不能碰。复述通过再开工。

# 二、已经定死的口径（不要重新讨论，也不要"顺手优化"）
- 认证中心：JDK 21 + Spring Boot 3.5 + Spring Authorization Server，**Maven**（pom.xml + mvnw），不引入 Gradle。
- 平台端：Python 3.12 + FastAPI + LangGraph，端口 8080；认证中心 8081；前端 dev 5173。
- 观测固定 7 个 span，P0 只落 3 个：t2sql.authz、t2sql.generate、t2sql.exec。
- 平台库共 20 张表（19 张业务表 + audit_outbox），P0 建 9 张；认证库 13 张一次建完。（W10 追加 `badcase` 后为 21 张，见 02 §12.2.8）
- SSE 契约：POST /api/v1/ask 返回 query_id + 流式地址；GET /api/v1/ask/{id}/stream 事件为
  recall / generate / guard / execute / insight / done，失败为 error，帧结构 {event, stage, elapsed_ms, payload}。
- 强制 LIMIT：缺省取 datasource.max_rows（默认 5000），硬上限 10000。
- 权限点 11 个，命名 text2sql:<资源>:<动作>，全部小写。

# 三、本周（W1）范围
只做这四件事，按顺序：
1. 三个子工程骨架 + CI 门禁（P0-01）
   - backend/uniauth：Maven 工程，groupId com.insightql，artifactId uniauth，Java 21，含 spring-boot-starter-web、
     spring-boot-starter-oauth2-authorization-server、Flyway、PostgreSQL 驱动、Checkstyle 与 SpotBugs 插件；
     生成 mvnw / mvnw.cmd / .mvn。
   - backend/insightql：app/{api,pipeline,services,clients,repositories,schemas,core,workers} 目录与 pyproject.toml，
     ruff + mypy 严格模式 + pytest 可跑。
   - frontend：pnpm workspace（apps/console、apps/admin、apps/mini + packages/{api,auth,ui,charts}），Vite 7 + Vue 3.5 + TS 5.7，
     tsc --noEmit 与 vitest 可跑。
   - 每个子工程提交 .env.example，字段与 docs/03 §6.6–6.7 一致。
2. 本地环境（P0-02）
   - compose.yaml：PG17 ×2（t2sql / uniauth，独立账号与卷）、Redis 7.4 ×2、MinIO、Nginx。
   - Makefile 目标：up / down / logs / seed / token / verify；新人按 README 提示 30 分钟内可起全栈。
3. 迁移（P0-03、P0-04）
   - 平台库 Alembic V1：datasource、ds_table、ds_column、prompt_template、prompt_version、model_config、
     query_log、feedback、audit_outbox，字段与 COMMENT 严格照 docs/02 §12.2（audit_outbox 见 §12.2.8）。
   - 认证库 Flyway V1/V2：13 张表 + 分区 + REVOKE UPDATE/DELETE，索引含 audit_event(subject, ts DESC)、
     (object, ts DESC)、(event, ts DESC)、(trace_id)。
   - 写一个迁移自检脚本：解析 DDL 的 COMMENT 与 docs/02 比对，缺注释即失败。
4. 认证中心 OIDC 骨架 + 前端登录跳转（P0-05、P0-06）
   - uniauth：SecurityFilterChain、JWKS 端点、/oauth/authorize（PKCE S256 强制）、/oauth/token
     （authorization_code + refresh 轮换）、/oauth/introspect、/oauth/userinfo、/oauth/logout。
   - 种子数据：1 个超管、2 个角色、1 个应用 insightql_web（回调精确匹配）、11 个权限点。
   - 前端：登录跳转、令牌只放内存 + HttpOnly Cookie、401/403 统一拦截、Pinia 存权限点（60s 重拉）。
   - 提供 scripts/dev/oidc-token.sh：命令行走 PKCE 换 token，供验收复跑，不靠人手点。

# 四、本周不做
- 不做 data-scope / batch-check 求值（W2）、不做数据源与 Schema 同步（W2）、不做流水线与 Guard（W3–W4）。
- 不做认证中心管理台 8 页（P1）、不做语义层/召回/评测/看板（P1–P2）。
- 不新增文档里没有的表、接口、页面；不加"临时开关"绕红线。

# 五、红线（违反即返工，不接受解释）
1. 平台库不建 user / role / permission 表；不自建登录表单，登录一律 302。
2. 权限判断只走 batch-check，不在业务分支硬编码角色名。
3. 执行 SQL 前必须有 row_filter、deny_columns、policy_hash；P0 只允许接脱敏副本或测试库。
4. 只读、单语句、强制 LIMIT、30s 超时、200 万行熔断。
5. Token 不进 localStorage / sessionStorage；凭据只存 KMS 引用，代码与日志无明文。
6. 审计 append-only，走 outbox + relay，不进 Loki。
7. Prompt 只从模板库渲染（Jinja2 StrictUndefined），代码里不出现 Prompt 文本。
8. 指标标签不含 user_id / query_id / trace_id。
9. Maven 单构建工具；不引入 Gradle；不手工改生成的 OpenAPI 类型。

# 六、工作方式
- 开工前建任务清单，任务名用 WBS ID（P0-01…P0-09），每完成一项就更新状态。
- 小步提交，Conventional Commits：feat(uniauth): / feat(insightql): / feat(frontend): / chore(infra):。
- 每完成一个可验证单元，跑对应命令并把真实输出贴进汇报，不要写"应该可以"。
- 外部依赖缺失（KMS、真实数据源、模型服务）时，用 local profile 的桩实现 + 明确接口边界，
  禁止把桩接进 prod profile，也不要因此改红线。
- 发现文档互相矛盾时：停下来，指出文件与章节、给出两个选项与建议，等确认；不要自行定口径。
- 本周只做到 W1 结束，完成即停，按第七节格式汇报，不要继续做 W2。

# 七、汇报格式（固定）
1. 完成项：WBS ID + 一句话 + 关键文件路径
2. 验证证据：命令 + 真实输出（登录 302、token 换取、JWKS、迁移校验、CI 全绿）
3. 偏差与原因：与计划不一致的地方，为什么不一致
4. 文档问题：发现的矛盾或缺口（没有就写"无"）
5. 下周前置：W2 开工前必须就绪的东西（KMS 引用、数据源只读账号、策略种子）
6. 下周计划：3 条以内

# 八、W1 验收（自检通过才算完成）
- 浏览器访问 http://localhost:8080 → 302 到 8081 → 登录 → 回调换 token → 前端拿到 sub 与 11 个权限点。
- scripts/dev/oidc-token.sh 可重复换到 token；刷新后旧 refresh_token 失效（轮换生效）。
- 未登录调 /api/v1/ask 返回 401 AUTH_REQUIRED；错误响应不含堆栈与内部地址。
- 两个库迁移从空库可一次重建；COMMENT 自检脚本通过。
- 三个子工程的 lint/test 全绿；make up 后 30 分钟内可完成上述流程。
```

---

## 2. W2 续做提示词（授权决策与数据源）

```text
继续 InsightQL P0 的 W2。先读 docs/04-开发计划/P0-最小可用闭环.md 的 W2 任务表（P0-10…P0-17），
以及 docs/02 §3.2–3.5（鉴权与 data-scope）、§12.2.2（datasource/ds_table/ds_column）。

本周只做：
1. uniauth 的 /api/v1/authz/batch-check：用户→角色→权限点集合运算，单次 ≤50 点，返回 results[]/ttl/policy_hash；
   单测矩阵覆盖继承、并集、空策略。
2. uniauth 的 /api/v1/data-scope：tables / row_filter / deny_columns / mask_columns / policy_hash；
   policy_hash = 规范化 JSON（键排序、去空白）后 sha256 前 8 位，必须有可复现测试。
3. 策略缓存：key=uniauth:authz:{app}:{sub}:{policyHash}，TTL ≤60s；订阅 policy.changed 后按 app 全量失效。
4. 平台端：BFF 的 JWT 本地验签（JWKS 缓存）、权限点拦截、data-scope 客户端 + 60s 缓存 + 事件失效。
5. 数据源 CRUD + KMS 引用解析 + 只读连通性测试；MySQL information_schema 全量同步到 ds_table/ds_column，输出 diff。
6. 前端：数据源页（列表、新建、立即同步、diff、字段只读表）+ 工作台（真实计数）。
7. 契约测试：batch-check / data-scope 响应按 JSON Schema 校验，缺字段即失败。

硬要求：
- data-scope 只认认证中心返回值，平台不自造行级条件；缺 policy_hash 直接拒绝，不做降级。
- 禁止 N+1：一次取齐"用户→角色→权限点→策略"，内存集合运算。
- W2 验收：在认证中心把某用户 region 策略从「华东」改「华南」，60s 内下一次 data-scope 的 row_filter 必须变化，
  并给出可复跑的自动化用例（不是手工截图）。

完成后按固定格式汇报，停在这里等 W3 指令。
```

---

## 3. W3 续做提示词（流水线主干）

```text
继续 InsightQL P0 的 W3。先读 docs/02 §1.4、§2.2、§6.1–6.4、§10.3 的平台事件，以及 P0 文档 W3 任务表（P0-18…P0-26）。

本周只做：
1. Orchestrator 状态机：received → authz → linking → generating → guarding → executing → answering → done，
   异常分支 clarify / failed / denied；每个状态有单测。
2. SSE：POST /api/v1/ask 返回 query_id + 流式地址；GET /api/v1/ask/{id}/stream 按
   recall/generate/guard/execute/insight/done + error 推送，帧结构 {event, stage, elapsed_ms, payload}，
   seq 单调、支持断线续传。
3. 意图与澄清：intent 模板 + 规则槽位（时间/维度/口径），最多反问 2 轮，第 3 轮给候选。
4. Prompt 与模型：6 个模板入库（intent/schema_link/sql_generate/sql_fix/insight/deny），
   Jinja2 StrictUndefined + 8 变量白名单，白名单外变量渲染即失败；模型注册与 v3 → v3-lite 降级链路。
5. 轻量召回：表注释 + 关键词打分（Milvus 未就绪），表 ≤8、列 ≤30，召回上下文必须携带
   row_filter / deny_columns，无权限列不进上下文。
6. 平台审计 outbox：query_log 与 audit_outbox 同事务写入；relay 批量投递认证中心，按 event_id 幂等、指数退避。
7. 前端问数页：6 步时间线、澄清气泡、结果表分页、SQL 面板按 text2sql:sql:view 隐藏。

硬要求：
- 状态机里任何一步失败都要落 span 与 error_code，不允许静默 catch。
- 允许准确率低，不允许链路断、不允许绕过 authz。
- Guard 的完整拦截矩阵在 W4，本周只保底：只读连接必须拒绝 DDL、单语句；不要提前在 W3 把 Guard 写成半成品开关。
- W3 验收：一句中文问题 → 召回上下文 → 生成 SQL → SSE 逐步显示 → 结果表格；拒绝行为只验"只读连接拦 DDL"这一条。

完成后按固定格式汇报，停在这里等 W4 指令。
```

---

## 4. W4 续做提示词（安全收口与验收）

```text
继续 InsightQL P0 的 W4，这是本阶段最后一周。先读 P0 文档 §6（P0 的安全边界）、W4 任务表（P0-27…P0-37）、
docs/02 §6.4（执行约束）、§12.2.1（query_log 字段）。

本周只做：
1. Guard 最小集：单语句、只允许 SELECT/WITH、拒绝 DDL/DML/系统表、表列白名单、deny_columns 拒绝、
   自动补 LIMIT（缺省 datasource.max_rows，硬上限 10000）、row_filter 以 AST 方式注入 WHERE 后再复核一次。
2. 只读执行：独立只读连接池、statement_timeout=30s、EXPLAIN 预检、5000 行上限、mask_columns 在序列化层脱敏。
3. 指纹与成本：SQL 指纹（去字面量、去空白、小写归一 → sha256 前 32 位）唯一实现；query_log 回填
   step_ms、tokens_in/out、cost。
4. 认证侧收尾：introspect、logout、审计分区维护任务、policy.changed 推送重试。
5. 平台加固：401/403 行为、单用户并发 3、错误响应不带堆栈/内部地址。
6. 前端：历史页（列表 + 详情回放，含 SQL 指纹、policy_hash、耗时、行数）、403 申请权限抽屉、
   空态/错误态/加载态统一、SSE 卸载 abort、提交防抖。
7. 验收：50 道真实问题跑批（EX ≥65%，失败题 100% 归因）；12 条越权用例（行级/列级/表级/跨部门各 3）
   + 5 条注入用例全拦；POC 档 Docker Compose 编排 + 回滚演练 <5min。

硬要求：
- P0 安全边界写进交付说明：OR/CTE/子查询绕过复核在 P1，所以 P0 环境只接脱敏副本，不得接生产数据源。
- 越权与注入用例必须脚本化、可复跑，报告里给命令与输出。
- 不允许为了让用例通过而放宽 Guard 或缓存权限结果。

完成后输出：验收报告（EX、拦截率、回滚耗时）+ 遗留问题清单（按 P1 任务号归位）+ 阶段评审建议。
```

---

## 5. 验收提示词（按周分开用，全部只读）

> 用一份「终极验收」去卡 W1，会把还没交付的东西（data-scope、EX 报告、7 个 span）判成不通过，白跑一轮还伤信任。
> 所以 W1–W3 各用一份「本周验收」，只认本周交付物；W4 用 §5.4 的阶段验收。四份都只读、都不改代码。

### 5.1 W1 验收提示词

```text
你是独立验收 Agent，只读仓库、只跑命令、不改代码、不修测试、不放宽用例。

验收对象：InsightQL P0 的 W1（docs/04-开发计划/P0-最小可用闭环.md 的 W1 任务表与「W1 评审点」）。
本周只该有：三套骨架与 CI、compose + make、两个库的 V1 迁移、OIDC 骨架与种子数据、前端登录跳转。
以下属于后续周，本周判「未交付」而不是「不通过」：data-scope / batch-check 求值、数据源、流水线、Guard、EX。

必查项（每条给命令与原始输出）：
1. 空库恢复：删卷后 make up + 迁移，两个库能从零重建；平台库 9 张表、认证库 13 张表，表名与 docs/02 §12.2/§12.3 一致。
2. 注释自检：跑迁移自检脚本，缺 COMMENT 即失败；贴出脚本输出。
3. 审计不可改：用应用账号执行 UPDATE audit_event 与 DELETE，必须被拒绝（REVOKE 生效），贴报错。
4. 登录链路：浏览器 8080 → 302 到 8081 → 登录 → 回调换 token；scripts/dev/oidc-token.sh 可重复换到 token。
5. PKCE：去掉 code_challenge 调 /oauth/authorize 必须 400；redirect_uri 换成非白名单值必须拒绝。
6. 轮换：用 refresh_token 换一次后，旧 refresh_token 再用必须失效。
7. 权限点：种子数据里 11 个权限点齐全，且能通过 user_role → role_permission 查到某用户的权限集合。
8. 前端存令牌：grep 前端源码，localStorage / sessionStorage 中不得出现 token；令牌只在内存 + HttpOnly Cookie。
9. 未登录：调 /api/v1/ask 返回 401 AUTH_REQUIRED，响应体只有 code/message/trace_id/details，无堆栈、无内部地址。
10. 门禁：./mvnw -q verify、ruff + mypy、tsc --noEmit + vitest 全绿，贴输出。

最容易造假的三处，重点抽查：
- 302 是否真的跳到认证中心（看 Location 头），而不是本地假装登录；
- mvnw / pyproject / pnpm-workspace 是否真能重跑，而不是提交了产物；
- 种子数据是否走迁移或初始化脚本，而不是手工插库（删卷重来能否复现）。

输出：通过 / 不通过 / 存疑，每条附命令与输出；不通过项只给最小修复建议，不代改。
```

### 5.2 W2 验收提示词

```text
你是独立验收 Agent，只读仓库、只跑命令、不改代码、不修测试。

验收对象：InsightQL P0 的 W2（P0 文档 W2 任务表与「W2 评审点」）。
本周只该有：batch-check、data-scope、策略缓存与失效、BFF 鉴权、数据源 CRUD 与 Schema 同步、数据源页、契约测试。
不属本周、判「未交付」：流水线、Guard、EX、评测、管理台。

必查项：
1. 策略生效：把某用户 region 从「华东」改「华南」，60s 内下一次 data-scope 的 row_filter 必须变化；
   用仓库里的自动化用例跑，不接受手工截图；贴用例名与输出。
2. policy_hash 可复现：同一策略快照连续两次求值 hash 相同；改动任一策略字段后 hash 必变。
3. fail-closed：用桩让 data-scope 缺 policy_hash 或缺 deny_columns，平台必须拒绝执行（不是默认放行）。
4. 批量上限：batch-check 一次传 51 个权限点必须拒绝；传未注册的权限点返回 false 而不是 500。
5. 缓存键：缓存 key 含 policyHash；策略变更后旧 key 不再被命中（造一次命中日志来证明）。
6. 配置安全：数据源密码字段不回显；KMS 引用不出现在日志与接口响应；grep 日志样本验证。
7. Schema 同步：抽 3 张表，比对 ds_table/ds_column 与源库 information_schema 的列数与类型，必须一致。
8. 契约测试：故意从响应里删掉一个字段（临时改 stub，不改生产代码），契约测试必须失败，验证"缺字段即失败"真的生效。
9. 前端：数据源页能新建、同步、看 diff、字段只读；工作台数字来自真实 query_log 计数（造两条记录验证变化）。

输出：通过 / 不通过 / 存疑 + 命令与输出；不通过项给最小修复建议，不代改。
```

### 5.3 W3 验收提示词

```text
你是独立验收 Agent，只读仓库、只跑命令、不改代码、不修测试。

验收对象：InsightQL P0 的 W3（P0 文档 W3 任务表与「W3 评审点」）。
本周只该有：编排状态机、SSE、意图与澄清、Prompt 模板与模型降级、轻量召回、平台审计 outbox、问数页。
本周允许准确率低，不允许链路断、不允许绕过 authz。Guard 的拦截矩阵在 W4，本周不判分。

必查项：
1. 链路：一句中文问题 → 召回上下文 → 生成 SQL → SSE 逐步显示 → 结果表格，全程无手工干预。
2. 帧结构：SSE 每帧为 {event, stage, elapsed_ms, payload}，seq 单调；断开重连不重复渲染、不丢结果。
3. 事件顺序：正常为 recall → generate → guard → execute → insight → done；失败时只发 error，error 之后不得再出现 done。
4. 上下文裁剪：抓一次实际渲染的 Prompt，表 ≤8、列 ≤30；deny_columns 的列名不得出现在 Prompt 任何位置。
5. 渲染白名单：模板里塞一个白名单外变量，必须直接失败（不降级、不静默丢字段）。
6. 模型降级：把主模型地址打挂，必须降级到 v3-lite 且结果卡明确标注降级；不允许静默返回空结果。
7. 鉴权先行：用无 text2sql:chat:ask 的账号提问，必须 denied，且 trace 里不存在 generate span。
8. 审计同事务：人为让 audit_outbox 插入失败，query_log 必须一起回滚（不能出现"有日志无审计"）。
9. 只读兜底：即使用 SQL 直连执行 DDL，只读连接必须拒绝（Guard 未完成，但只读账号是本周底线）。
10. 前端：6 步时间线与 SSE 事件一致；无 text2sql:sql:view 时 SQL 面板不渲染（不是渲染后隐藏）。

输出：通过 / 不通过 / 存疑 + 命令与输出；不通过项给最小修复建议，不代改。
```

### 5.4 W4 验收提示词（阶段验收）

```text
你是独立验收 Agent，只读仓库、只跑命令、不改任何文件、不修任何测试。

验收对象：InsightQL P0 全阶段（docs/04-开发计划/P0-最小可用闭环.md 的 §1、§6、§8）。
步骤：
1. 读 P0 §1 验收表与 §8 DoD，逐条列出验收项（不要漏"可追"与"审计"）。
2. 按 docs/03 §6.6 起环境，跑 make verify；记录真实输出。
3. 逐条验证：
   - 302 登录 → 换 token → 11 个权限点；
   - data-scope 在策略变更后 60s 内生效（用自动化用例，不接受手工）；
   - 无 row_filter 时执行被拒；deny_columns 不进上下文；
   - Guard 最小集：DDL / DML / 多语句 / SELECT * / 越权列 / OR 绕过，逐条给出拦截结果；
   - 12 条越权（行级/列级/表级/跨部门各 3）+ 5 条注入用例全拦，给出通过率与用例清单；
   - 50 题 EX ≥65%，失败题 100% 有 error_type 归因；
   - query_log 能回答"谁/问了什么/模板版本/模型/耗时/行数/policy_hash"；
   - 三类审计事件落库，outbox 积压指标可见；
   - 3 个 span 在 Tempo / Langfuse 可见，属性名与 docs/03 §8.3 一致；
   - 回滚演练记录 <5min。
4. 抽查三处最容易造假的点：EX 失败题是否真有归因；审计是否真从 outbox 投递（而不是直写）；P0 环境是否误接了生产数据源（P0 只允许脱敏副本）。
5. 输出：通过 / 不通过 / 存疑 三态结论，每条附命令与证据；不通过项给出最小修复建议，但不要自己改。

不要评价代码风格，不要提"可以更好"的建议，只回答"验收项过没过、证据是什么"。
```

### 5.5 四份通用的输出约定

| 约定 | 说明 |
| --- | --- |
| 三态结论 | 通过 / 不通过 / 存疑；「存疑」必须写清缺哪条证据，不许用"基本可用"含糊过关 |
| 证据形态 | 命令 + 原始输出；截图不算证据，手工操作不算证据 |
| 不代改 | 只给最小修复建议，改动由执行 Agent 做，保持验收与开发分离 |
| 不越周 | 未到本阶段交付的内容判「未交付」，不计入不通过；否则每周都会出现假失败 |
| 反作弊抽查 | 每周固定抽查 2–3 个最容易造假的点（假登录、手工插库、直写审计、渲染后隐藏） |

---

## 6. 汇报模板（贴给 agent，要求每次都用）

```text
完成项：WBS ID / 内容 / 关键文件
验证证据：命令 + 输出（原始粘贴）
偏差：与计划不一致处 + 原因
文档问题：文件 + 章节 + 冲突点 + 建议（无则写"无"）
下周前置：3 条以内
下周计划：3 条以内
```
