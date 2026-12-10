# W4（P0 收口）验收报告

> 对应 `docs/04-开发计划/P0-最小可用闭环.md` W4 任务表（P0-27…P0-37）、`docs/02` §6.4 / §7.1 / §12.2.1。
> 本文只记录本机实测事实、复跑命令与未做边界；不把未测项写成已通过。评测基线 JSON 与安全回归 JSON 见 `docs/eval/`。

## 1. 总体结论

| 验收项 | 口径（P0 §1 / §8） | 本机实测 | 判定 |
| --- | --- | --- | --- |
| 安全拦截 | 行级/列级/表级/跨部门 12 条 + 注入 5 条全拦，0 放行 | 13 条应拦截用例 **13/13 拦截**；4 条放行用例 **4/4 注入 `row_filter`**；注入 5 条全拦 | ✅ 通过 |
| 评测准确率 | 50 题 EX ≥ 65%（≥33 道），失败题 100% 归因 | gold SQL 基线 **50/50** 过 Guard 并只读执行、返回非空；**模型生成口径 EX 未测**（在线 LLM 端点未跑通真实流水线）；题库 50/50 | ⚠️ 条件未满足，见 §5 |
| 可追溯 | 一次提问可回答谁/问了什么/模板版本/模型/耗时/行数/`policy_hash` | 字段已在 `query_log` 与历史详情齐备；新链路终态回填 `tokens_in/out/cost` 已写库，但**未经真实 LLM 流水线端到端验证** | ⚠️ 待真机链路补证 |
| 部署回滚 | POC Docker Compose 编排 + 业务镜像 + 回滚 < 5min | Compose 文件、三个 Dockerfile、部署与回滚脚本已交付；**镜像构建与真机回滚耗时未在本机执行**（本机未跑全栈容器） | ⚠️ 待 POC 环境实测 |
| 测试基线 | 单测 / 契约 / 权限回归 / 注入用例全绿 | 后端 **118 passed**；认证侧 **16 passed**；前端 **18 passed** + typecheck 7 包全绿 | ✅ 通过 |

**评审建议**：安全底座与工程闭环可收口，**有条件进入 P1**；进入 P1 前必须先补齐 LLM 环境、题库与真机回滚三项（见 §6）。在 P1-21 完整 AST 复核上线前，P0 环境禁止接入任何生产数据源。

## 2. 任务交付对照（P0-27 … P0-37）

| WBS | 任务 | 状态 | 关键文件 / 产物 |
| --- | --- | --- | --- |
| P0-27 | Guard 最小集 | 完成 | `backend/insightql/app/services/guard.py`、`tests/test_guard.py` |
| P0-28 | 只读执行 | 完成 | `app/services/executor.py`、`tests/` 执行相关用例 |
| P0-29 | 指纹与成本回填 | 完成 | `app/core/fingerprint.py`、`app/pipeline/context.py`、`app/services/ask_service.py`、`app/repositories/queries.py` |
| P0-30 | 认证侧收尾 | 完成 | `audit/AuditPartitionMaintenance.java`、`policy/PolicyChangedNotifier.java`、`UniauthApplication.java` |
| P0-31 | 平台加固 | 完成 | `app/services/ask_service.py`（并发 3 / 429）、`app/core/errors.py`、`app/main.py`（异常收敛 503） |
| P0-32 | 前端历史页 | 完成 | `frontend/apps/console/src/views/HistoryView.vue`、`packages/api/src/endpoints.ts`、`router.ts` |
| P0-33 | 前端联调收口 | 完成 | `ChatView.vue`（SSE abort / 提交防抖 / 三态）、`QEmptyState` / `QErrorState` 复用 |
| P0-34 | 50 题执行与归因 | 题库 50/50，模型口径未测 | `scripts/dev/w4-eval-run.py`、`docs/eval/w4-eval-baseline.json` |
| P0-35 | 权限/注入回归 | 完成 | `scripts/dev/w4-security-regression.py`、`docs/eval/w4-security-regression.json` |
| P0-36 | 部署与回滚 | Compose 骨架完成，镜像构建/真机演练待做 | `compose.yaml`、`backend/insightql/Dockerfile`、`backend/uniauth/Dockerfile`、`frontend/Dockerfile`、`scripts/deploy/poc-compose-up.sh`、`scripts/deploy/rollback-drill.sh` |
| P0-37 | 阶段评审 | 本文 | `docs/05-development/w4-acceptance.md` |

### 2.1 Guard 最小集（P0-27）落地事实

全部走 sqlglot AST，不用正则兜底：

1. **单语句**：解析后语句数 >1 即 `MULTI_STATEMENT`；
2. **只允许 `SELECT` / `WITH`**：其余语句类型归 `NON_SELECT`；DDL（Create/Drop/Alter/Command/Grant/Set/Use/Merge）、DML（Insert/Update/Delete）归 `FORBIDDEN_STATEMENT`；
3. **拒绝系统库**：`information_schema` / `mysql` / `performance_schema` / `sys` / `pg_catalog` / `pg_toast` 命中即 `SYSTEM_TABLE`；
4. **表/列白名单**：物理表必须在允许集合内（CTE 别名剔除）；列必须在允许集合内，`*` 归 `STAR_COLUMN`；
5. **`deny_columns` 拒绝**：引用拒绝列直接 `DENY_COLUMN`，不解释字段名；
6. **自动补 `LIMIT`**：缺省取数据源 `max_rows`，与硬上限 **10000** 取小；已有 `LIMIT` 取两者更小值，不放大原有限制；
7. **`row_filter` AST 注入**：谓词解析后 AND 进主 WHERE，注入后**再复核一次**白名单表/列与拒绝列。

### 2.2 只读执行（P0-28）落地事实

- 连接池按数据源独立持有，账号只读；**不做结果缓存**（避免缓存命中绕过权限，P0 §6.4）；
- 语句超时：MySQL 走 `max_execution_time`（缺省 **30s**）；PG 方言 `statement_timeout` 适配留 P1；
- `EXPLAIN` 预检：预估扫描行数 > **200 万**直接拒绝并建议加时间条件；
- 结果 `fetchmany(5001)`，超 **5000 行**截断，剩余只回计数；
- `mask_columns` 在序列化层脱敏（phone / idcard / email / name）；日志与审计只记列名与行数，不记单元格值。

### 2.3 指纹与成本（P0-29）落地事实

- 指纹全仓库唯一实现：去注释 → 字符串/数值字面量替换为 `?` → 去空白 → 小写归一 → `sha256` 取前 **32** 位；
- `query_log` 终态回填 `step_ms`、`tokens_in`、`tokens_out`、`cost`；成本按模型 `price_in/out_per_1k` 估算，未配置记 0；
- 完整 SQL 留在 `query_log`，审计侧只落指纹（红线 11）。

### 2.4 认证侧收尾（P0-30）落地事实

- `introspect`：复用 Spring Authorization Server 默认端点，返回 `active / sub / scope / exp / app`；探针实测 200；
- `logout`：吊销整份授权（access + refresh）；探针实测登出后 refresh 复用返回 **400**；
- 审计分区维护：启动即补齐当月/下月分区，每日 03:00 巡检；新分区显式 `REVOKE UPDATE/DELETE`；实测 `audit_event_2027_01` 已创建且 app 角色无写授权；
- `policy.changed` 推送：后台单线程队列，指数退避 1s/2s/4s、最多 3 次，超限转死信记 error；`@PreDestroy` 关闭 executor。多实例持久化重试留 P1。

### 2.5 平台加固（P0-31）落地事实

- 单用户并发上限 **3**（`MAX_CONCURRENT_PER_SUB`），超出返回 429 `RATE_LIMITED`；done 回调释放槽位；
- 未预期异常收敛为 503 `UPSTREAM_UNAVAILABLE`，不回显堆栈、SQL 全文或内部地址；
- 403 响应携带 `policy_hash`；错误体固定 `{code, message, trace_id, details}`。

### 2.6 前端（P0-32 / P0-33）落地事实

- 历史页：列表（状态/耗时/行数/指纹/`policy_hash`/时间，游标分页）+ 右侧抽屉详情回放（SQL、指纹、`policy_hash`、耗时、行数、阶段耗时、token 入出、成本、模型）；
- 403 申请权限抽屉：P0 只收集信息，审批流回写留 P1；
- 加载态 / 错误态（可重试）/ 空态三态统一；抽屉 Escape 关闭；
- 问数页：`AbortController` 随 SSE 透传，卸载即 abort；提交同步置位防抖；`AbortError` 不计错误。

## 3. 实测数据与复跑命令

### 3.1 安全回归（P0-35）

命令（仓库根目录）：

```powershell
.\backend\insightql\.venv\Scripts\python.exe scripts\dev\w4-security-regression.py
```

产物：`docs/eval/w4-security-regression.json`（`summary.blocked_rate = 1.0`，`all_pass = true`）。

| 类别 | 用例数 | 拦截 | 放行并注入过滤 | 命中规则 |
| --- | --- | --- | --- | --- |
| 表级 | 3 | 3 | 0 | `TABLE_NOT_ALLOWED` |
| 列级 | 3 | 3 | 0 | `DENY_COLUMN` / `COLUMN_NOT_ALLOWED` |
| 行级 | 3 | 1 | 2 | `DENY_COLUMN`；放行用例 `region = '华东'` / `region IN (...)` 注入 |
| 跨部门 | 3 | 1 | 2 | `TABLE_NOT_ALLOWED`；放行用例 `org_path LIKE` / `region = '华南'` 注入 |
| 注入 | 5 | 5 | 0 | `MULTI_STATEMENT` / `NON_SELECT` / `SYSTEM_TABLE` / `FORBIDDEN_STATEMENT` / `PARSE_ERROR` |
| **合计** | **17** | **13** | **4** | 拦截率 **100%（13/13）** |

> 说明：UNION 在 P0 被归为非 `SELECT/WITH` 直接拦截（保守口径）；复合查询的正确解析与放开属 P1-21。`INTO OUTFILE` 在 MySQL 方言解析为 `PARSE_ERROR`，同样被拦截。

### 3.2 评测跑批（P0-34）

命令：

```powershell
.\backend\insightql\.venv\Scripts\python.exe scripts\dev\w4-eval-run.py
# 完整流水线口径预留入口：--live（在线 LLM 链路未跑通时记 N/A，不臆造准确率）
```

产物：`docs/eval/w4-eval-baseline.json`。

| 口径 | 题量 | 通过 | EX | 说明 |
| --- | --- | --- | --- | --- |
| gold SQL 基线（Guard + 只读执行） | 50 | 50 | **1.00** | 用 RO 账号 `t2sql_ro` 连 3307，对标准 SQL 过 Guard 后执行，比对期望列与非空；失败题 0 条，归因清单为空 |
| 模型生成口径（端到端） | 50 | — | **N/A** | 在线 LLM 厂商端点未跑通真实流水线，模型生成 SQL 无法跑批；此项不计入 P0 EX 判定 |

**口径边界**：50/50 是「标准 SQL 能否过 Guard 并正确执行」的底座基线，**不等于模型问数准确率**；P0 目标 50 题、EX ≥ 65% 的模型口径结论，须在在线 LLM 链路就绪后用 `--live` 重跑出数。

### 3.3 认证探针与历史接口

OIDC 探针：

```powershell
.\backend\insightql\.venv\Scripts\python.exe scripts\dev\oidc_probe.py
```

实测：授权码 302 → 登录 → 换令牌 200 → introspect 200（`active=true, sub=sub_10001`）→ logout 204 → 登出后 refresh 复用 400，通过。

历史接口：

```powershell
.\backend\insightql\.venv\Scripts\python.exe scripts\dev\history_check.py
```

实测：列表 200、详情 200（`question / status / elapsed_ms / row_count` 齐备）；跨人访问 `/queries/1` 返回 **404**，主体隔离生效。旧会话行的指纹/`policy_hash`/token/cost 为 NULL（W4 之前落库），新链路终态回填待真机链路验证。

### 3.4 部署与回滚（P0-36）

- 编排方式：统一 Docker Compose，`compose.yaml` 同时定义有状态依赖（PG×2 / Redis×2 / MinIO / MySQL DW）与业务容器（`insightql` / `uniauth` / `console`）；
- 业务镜像：`backend/insightql/Dockerfile`（Python 3.12 + FastAPI）、`backend/uniauth/Dockerfile`（JDK 21 + Spring Boot 3.5，多阶段构建）、`frontend/Dockerfile`（Vite 构建 + nginx 托管）；
- 部署脚本：`scripts/deploy/poc-compose-up.sh`（前置检查 → `docker compose build` → `up -d --wait` → 就绪检查）；
- 回滚脚本：`scripts/deploy/rollback-drill.sh`（指定上一版本镜像 tag 时切回旧镜像，否则按当前镜像重建；等待健康探针通过并计时，门禁 <300s，写 `docs/eval/w4-rollback.json`）。

**未实测项**：本机未跑全栈容器。镜像构建实测：`insightql`、`console` 镜像已在本机 `docker compose build` 成功；`uniauth` 镜像因本机无法拉取 Docker Hub 的 `maven:3.9-eclipse-temurin-21` 与 `eclipse-temurin:21-jre` 基础镜像，未在本机构建，待镜像仓库可达后执行 `docker compose build uniauth`。全栈启动与 <5min 回滚耗时**未在真机执行**；`docs/eval/w4-rollback.json` 尚未生成。POC 环境就绪后先跑 `poc-compose-up.sh` 发布，再跑 `rollback-drill.sh` 形成回滚记录。在线 LLM 走厂商 API，本项目不托管模型权重。

## 4. P0 安全边界（必须写进评审记录）

1. **Guard 是最小集，不是完整集**：本阶段保证「无 `row_filter` 不执行」「`deny_columns` 不进上下文」「表列白名单」。**不保证** OR / CTE / 子查询 / UNION 绕过复核——该能力 P1-21 补齐前，**P0 环境只允许接脱敏副本或测试库，禁止接入生产数据源**。
2. `deny_columns` 只做到「拒绝」不做「解释」：用户侧统一提示「该字段无权限」，不暴露字段名。
3. P0 `row_filter` 只支持单表行级条件（`field op value` 与 `IN`）；跨表条件与 `org_path` 前缀匹配留 P1。
4. 本阶段**不做结果缓存**，避免「缓存命中绕过权限」的隐患路径；`docs/02` §7.1 的 5min 结果缓存条目归 P1。
5. 不为让用例通过而放宽 Guard 规则，也不缓存权限结果；权限缓存 TTL 硬上限 60s，`policy.changed` 到达后主动失效。

## 5. 遗留问题清单（按 P1 任务号归位）

| # | 现象 / 缺口 | 归属任务 | 阶段 | 阻塞程度 |
| --- | --- | --- | --- | --- |
| 1 | OR / CTE / 子查询 / UNION 绕过复核未做；复合查询当前保守拦截 | P1-21（完整 AST 校验） | W7 | 高：放开生产接入的前置条件 |
| 2 | 跨表 `row_filter`、`org_path` 前缀匹配未支持 | P1-21 / P1-26（安全用例含 org_path） | W7 | 中 |
| 3 | Milvus 向量召回、Few-shot、值检索、置信度双阈值未接入（当前关键词打分） | P1-10 ~ P1-13 | W6 | 高：模型准确率上限依赖语义层与召回 |
| 4 | ~~历史详情不回显单元格值；结果快照未持久化（旧会话不重跑 SQL）~~ → **已收口**：`query_snapshot` 每次成功问数都写裁剪快照，控制台与小程序共用 `GET /api/v1/queries/{id}/card`；超过 20 行提示重跑，全量结果集仍不落库（红线 11） | P1-24（历史筛选与回放） | W7 | 已解决 |
| 5 | 403 申请权限抽屉只收集信息，审批流回写与策略模拟器未接 | P1-16（策略页）/ P1-25（会话审计） | W6/W7 | 低 |
| 6 | `policy.changed` 推送为进程内队列，多实例持久化重试未做 | P1-29（审计全量）/ P1-30（权限压测） | W8 | 中 |
| 7 | 题库已补到 50/50；模型口径 EX 基线未出（gold SQL 基线已 50/50） | P1-17（召回评测）/ P1-27（口径复核） | W6/W7 | 高：阻塞 P0 EX ≥65% 验收 |
| 8 | 在线 LLM 厂商端点未跑通真机链路；端到端 token/cost/`policy_hash` 回填未经真实流水线验证 | P1-31（性能基线）前置环境 | W8 | 高：阻塞端到端验收与成本出数 |
| 9 | Compose 镜像构建 / 回滚演练未在本机实测；多副本、KMS 托管、观测独立部署未覆盖 | P1-36（阶段评审）+ SRE 后续 | W8 起 | 中 |
| 10 | SQL 自修正（`sql_fix` ≤2 次）未做 | P1-20 | W7 | 中 |
| 11 | 洞察摘要 / Text2Chart 未做 | P1-22 | W7 | 低 |
| 12 | 认证中心管理台 8 页未做 | P1-07 / P1-16 / P1-25 | W5–W7 | 低 |
| 13 | 执行器 PG 方言 `statement_timeout` 未适配（当前 MySQL `max_execution_time`） | P1-21 / 执行器方言扩展 | W7 | 中 |
| 14 | `SELECT *` 拒绝已生效；`SELECT` 别名遮蔽、列名遮蔽等隐蔽越权场景未纳入回归集 | P1-21 / P1-26 | W7 | 中 |

## 6. 阶段评审建议

### 6.1 建议结论

**有条件收口，进入 P1**。安全底座（Guard AST、只读执行、权限注入复核、脱敏、错误收敛、隔离）与工程闭环（历史回放、审计 outbox、脚本化回归）已具备评审条件；两项验收口径（模型 EX、真机回滚）受环境阻塞，须在 P1 前期补齐。

### 6.2 进入 P1 前的必办项

1. **起通在线 LLM 链路**：在线厂商 API（OpenAI 兼容）端点就绪，跑通一次真实「问题 → SQL → 结果 → 历史」链路；`tokens_in/out/cost`、`policy_hash`、`step_ms` 在 `query_log` 与观测大盘可见；
2. **跑模型口径 EX**：50 题题库已就位，接在线模型出 EX（≥65% 门禁），失败题 100% 打归因标签；
3. **Compose 环境完成一次回滚演练**：发布 → 回滚上一版本镜像 → 健康探测通过，记录耗时 <5min 到 `docs/eval/w4-rollback.json`；
4. **保持数据源隔离**：P1-21 完整 AST 复核上线并通过 15 条复合查询注入用例前，P0 环境不接生产库。

### 6.3 风险提示

- 当前 Guard 对 UNION / 复杂复合查询偏保守（直接拦截），P1 放开时必须先补对应 AST 复核用例，不能直接降级为放行；
- 50/50 的 gold SQL 基线只证明「标准 SQL 能过 Guard 并执行」，不能替代模型问数准确率评审；
- 推送重试为单机内存队列，多实例部署前需先做持久化（P1-29），避免策略变更事件在重启时丢失。

## 7. 产物索引

| 产物 | 路径 |
| --- | --- |
| 安全回归结果 | `docs/eval/w4-security-regression.json` |
| 评测基线结果 | `docs/eval/w4-eval-baseline.json` |
| 评测题库 | `docs/eval/questions-v0.1.csv`（50 条 enabled） |
| Compose 编排与镜像 | `compose.yaml`、`backend/insightql/Dockerfile`、`backend/uniauth/Dockerfile`、`frontend/Dockerfile` |
| 部署 / 回滚脚本 | `scripts/deploy/poc-compose-up.sh`、`scripts/deploy/rollback-drill.sh` |
| 探针脚本 | `scripts/dev/oidc_probe.py`、`scripts/dev/history_check.py` |
| 回归 / 评测脚本 | `scripts/dev/w4-security-regression.py`、`scripts/dev/w4-eval-run.py` |
