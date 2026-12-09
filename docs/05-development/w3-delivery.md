# W3 交付说明：流水线主干（问数闭环）

> 对应 `docs/04-开发计划/P0-最小可用闭环.md` W3 任务表（P0-18…P0-26）、`docs/02` §1.4 / §2.2 / §6.1–6.4 / §10.3。本文只记录已落地的事实、复验命令与未做边界；不写「应该可以」。

## 1. 本期交付了什么

| WBS | 任务 | 状态 | 关键文件 |
| --- | --- | --- | --- |
| P0-18 | 编排状态机 `received→authz→linking→generating→guarding→executing→answering→done`，异常 `clarify/failed/denied` | 完成 | `app/pipeline/states.py`、`app/pipeline/orchestrator.py`、`tests/test_pipeline_states.py`、`tests/test_orchestrator.py` |
| P0-19 | SSE 通道：受理返 `query_id`+流地址，`recall/generate/guard/execute/insight/done`+`error`，`seq` 单调、断线续传 | 完成 | `app/api/v1/ask.py`、`app/pipeline/events.py`、`app/services/ask_service.py`、`frontend/packages/api/src/sse.ts`、`tests/test_events.py` |
| P0-20 | 意图与澄清：规则槽位（时间/维度/口径），最多反问 2 轮，第 3 轮给候选 | 完成 | `app/services/intent.py`、`tests/test_intent.py` |
| P0-21 | Prompt 与模型：6 模板、Jinja2 `StrictUndefined` + 8 变量白名单、模型注册与 `v3→v3-lite` 降级 | 完成 | `app/services/prompt_render.py`、`app/services/prompt_templates.py`、`app/services/prompt_service.py`、`app/services/model_registry.py`、`tests/test_prompt_render.py`、`tests/test_model_registry.py` |
| P0-22 | 轻量召回：表注释+关键词打分，表 ≤8、列 ≤30，上下文带 `row_filter/deny_columns`，无权限列不进上下文 | 完成 | `app/services/recall.py`、`tests/test_recall.py` |
| P0-23 | 平台审计 outbox：`query_log` 与 `audit_outbox` 同事务；relay 批量投递、`event_id` 幂等、指数退避 | 完成 | `app/repositories/queries.py`、`app/services/audit_relay.py`、`app/clients/audit_events.py`、`tests/test_audit_relay.py` |
| P0-25 | 前端问数页：6 步时间线、澄清气泡、结果表分页、SQL 面板按 `text2sql:sql:view` 隐藏 | 完成 | `frontend/apps/console/src/views/ChatView.vue`、`frontend/apps/console/src/router.ts`、`frontend/packages/api/src/endpoints.ts`、`frontend/packages/api/src/sse.ts` |
| P0-24 | BFF 编排接入：JWT 本地验签（W2 已有）、权限点拦截在 authz 节点、SSE 由平台直发、错误码归一 | 完成（沿用 W2 验签底座） | `app/api/deps.py`、`app/clients/authz.py`、`app/core/errors.py` |
| P0-26 | Guard 拦截矩阵用例集 | **顺延 W4** | 本周只交付保底 AST 校验，见 §5 |

门禁（本机 hermetic 单测，不连真实 PG/MySQL/LLM）：

- 后端：`ruff check app tests` → All checks passed；`mypy app` → 58 文件无 issue；`pytest` → **99 passed**。
- 前端：`pnpm typecheck` 7 包全 Done；`pnpm test` → **18 passed**；`pnpm lint` → 0 problem。

## 2. 编排状态机（P0-18）

状态与合法迁移集中在 `states.py`，主链路 `MAIN_FLOW`，终态 `done/failed/denied`；`clarify` 不是终态，日志保持打开供续跑追加帧。固定七个 span：`t2sql.guard` 等命名见 `states.py`。

`Orchestrator.run()` 先 `_authz()` 再进 `_flow()`：

- 鉴权拒绝 → `denied`，记 `data.deny` 审计，不进入 recall/generate；
- `ApiError` 按业务码映射 `denied/failed`；未预期异常收敛 `UPSTREAM_UNAVAILABLE`，不回显堆栈；
- 每个节点失败都落 `step_ms`、`error_code` 与事件帧，**不允许静默 catch**（`except` 后必须走 `_fail_from_api` / `_fail_unexpected` / `_deny`）；
- `resume()` 跳过鉴权，`clarify → linking` 续跑同一轮，轮次 +1。

## 3. SSE 通道（P0-19）

四条冻结路由（`docs/contracts/openapi.yaml`）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/ask` | 202，返回 `{query_id, stream_url}` |
| GET | `/api/v1/ask/{query_id}/stream` | `text/event-stream`，`Last-Event-ID` 续传 |
| POST | `/api/v1/clarify/{query_id}` | 澄清答案续跑同一轮 |
| GET | `/api/v1/queries/{query_id}` | 结果只读视图，含可选 `sql_text` |

帧结构 `{event, stage, seq, elapsed_ms, payload}`；`seq` 由 `EventLog` 单调发放，回放按 `replay_after(last_seq)` 只补缺口，**不重跑流水线**。终态才广播 `CLOSE_SENTINEL`；`clarify` 不关闭。事件集合：`recall/generate/guard/execute/insight/done/clarify/error`，契约见 `docs/contracts/sse-events.schema.json`。

前端 `streamAsk` 用原生 fetch + 内存 Bearer（不读 localStorage），断线把上次 `seq` 放进 `Last-Event-ID`。

## 4. 意图与澄清（P0-20）

规则抽取三个槽位：`time_range`（时间正则/关键词）、`dimension`（维度词）、`metric`（指标词）。`MAX_CLARIFY_ROUNDS=2`：未到上限且有缺失槽位 → `needs_clarify=true` 停在 `clarify`；达到上限后 `needs_clarify=false`，改由 `candidates` 给候选理解，不再阻塞。P0 不接 LLM 意图模型，保证链路可跑、可测。

## 5. Prompt 与模型（P0-21）+ Guard 保底

**Prompt**：`prompt_render.py` 先用 Jinja2 AST 解析越权变量，不在白名单（`question/dialect/schema/metrics/row_filter/deny_columns/examples/history`）直接抛 `PromptRenderError`；再用 `StrictUndefined` 渲染，未定义取值同样失败，不补默认值、不静默丢字段。6 个模板编码：`intent/schema_link/sql_generate/sql_fix/insight/deny`，DB 已发布版本优先，内置正文兜底；启动幂等灌 v1。

**模型**：`model_config` 注册 `sql-v3`（主）/ `sql-v3-lite`（轻量），Key 只存 KMS 引用。`route()`：表 ≤1 且列 ≤6 且未命中指标 → lite，否则 v3；`fallback()` 沿注册链降级，主模型失败跳 lite 并标注 `degraded=true`；两跳都不可用抛 503，不伪造 SQL。推理全部走在线厂商 API（OpenAI 兼容 `/chat/completions`，Qwen / DeepSeek / OpenAI 等），项目不自建推理节点；端点、provider、模型名由 `.env` 或 DB 注入，API Key 经 `kms://llm/...` 引用解析为 Bearer，代码与日志不出现明文。

**Guard（W3 保底，非完整矩阵）**：`guard.py` 用 sqlglot AST 解析，拒绝空 SQL、解析失败、多语句、DDL（Create/Drop/Alter/Command/Grant/Set/Use/Merge）、DML（Insert/Update/Delete）、非 `SELECT/WITH`。完整拦截矩阵（表列白名单 AST 复核、`deny_columns` 二次校验、OR/CTE 绕过、强制 LIMIT、row_filter 注入、`SELECT *` 拦截）属 **W4（P0-27）**，本周不提前写成半成品开关。

## 6. 轻量召回（P0-22）

`recall.py` 表注释 + 关键词打分；`MAX_TABLES=8`、`MAX_COLUMNS=30`，超限裁剪而非截断字符串。权限减法在进上下文之前完成：表白名单做交集，`deny_columns` 列直接删除（不是提示模型「不要用」）；召回上下文携带 `row_filter / deny_columns / mask_columns / policy_hash`。Milvus 向量召回未就绪，本阶段不接。

## 7. 审计 outbox（P0-23）

- 受理即落 `query_log(received)`；终态在**同一 session、同一事务**回填 `query_log` 并写 `audit_outbox`（`data.query` / `data.deny` / `sql.blocked`），事务失败一起回滚，不出现「有日志无审计」。
- `audit_outbox` 只允许 INSERT 与 relay 状态推进，无 UPDATE/DELETE 原始事件；`event_id` 唯一，`ON CONFLICT DO NOTHING` 幂等。
- `AuditRelay.drain_once` 每 5s 一轮，批量 ≤50 投递认证中心 `/api/v1/audit/events`；整批失败逐条退避，`max_retry=6`，指数退避 `30s × 2^retry` 封顶 `3600s`，到期才重投，超上限转 `dead` 待告警。

## 8. 前端问数页（P0-25）

`ChatView.vue`：

- **6 步时间线**：意图识别 → 上下文召回 → SQL 生成 → 安全校验 → 数据执行 → 结果洞察，状态 `pending/active/done/error`，随 SSE 帧推进；
- **澄清气泡**：候选点选 + 自由文本，提交走 `submitClarify` 续跑同一轮；
- **结果表分页**：数组行映射为对象喂 `QTable`，每页 10 行，上一页/下一页；
- **SQL 面板**：仅在 `session.hasPermission("text2sql:sql:view")` 时渲染，无权限不挂载（不是渲染后隐藏）；SQL 文本来自 `GET /queries/{id}` 的 `sql_text`。
- 路由 `/chat`，`meta.perm=text2sql:chat:ask`，菜单由路由表 + 权限点自动生成，前端不写角色判断。

## 9. 验收口径与未做边界

**W3 评审点**：一句中文问题 → 召回上下文 → 生成 SQL → SSE 逐步显示 → 结果表格；拒绝行为本周只验「只读连接拦 DDL」一条。

已在 hermetic 单测覆盖：状态迁移合法/非法、事件 seq 与回放、槽位抽取与轮次上限、白名单越权变量渲染失败、模型路由与降级、召回裁剪与权限减法、Guard 保底拒绝集、outbox 幂等与退避、编排失败分支落 `error_code`。

**本机未跑真实链路**：PG（`t2sql`）、只读 MySQL（`live_dw`，宿主 3307）、在线 LLM 兼容端点当前未确认在运行；端到端「中文问题→结果表」需在这些依赖起来后复跑。单测不连真实 DB/网络。

**顺延 W4（不在本周展开）**：Guard 完整拦截矩阵与越权列 AST 复核、强制 LIMIT、row_filter AST 注入；并发限流；权限缓存 60s + `policy.changed` 主动失效接入；50 题 EX 评测跑批。
