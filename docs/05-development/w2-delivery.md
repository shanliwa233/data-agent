# W2 交付说明：数据源接入 + 认证中心策略引擎

> 对应 `docs/01` W2 周期、`docs/02` §4.1–4.2 与 §12.2.2。本文记录**已跑通的事实**、一键复验方式、以及没做完的部分，避免口头结论和实现脱节。

## 1. 本期交付了什么

| 项 | 状态 | 证据 |
| --- | --- | --- |
| 直播电商数仓（MySQL 8.0，21 表） | 完成 | 587,534 行，六条恒等式 0 差异，30 题 gold SQL 全通 |
| 平台数据源接入 + Schema 同步 | 完成 | `datasource` 1 行、`ds_table` 14 行、`ds_column` 134 行，二次同步 diff 为空 |
| 认证中心 `batch-check` / `data-scope` | 完成 | 13 项 Java 单测通过，接口实跑 200 |
| 策略引擎（DENY 优先、并集、脱敏覆盖、指纹） | 完成 | `PolicyEvaluatorTest` 覆盖 8 类场景 |
| 策略种子 + 分析师账号 | 完成 | `uniauth.policy` 3 行，`sub_10002/analyst01` 绑定 analyst 角色 |
| `policy.changed` webhook → 平台缓存失效 | 完成 | 改 华东→华南 后 **3.34s** 平台即看到新条件 |
| 前端数据源页 / 工作台（P0-15、P0-16） | 完成 | 列表/接入/连通性/同步 diff/字段只读表/数据范围；工作台真实计数，见 §7 |
| 契约测试（P0-17，JSON Schema） | 完成 | `contracts/` 3 份 schema，Python 14 项 + Java 3 项共用同一份，见 §6.1 |
| 数据源详情独立子路由 | 完成 | `/datasources/:id/tables` 可直达、可刷新，见 §6.2 |
| Element Plus 按需引入 + 首屏预算门禁 | 完成 | 首屏 45.0 kB gzip，`build:budget` 卡 120 kB，见 §6.3 |

门禁：平台 `ruff` / `ruff format --check` / `mypy` / `pytest`（31 passed，含契约 14 项）全绿；认证服务 `mvnw -o test` 16 passed（含 checkstyle 0 violation、契约 3 项）；前端 `pnpm typecheck` / `lint` / `test`（15 passed）/ `console build:budget` 全绿。

## 2. 数据源接入（14 张表）

数据源记录：`id=1`，`code=live_dw`，`127.0.0.1:3307/live_dw`，账号模式 `readonly`，凭据引用 `kms://ds/live_dw_ro`，`max_rows=5000`，`query_timeout_s=30`。

只读账号 `t2sql_ro` 只能看到 6 dim + 5 dws + 3 ads 共 14 张表，`dwd_*` 明细表与 21 张的完整视图不在其可见范围内——这是刻意的：权限裁剪从数据库账号开始。

| 表 | 列数 | 表 | 列数 |
| --- | --- | --- | --- |
| `ads_anchor_rank_day` | 8 | `dim_user` | 10 |
| `ads_category_rank_day` | 7 | `dws_anchor_day` | 12 |
| `ads_gmv_overview_day` | 11 | `dws_funnel_day` | 9 |
| `dim_anchor` | 8 | `dws_live_session_stat` | 19 |
| `dim_date` | 9 | `dws_product_day` | 9 |
| `dim_product` | 11 | `dws_room_hour` | 7 |
| `dim_room` | 7 | `dim_sku` | 7 |

合计 14 表 / 134 列。`dim_user` 的 `region`（华东/华南/华北/西南）是专门为行级权限准备的可过滤列。

复验：

```powershell
cd backend/insightql
uv run python ../../scripts/dev/w2-sync-datasource.py
```

脚本做四件事：建数据源（幂等）→ 连通性测试 → 全量同步 → 打印 14 张表与列数。第二次运行 diff 必须是 `added=0 removed=0 changed=0`。

同步实现要点：一次 `information_schema` 查询拉全库表、列、分区、基数，避免表数 × 列数的 N+1；敏感列按列名启发式打标（`phone` / `idcard` / `email` / `name` / `address`），写进 `ds_column.sensitive`，供 W3 的 mask 逻辑兜底。

## 3. 认证中心：策略与接口

### 3.1 策略形状（已入库）

| id | 主体 | 资源 | 效果 | 行级条件 | 脱敏 | 优先级 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | role:analyst | `live_dw.*` | allow | `region IN ('华东')` | `nickname → name` | 100 |
| 2 | role:analyst | `live_dw.dim_user.city_level` | deny | — | — | 200 |
| 3 | role:admin | `live_dw.*` | allow | — | `phone → phone` | 100 |

`/api/v1/data-scope?datasource=live_dw` 用 analyst 令牌的实测响应：

```json
{"datasource":"live_dw","tables":["*"],"deny_tables":[],"row_filter":"(region IN ('华东'))",
 "deny_columns":["city_level"],"mask_columns":{"nickname":"name"},"expires_in":60,"policy_hash":"3c676fee"}
```

求值口径（与 `docs/03` §4.2 一致，已补文档）：

- DENY 优先于 ALLOW；多条 ALLOW 取并集；`priority` 数值大者先合并，脱敏列按优先级从低到高覆盖，高优先级最终生效。
- 资源写成 `live_dw.*` 时 `tables` 返回 `["*"]`，表示该数据源全部表可见；此时若存在表级 DENY，用 `deny_tables` 表达「除这些表以外」，平台做减法后再进召回白名单。
- 没有任何 ALLOW 命中 → `tables=[]`，服务层转 403，**绝不默认放开**。
- 角色继承沿 `parent_id` 向上取祖先：下级角色自动获得所有祖先角色的权限点（`docs/02` 原有注释方向写反，已改）。
- `policy_hash` = 命中策略按 id 排序 → 键有序无空白 JSON → sha256 前 8 位；`batch-check` 的哈希取排序后权限点集合的哈希。

### 3.2 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/authz/batch-check` | body `{sub, app, checks[]}`，≤50 点，`sub` 必须等于令牌主体 |
| GET | `/api/v1/data-scope` | `?app=text2sql&datasource=live_dw` |
| PATCH | `/api/v1/policies/{id}` | body `{condition, mask_columns, status}`，要求 `text2sql:admin` |
| POST | `/webhooks`（平台侧） | header `X-Webhook-Token`，`policy.changed` 到达即清空平台缓存 |

平台侧另有 `GET/POST /api/v1/datasources`、`GET /{id}`、`POST /{id}/test`、`POST /{id}/sync`、`GET /{id}/tables`、`GET /{id}/scope`、`DELETE /{id}`。

## 4. 评审点复验（一条命令）

```powershell
cd backend/insightql
uv run python ../../scripts/dev/w2-authz-check.py
```

脚本自己走授权码 + PKCE 拿两个令牌（`analyst01` / `admin`），然后验证：

1. 平台 `scope` 行级条件是 `(region IN ('华东'))`，`city_level` 被禁，`nickname` 脱敏；
2. `batch-check`：analyst 有 `chat:ask`、无 `datasource:manage`；替他人鉴权返回 403；
3. analyst 改策略 403；admin 改策略 200；
4. **改完立即**（不等 TTL）再取 scope 已经是 `华南`，`policy_hash` 变化；
5. 还原成 `华东` 后平台立刻回到 `华东`，保持种子可重复。

实测输出：

```
PASS  平台 scope 返回 200  (200)
PASS  行级条件是华东  ((region IN ('华东')))
PASS  城市等级列被禁
PASS  昵称脱敏为 name
PASS  policy_hash 为 8 位  (3c676fee)
PASS  batch-check 200  (200)
PASS  analyst 有权问数
PASS  analyst 无权管数据源  ([True, False])
PASS  不能替他人鉴权（403）  (403)
PASS  analyst 改策略 403  (403)
PASS  admin 改策略 200  (200)
PASS  平台 60s 内看到新条件  (3.34s)
PASS  policy_hash 已变化  (3c676fee -> 1816be3e)
PASS  策略已还原为华东  (200)
PASS  还原后平台立刻回到华东  ((region IN ('华东')))
结论：全部通过
```

## 5. 踩过的坑（下次别再踩）

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `mvnw compile` 被 checkstyle 拦：`NewlineAtEndOfFile` × 10 | 脚本写文件时没留末尾换行 | 所有新 Java 文件补 `\n`；写文件统一走带换行的写入方式 |
| 启动失败：`AuthzMapper` bean 找不到 | `@MapperScan` 只扫了 `identity`、`audit` | 加上 `com.insightql.uniauth.policy` |
| 平台 `/scope` 一律 503 | 平台调认证中心时**没带用户令牌**，认证中心 401 | `AuthzClient` 增加 `token` 参数，透传调用者的 Bearer |
| `policy.changed 推送失败 400 Invalid HTTP request` | JDK `HttpClient` 对 `http://` 发 h2c 升级，uvicorn 直接判非法请求 | `RestClient` 显式用 HTTP/1.1 的 `JdkClientHttpRequestFactory` |
| 表级 DENY 被通配 ALLOW 吃掉 | `tables=["*"]` 无法表达「除了某表」 | 新增 `deny_tables` 字段，平台做减法 |
| `docker exec ... psql -c "含 \" 的 SQL"` 失败 | PowerShell 引号在多层转义里被吃 | SQL 写文件后用 `-f -` 或改成单引号包裹 |

## 6. 本轮补完的三项

### 6.1 双服务契约测试（P0-17）

`contracts/` 是跨服务**机器可校验**的唯一口径，`docs/03` §4 是它的文字版，两者冲突时以本目录为准并回头改文档：

| 文件 | 约束重点 |
| --- | --- |
| `contracts/authz/batch-check.response.schema.json` | `results[]` / `ttl`（1–60）/ `policy_hash`（`^[0-9a-f]{8}$`），`additionalProperties: false` |
| `contracts/authz/data-scope.response.schema.json` | 8 个必填字段；`row_filter` 允许 `null`；`tables` 可含 `*` |
| `contracts/events/webhook.request.schema.json` | `event` 枚举四类：`user.created` / `user.disabled` / `role.changed` / `policy.changed` |

两侧各自读同一批文件做断言，改契约时两边会同时红：

- Python：`backend/insightql/tests/test_contracts.py`（14 项）——schema 自校验、`DataScopeOut` 序列化后与契约一致、`_parse_scope` 接受契约 payload 且拒绝结构漂移（`tables` 传成字符串时 503）、`WebhookEvent` 合法/未知事件、平台 OpenAPI 是否把契约字段声明出去。
- Java：`backend/uniauth/src/test/java/com/insightql/uniauth/api/ContractSchemaTest.java`（3 项）——用 Jackson 序列化 `DataScopeResponse` / `BatchCheckResult`，与 schema 的 `properties` + `required` 做双向集合比对。Maven Central 在本机不可达，因此不引入 json-schema-validator，只做结构比对。

复验：`cd backend/insightql && uv run pytest tests/test_contracts.py -q`；`cd backend/uniauth && ./mvnw -o test`。

### 6.2 数据源详情子路由

`/datasources/:id/tables` 是独立路由（`name: datasource-tables`，`meta.perm` 仍是 `datasource:manage`，不进侧栏）。列表页「查看表与字段」改成 `RouterLink`，原先的页内展开面板已删除——同一份 schema 只有一处渲染入口。

页面内容：面包屑「数据源 / live_dw」+ 返回列表 + 刷新 + 5 项事实（名称+code、连接、账号、最近同步相对时间、`14 张表 · 134 个字段`）+ `SchemaBrowser` 表清单。非法 id 给不可重试的错误态，不是空表。

### 6.3 Element Plus：按需引入，不全量注册

**结论：引入，但只走按需解析，禁止 `app.use(ElementPlus)` 和全量 CSS。** 理由是全量注册的代价已经量出来了：

| 方案 | 首屏 JS+CSS（gzip） | 表单/表格密集页 chunk |
| --- | --- | --- |
| 自研组件（引入前） | 45.0 kB | — |
| 全量 `app.use(ElementPlus)` + `dist/index.css` | 398.6 kB | — |
| **按需解析（当前采用）** | **45.0 kB** | 表单 7 件 + 表格 + 分页 + 弹窗 + `ElMessage`：133 kB |

按需方案的布局：`vite.config.ts` 里 `unplugin-vue-components` 的 `ElementPlusResolver({ importStyle: "css" })` 负责模板里的 `<el-form>` 自动注册并带上该组件样式，`unplugin-auto-import` 负责 `ElMessage` 这类函数式 API；`dirs: []` 关掉本地组件自动全局注册，本地组件继续显式 import。

两个必须知道的细节：

- 不要用 `import { ElButton } from "element-plus"` 衡量体积。esbuild 对这种 barrel 导入不 tree-shake（实测命名导入与全量同为 324.6 kB gzip），而 Vite 生产构建用 Rollup 能摇掉；用 esbuild 数字判断会得出「按需无效」的错误结论。要看真实体积就 `vite build` 后读产物。
- 首屏预算门禁是 `pnpm --filter @insightql/console build:budget`，脚本 `frontend/scripts/check-bundle-budget.mjs`：首屏（`index.html` 直接引用的 js+css）≤ 120 kB、单个 chunk ≤ 160 kB、全部产物 ≤ 900 kB gzip，超了直接非 0 退出。阈值可用 `BUDGET_FIRST_SCREEN_KB` / `BUDGET_CHUNK_KB` / `BUDGET_TOTAL_KB` 覆盖。

### 6.4 仍未做

- **审计 relay**：`audit_outbox` 里 `datasource.create` 仍是 `pending`，投递属于 W3（认证中心 `/api/v1/audit/events`）。
- **数据源列表的表数/列数**：当前列表 payload 没有这两个字段，只有工作台统计接口带汇总；要不要为此扩接口还没定。

## 7. 前端交付（P0-15 / P0-16）

控制台（`frontend/apps/console`）本轮改造：

| 能力 | 实现要点 |
| --- | --- |
| 令牌与错误 | `packages/api` 注入 Bearer、透传 403 `details`、`ApiError` 带 `policy_hash`/`permission` |
| 权限点来源 | `GET /api/v1/me/permissions`（BFF 代取 batch-check），前端不再有 `ALL_PERMISSIONS` 兜底常量 |
| 路由守卫 | `meta.perm` 判定，无权限直接跳 `/forbidden?perm=…`，页面不渲染 |
| 数据源页 | 列表、接入表单（只收 `kms://` 引用）、连通性测试、立即同步 + diff（空 diff 提示「元数据无变化」）、数据范围预览、删除二次确认；表与字段在独立子路由 `/datasources/:id/tables`（见 §6.2） |
| 工作台 | `GET /api/v1/stats/overview`：今日提问 / 成功率 / 平均与 P95 耗时 / 最近失败 / 数据源健康 / 我的 11 个权限点 |
| 403 兜底 | 顶部条 + 右侧抽屉列出缺失权限码与 policy，可跳认证中心申请 |

实测（admin，`sub_10001`）：工作台 13 条提问、9 成功、成功率 69.2%、平均 2.5s / P95 3.8s；数据源页同步返回 14 表 / 134 列、diff 为空；`测试连接` 42ms；数据范围 `policy e558cbaa`、脱敏列 `phone`。

## 8. 本地启动的凭据前提（易踩）

`app/core/kms.py` 的 `LocalKms` 现在按「进程环境变量 → `.env` 文件」顺序取值，所以：

```bash
cp backend/insightql/.env.example backend/insightql/.env   # 含 KMS_DS_LIVE_DW_RO
```

之后直接 `uv run uvicorn app.main:app --port 8080` 即可同步，不必每次 `export`。**只启动服务不建 `.env` 时，`/datasources/{id}/sync` 会返回 503「数据源凭据不可用」**——这是设计上的失败即拒绝，不会回落到空口令。