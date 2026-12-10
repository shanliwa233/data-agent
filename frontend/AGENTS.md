# AGENTS.md · 前端（Vue 3 + TypeScript）

> **作用域**：`frontend/`。本文件补充 `../AGENTS.md`，红线以根文件为准。
>
> **对齐依据**：`docs/01-需求分析说明书.md` §8（端形态与页面清单，含小程序边界）；`docs/02-功能详细设计.md` §11.5（认证中心页面）、§12（字段口径）；`docs/03-系统架构设计.md` §1.2（Vue 3 统一前端）、§5（技术栈）、§6.1（两套系统独立部署）；原型 `prototype/text2sql-prototype.html`（29 页，视觉与文案基准）。
>
> **定位**：一个仓库承载三个交付物——InsightQL 控制台（16 页，`:8080`）、UniAuth 管理台（8 页，`:8081`）、微信小程序（5 屏）。**前端不定义权限、不判定数据可见性**，只展示与消费后端结果。

---

## 1. 技术栈（版本锁定）

| 组件 | 版本 | 用途 |
| --- | --- | --- |
| Vue | 3.5.x | `<script setup>` + Composition API，禁止 Options API |
| TypeScript | 5.7.x | `strict: true`，禁止 `any`（确需时用 `unknown` + 收窄） |
| Vite | 7.x | 构建，产物纯静态 |
| Vue Router | 4.5.x | 路由 `meta.perm` 驱动菜单与守卫 |
| Pinia | 3.x | 仅放会话、权限点、UI 偏好 |
| Element Plus | 2.14.x | 表格、表单、抽屉、日期选择；按需引入，见 §11 |
| ECharts | 5.6.x | Text2Chart 图表 |
| Axios | 1.7.x | HTTP；401 统一跳认证中心，403 统一提示申请权限 |
| pnpm / Node.js | 10.x / 22 LTS | 构建环境，不进生产镜像 |
| uni-app | 3.x（Vue 3 语法） | 微信小程序，只做问数 / 结果 / 订阅 |

禁止引入第二套 UI 框架、第二套状态库、jQuery、Moment.js（用 `date-fns` 或原生 `Intl`）。

---

## 2. 目录结构

```
frontend/
├─ apps/
│  ├─ console/        # InsightQL 控制台：bi.text2sql.local:8080
│  ├─ admin/          # UniAuth 管理台：auth.idp.local:8081
│  └─ mini/           # 微信小程序（uni-app）
├─ packages/
│  ├─ api/            # OpenAPI 生成的类型 + 请求封装（禁止手写接口 DTO）
│  ├─ auth/           # 权限码常量、usePermission、401/403 处理
│  ├─ ui/             # 设计令牌 + 基础组件（表格壳、状态标签、空态、KPI 卡）
│  └─ charts/         # ECharts 按需注册与统一主题
├─ package.json / pnpm-workspace.yaml
└─ AGENTS.md
```

若暂不拆 workspace，可退化为单应用 `src/systems/{console,admin,mini}`，但**仍禁止**跨系统直接 import 视图组件；共享的只能进 `packages/*`。

**边界**：`console` 与 `admin` 是两套独立部署产物，不共享路由、不共享登录态存储；同一浏览器里两个 tab 各自持有自己的会话。

---

## 3. 页面与路由

控制台 19 页（原型 16 页 + `/gate` 门禁与灰度 + `/badcases` Badcase 待办池 + `/boards` 看板订阅看板，后者复用 `chatAsk` 权限）：

| 路径 | 页面 | `meta.perm`（建议基线） |
| --- | --- | --- |
| `/dashboard` | 工作台 | — |
| `/chat` | 对话式问数 | `text2sql:chat:ask` |
| `/dashboards` | 看板与订阅 | — |
| `/boards` | 看板订阅看板（重跑、订阅增删启停、立即试跑） | `text2sql:chat:ask` |
| `/history` | 查询历史（含导出 CSV/XLSX、保存为看板） | — |
| `/datasources` | 数据源 | `text2sql:datasource:manage` |
| `/semantic` | 语义模型 | `text2sql:semantic:edit` |
| `/knowledge` | 术语与样例 | `text2sql:knowledge:manage` |
| `/models` | 模型配置 | `text2sql:admin` |
| `/prompts` | 提示词管理 | `text2sql:admin` |
| `/eval` | 评测中心 | `text2sql:eval:run` |
| `/badcases` | Badcase 待办池 | `text2sql:eval:run` |
| `/gate` | 门禁与灰度 | `text2sql:semantic:publish` |
| `/settings` | 成员与权限（只读，跳认证中心） | `text2sql:admin` |
| `/modules` | 功能模块地图 | — |
| `/arch` | 系统架构图 | — |
| `/deploy` | 技术栈与部署 | — |
| `/observability` | 观测大盘（只读） | `text2sql:admin` |
| `/tracing` | 链路与日志（只读） | `text2sql:admin` |

导出按钮不做页面级权限判定，用 `v-perm="'text2sql:query:export'"` 控制；无该权限的账号（如 `analyst01`）看不到导出入口，后端同样 403，两层都在。

管理台 8 页：`/login`、`/users`、`/orgs`、`/roles`、`/apps`、`/policies`、`/sessions`、`/audit`。
小程序 5 屏：`/home`、`/chat`、`/result`、`/boards`、`/me`。

路由规则：

- 所有业务路由 `meta.perm` 必须写权限码；页面内按钮级权限用 `v-perm="'text2sql:query:export'"` 指令。
- 菜单由路由表 + 权限点自动生成，不手写两套菜单；无权限路由**不注册**，直接访问返回 403 页（不是空白）。
- 设计文档类页面（`/modules`、`/arch`、`/deploy`）只读，内容与 `docs/` 保持同步，不允许出现"即将上线"这类占位。
- 页面标题、副标题沿用原型文案口径（如 `/chat` 副标题需说明「权限上下文由认证中心实时下发」）。

---

## 4. 登录与会话

登录流程固定，不许自建账号密码表单：

1. 未登录访问 → 302/跳转到 `AUTH_ISSUER/oauth/authorize`，带 `client_id`、`response_type=code`、`scope=openid profile text2sql.read`、`redirect_uri`、`code_challenge`（PKCE `S256`）。
2. 回调页用 `code` 换 token（请求发到自家 BFF，client_secret 只在服务端）。
3. access_token **只放内存**（Pinia 变量），refresh 依赖 HttpOnly Cookie；页面刷新先静默续期，失败立即跳登录。
4. 登出调用认证中心 `/oauth/logout` 并清空内存态，不做「仅前端清 token」。

禁止：`localStorage` / `sessionStorage` 存 token、token 拼进 URL、把 `client_secret` 打进前端包、在控制台打印令牌。

401 / 403 处理集中在一个 Axios 拦截器：

- 401 → 清空会话 → 跳授权端点（带 `returnTo`，只允许站内相对路径，防开放重定向）。
- 403 → 不重试、不静默降级，弹出「申请权限」抽屉，展示缺失的权限码与所属应用，附跳转认证中心的链接。

---

## 5. 权限点与能力判定

- 权限码集中定义在 `packages/auth/permissions.ts`，与认证中心注册的 11 个一一对应；禁止在组件里写字符串字面量。
- 权限点来源只有一个：`GET /api/v1/me/permissions`（平台 BFF 用用户令牌代调认证中心 `batch-check`，一次问完全部 11 个点）。前端不直连 8081，也不保留本地兜底常量；结果存 Pinia 并打时间戳，**超过 60s 的缓存必须重新拉取**（与后端 TTL 对齐），收到 403 时立即失效重拉。
- 能力判定只表达「能不能看到入口」，不表达「能看到哪些数据」；数据范围由后端的 `row_filter` / `mask_columns` 决定，前端不做二次过滤兜底。
- 禁止用角色名判断（`role === 'admin'`），禁止用页面路径猜权限。

---

## 6. API 层

- `packages/api` 的类型由 `pnpm gen:api` 从 `/api/v1/openapi.json` 生成，**不手写**请求/响应 DTO；字段改名先改后端再重生成。
- 统一走 `packages/api` 的 `apiFetch`（原生 `fetch`，`API_BASE` 取 `VITE_API_BASE`，默认 `http://localhost:8080`）：`credentials: 'include'`、有 body 时带 `Content-Type`、由 `setAccessTokenProvider` 注入 `Authorization: Bearer`，错误归一化成 `ApiError{status, code, message, details}`，403 的 `details` 带 `permission` / `policy_hash`。
- 只对幂等 GET 做一次重试；`POST /ask`、导出、发布类接口**不自动重试**。
- 导出是异步任务：`POST /api/v1/exports` 拿 `job_id`，再轮询 `GET /api/v1/exports/{id}`（最多 20 次 × 800ms，超时提示「稍后到查询历史重试」），`status='succeeded'` 后用返回的 `download_url` 触发下载；不要在页面里拼对象存储地址。
- 看板/订阅的 12 个封装函数在 `packages/api/src/endpoints.ts` 末尾（看板 CRUD、重跑、订阅 CRUD、立即试跑、导出创建/查询）；`openapi.d.ts` 由 `docs/contracts/openapi.yaml` 重新生成，不要直接改生成的类型文件。
- SSE 用 `fetch` + `ReadableStream` 解析（`EventSource` 不能带 Authorization 头），提交走 `POST /api/v1/ask` 拿 `query_id`，订阅 `GET /api/v1/ask/{id}/stream`；事件类型只有 `recall`、`generate`、`guard`、`execute`、`insight`、`done` 与 `error`，`meta` / `sql` / `table` / `chart` 是事件 `payload` 字段而非事件类型；组件卸载必须 `AbortController.abort()`。
- 所有列表用游标分页；表格「加载更多」不重置已加载数据。
- 请求取消、重复提交、并发竞态（快速切换会话）必须有处理，禁止后到的旧响应覆盖新状态。

---

## 7. 状态管理

- Pinia 用 setup 语法；store 只放：会话（用户、`sub`、`org_path`）、权限点、UI 偏好（侧栏折叠、表格密度）。**列表数据、详情数据不进全局 store**。
- 服务端数据用组合式函数封装：`useQuery(fetcher)` 返回 `{data, loading, error, refresh}`，在组件内使用；避免每个页面各写一套 loading/error。
- 跨页面共享的少量状态（如当前数据源）用 URL query 表达，便于分享与刷新还原。
- 禁止在 store 里直接 `window` / `document` 操作；禁止在 store 里弹 toast。

---

## 8. 组件与代码规范

- 组件文件 `PascalCase.vue`，一个文件一个组件；页面放 `views/`，可复用放 `components/`。
- `defineProps<Props>()` / `defineEmits<Emits>()` 用类型声明，禁止运行时对象写法；`withDefaults` 给默认值。
- `v-model` 统一 `modelValue` + `update:modelValue`；复杂表单拆子组件，不写 800 行页面。
- 禁止 `v-html`，唯一例外是洞察结论的 Markdown 渲染，且必须过 `DOMPurify`。
- 样式：`<style scoped>` + 设计令牌（CSS 变量），禁止行内魔法色值；颜色、圆角、间距从 `packages/ui/tokens.css` 取。
- 图标统一用一套（原型为内联 SVG），禁止混用 emoji 当图标。
- 文案全中文，术语固定：问数、语义模型、指标口径、数据范围、权限点、看板、订阅；不要写「AI 聊天」「智能问答机器人」。
- 时间展示 `Asia/Shanghai`，格式 `YYYY-MM-DD HH:mm`；相对时间（「12 分钟前」）只用于工作台等概览场景。
- 数字：千分位、百分比保留 1 位小数、耗时用 `s` / `ms` 自动切换。

视觉基线（取自原型，不要另起一套）：

| 令牌 | 值 |
| --- | --- |
| 主色 | `#4f46e5`（强调 `#6366f1`，渐变到 `#22d3ee`） |
| 页面底色 / 卡片 | `#f4f6f8` / `#ffffff`，边框 `#e6e9ef` |
| 深色侧栏 | `#0a1120`，选中 `#1a2840` |
| 管理台侧栏 | 白底 `#ffffff`，选中 `#eef2ff` + `#1d4ed8` |
| 正文 / 次要文字 | `#0f172a` / `#64748b` |
| 圆角 / 字号 | 卡片 10px、控件 6–7px；正文 13px，辅助 11–12px |

---

## 9. 页面级约定（易踩坑处）

**对话式问数 `/chat`**

- 流水线时间线展示 6 步状态（意图、召回、生成、校验、执行、洞察），步耗时取 SSE 每帧的 `elapsed_ms` 与 `stage`，不自己估算。后端观测是 7 个 span，与这 6 步不是一一对应（`prompt_render` 并入「生成」、权限注入并入「召回/校验」、审计上报异步不展示），映射见 `docs/04-开发计划/00-总览与口径裁定.md` §3.2；改时间线必须同步改该映射表。
- SQL 面板仅 `text2sql:sql:view` 可见；无权限时按钮隐藏且接口也不返回 SQL（前端隐藏不是安全措施）。
- 结果表：列宽按内容自适应，数值右对齐，空值显示 `-`；超过 1000 行只渲染当前页，禁止一次性渲染全量。
- 图表由后端给类型与配置，前端只做渲染；不根据数据自行"猜"图表类型。
- 低置信度时展示澄清气泡（选项按钮），不要用自由文本追问替代结构化澄清。
- 点赞/纠错提交后要能撤销，且提示「已进入 Badcase 归因」，不承诺"马上变准"。
- 左栏是「最近问过的问题」（今天 / 昨天 / 更早），点击是**回看**，不是把问题填回输入框：先取 `GET /api/v1/queries/{id}` 与 `GET /api/v1/queries/{id}/card`，命中快照就按刚执行完的形态渲染（结论 + 图表 + 前 20 行 + SQL + 由 `step_ms` 还原的静态时间线），未命中只回放 SQL / 耗时 / 行数并给「按原问题重跑」。
- 回放必须打「历史回放」标记并写明「结果来自快照、前 20 行、要全量请重跑」；`policy_hash` 与当前会话不一致时同时展示两个指纹。禁止静默重跑 SQL，重跑只能由用户明确点击触发（并重新走 Guard 与权限注入）。

**数据源 `/datasources`**

- 连接信息只显示 host / 库名 / 只读账号，密码字段永远显示 `****`；不提供"查看密码"。
- Schema 同步展示 diff（新增/删除/类型变更），删除列需二次确认。

**语义模型 / 术语 / 评测**

- 发布动作必须展示 diff 摘要 + 影响指标，二次确认后调用发布接口；发布按钮受 `text2sql:semantic:publish` 控制。
- 评测结果以 EX 为主指标，同时展示与上一次的差值；不把单次高分当结论。

**模型配置 `/models`**

- Key 字段只展示 `kms://...` 引用，编辑时也只能填引用；禁止提供明文输入框。
- 灰度比例、降级链路改动要展示"当前生效版本 → 变更后版本"的对比。

**成员与权限 `/settings`**

- 纯只读页：列出成员与角色，所有操作按钮跳转认证中心（新窗口），本页不提供增删改。
- 页面需明确写出「本平台不存储密码与角色，权限由 UniAuth 统一管理」，这是产品表达的一部分。

**观测大盘 / 链路与日志**

- 只读嵌入或跳转 Grafana / Langfuse，不在前端重造看板；页面标注「审计日志不在此列」。
- 展示 trace 瀑布时，prompt 与结果集已由后端脱敏，前端不再二次展示原始内容。

**管理台**

- 数据权限策略编辑：只做表达式语法提示与格式化，**不前端求值**；「模拟」按钮调后端模拟器，展示命中策略与生成的 `row_filter`。
- 审计页只读，展示哈希链状态、outbox 积压、对账差异；不提供"删除/修改"入口。
- 用户停用、强制下线、策略变更均需二次确认并填写原因（进审计）。

**小程序**

- 只做问数、结果、看板、订阅、我的；不出现建模、数据源、评测、成员管理入口。
- 登录用 `wx.login` 换 code，交由后端换认证中心 token；前端不接触 `client_secret`。
- **令牌存放的唯一例外**：`access_token` 只在内存（`api/http.ts` 的模块变量），`refresh_token` 落 `uni.setStorage`——小程序没有 HttpOnly Cookie，这是平台能力缺口而不是可以扩大的口子。退出登录（`stores/session.ts#logout`）必须两边一起清，禁止把 `access_token` 写进任何存储。
- 问数走 SSE：H5 用 `fetch` + `ReadableStream`，小程序用 `uni.request({ enableChunked })`；解析逻辑共用 `utils/sse.ts` 的 `SseParser`，不允许各页面自己切帧。
- 结果页优先展示结论卡 + 一张图，表格折叠；图只用原生 view 拼（kpi / 柱 / 占比条），**不引第三方图表库**。分享卡片带 `query_id`，不携带 SQL 与数据。
- 首页「最近问数」与「查询历史」（`/pages/history/index`）点一条都是**回看**，不是把问题填回输入框：跳 `/pages/result/index?queryId=<public_id>&from=history&status=…&question=…`，命中快照按当时的形态渲染并打「历史回放」标记；失败/取消/超时本来没有快照，直接说明原因并给「按原问题重跑」，**不许把 404 显示成「结果已过期」**。重跑只能由用户点按钮触发（`iq.pendingQuestion` + 一次性 `iq.autoAsk` 交接），推荐问题只填输入框不自动发。
- 小程序不重算权限：`/me` 只展示后端返回的身份，按钮显隐由后端 403 反推，不写死权限码。

---

## 10. 安全与隐私（前端）

1. 不打包任何密钥、内部地址、测试账号；`.env` 只放公开配置（`VITE_AUTH_ISSUER` 等）。
2. 不把 token、`sub`、SQL 全文写进 `console.log`；生产构建移除 debug 日志。
3. 外链统一 `rel="noopener noreferrer"`；`target=_blank` 必须加。
4. 上传文件限制类型与大小，前端校验只是体验，服务端仍要校验。
5. 导出文件走短时签名 URL，不在前端拼下载地址。
6. 图表、表格的空态与错误态不得回显后端堆栈或内部表名。

---

## 11. 性能

- 路由级懒加载；ECharts 按需引入（`echarts/core` + 具体 chart），禁止整包引入。
- 组件库：Element Plus 只走按需解析（`unplugin-vue-components` 的 `ElementPlusResolver` + `unplugin-auto-import`），模板里直接写 `<el-form>`；**禁止 `app.use(ElementPlus)`、禁止 `import "element-plus/dist/index.css"`**——全量注册实测首屏从 45.0 kB 涨到 398.6 kB gzip。
- 首屏预算门禁：`pnpm --filter @insightql/console build:budget`。首屏（`index.html` 直接引用的 js+css）≤ 120 kB gzip、单 chunk ≤ 160 kB、全产物 ≤ 900 kB，超了脚本非 0 退出，先拆包再谈优化。
- 判断第三方库体积不要用 esbuild 单点测量：它对 barrel 导入不 tree-shake，会误判「按需无效」。以 `vite build` 产物为准。
- 长列表用虚拟滚动或分页；SSE 流式渲染时批量合并 DOM 更新（每 50ms 或每 20 条 flush 一次）。
- 图片走懒加载 + 固定宽高比，避免布局抖动。
- 页面切换保留滚动位置（`scrollBehavior` + `savedPosition`）。

---

## 12. 测试与质量

| 类型 | 范围 |
| --- | --- |
| 单元（Vitest） | 工具函数、权限指令、SSE 解析器、格式化函数 |
| 组件（Vitest + Vue Test Utils） | 表格空态/错误态、权限按钮显隐、表单校验 |
| E2E（Playwright） | 登录跳转 → 问数 → 结果 → 导出；403 申请权限；策略变更后 60s 内前端重新拉权限 |
| 视觉 | 关键页面与原型截图对比，允许 ±2px 偏差 |

门禁：`tsc --noEmit`、`eslint`、`vitest run` 全绿；新增页面必须有路由与权限声明，否则 CI 失败。

---

## 13. 禁止清单

1. 不存 token 到 localStorage / sessionStorage；不自建登录表单。
2. 不在前端判断角色或数据可见范围；不做"前端过滤敏感列"这种伪安全。
3. 不手写 API DTO、不硬编码后端字段名到多处（统一走生成类型）。
4. 不使用 `any`、`@ts-ignore`、`v-html`（除受控 Markdown）。
5. 不在控制台输出令牌、SQL 全文、用户身份信息。
6. 不引入第二套 UI 框架/图表库/状态库。
7. 不在页面里写死权限码字符串，统一从 `packages/auth/permissions.ts` 引用。
8. 不把小程序做成 Web 套壳，也不在移动端放建模与权限入口。
9. 不在前端重造 Grafana / Langfuse 的聚合看板。
10. 不允许"点一下没权限"的入口长期存在：无权限就不渲染，或明确标注需申请。

---

## 14. 交付前自检

- [ ] 新页面已登记路由、`meta.perm`、菜单分组，并能在无权限时正确降级。
- [ ] 请求走统一 API 层，类型来自 OpenAPI 生成，401/403 行为符合约定。
- [ ] SSE / 轮询 / 定时器在组件卸载时清理。
- [ ] 空态、加载态、错误态齐全，文案不暴露内部信息。
- [ ] 颜色、间距、字号取自设计令牌，与原型一致。
- [ ] `tsc`、`eslint`、单测通过；关键路径有 E2E。