# P0-08 契约冻结记录

- 版本：`v0.1.0-draft`（W1 冻结草案）
- 日期：2026-12-09
- 范围：平台 BFF、认证中心 OIDC、授权/数据范围契约、SSE 帧、统一错误体
- 状态：草案已冻结，W2 用契约测试验证后升级为 `v1.0.0`

## 评审结论

| 编号 | 决策 | 依据 |
| --- | --- | --- |
| D-01 | 浏览器只访问平台 BFF；登录由 BFF `/oauth/login` 生成 PKCE/state/nonce 后 302 到认证中心 | docs/03 §4.1、根 AGENTS.md §3 |
| D-02 | SSE 单帧固定 `{event, stage, elapsed_ms, payload}`；事件 `recall/generate/guard/execute/insight/done`，失败 `error`；`done` 前不返回完整结果集 | docs/02 §2.2、docs/04 P0-19 |
| D-03 | 错误体固定 `{code, message, trace_id, details}`；`message` 不回显堆栈、SQL 全文、内部地址 | docs/03 §4.4、根 AGENTS.md §4.4 |
| D-04 | 认证中心 `authorize/token/introspect/userinfo/logout/JWKS` 路径与参数冻结；授权码 + PKCE S256，refresh 轮换 | docs/03 §4.1 |
| D-05 | `authz/batch-check`、`data-scope`、`audit/events`、`webhooks` 只冻结路径与字段，W2 实现求值 | docs/03 §4.1、§4.2 |
| D-06 | 时间统一 ISO 8601 带时区，存储 UTC；金额 `DECIMAL`，禁止 `float` | 根 AGENTS.md §4.5 |

## 产物

- `openapi.yaml`：BFF + 认证中心 + 授权/数据范围/审计接口草案
- `sse-events.schema.json`：七类 SSE 帧的 JSON Schema
- `error-codes.md`：七个错误码与 HTTP 状态映射
- 前端常量：`frontend/packages/api/src/error-codes.ts`

## 遗留与后续

1. BFF 的 `/oauth/login`、`/oauth/callback`、`/oauth/refresh`、`/oauth/logout` 尚未回写 docs/03 §4.1，W2 前补文档，避免两套契约。
2. SSE 断线续传只承诺已落库的 stage 摘要，`Last-Event-ID` 的具体重放边界留给 W3 流水线实现时补。
3. `AUTHZ_DENIED` 的 `details.policy_hash` 已冻结；其他 `details` 字段不冻结，客户端不得依赖。
4. 契约测试在 W2 接入：两服务用同一份 OpenAPI/JSON Schema 校验，不手改生成类型。

## 签字

| 角色 | 职责 | 状态 |
| --- | --- | --- |
| AR | 架构与跨服务边界 | 待 W1 验收会签字 |
| PY-B | 平台 BFF / 认证中心接口 | 待 W1 验收会签字 |
| FE-A | 前端契约消费 | 待 W1 验收会签字 |
| JV-B | 认证中心实现 | 待 W1 验收会签字 |
