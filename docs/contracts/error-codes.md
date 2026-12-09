# 错误码契约（P0-08 冻结）

响应体固定：

```json
{ "code": "AUTH_REQUIRED", "message": "未登录或令牌缺失", "trace_id": "…", "details": {} }
```

| HTTP | code | 触发场景 | 客户端动作 |
| --- | --- | --- | --- |
| 401 | `AUTH_REQUIRED` | 未登录、令牌缺失或失效 | 清内存会话，跳登录 |
| 403 | `AUTHZ_DENIED` | 无权限点或数据范围拒绝；`details.policy_hash` 必带 | 提示无权限，不重试 |
| 409 | `SEMANTIC_VERSION_CONFLICT` | 语义模型版本与当前快照冲突 | 刷新语义版本后重提 |
| 422 | `INVALID_ARGUMENT` | 参数不合规、缺少 PKCE、请求体校验失败 | 修正请求，不自动重试 |
| 422 | `SQL_REJECTED` | SQL Guard 拒绝（非只读、DDL/DML、多语句等） | 展示拒绝原因，换问法 |
| 429 | `RATE_LIMITED` | 限流 | 退避后重试 |
| 503 | `UPSTREAM_UNAVAILABLE` | 模型或数据源不可用；`details.degraded_path` 说明降级路径 | 提示稍后重试 |

约束：

- `message` 面向用户，禁止回显堆栈、SQL 全文、内部主机名或地址。
- 未登记的错误码不得进入响应；后端 `ERROR_CODES` 与前端 `ERROR_CODES` 必须与本表一致。
- SSE 的 `error` 帧复用同一错误体作为 `payload`。
- 认证中心授权端点缺 PKCE 直接返回 400 `INVALID_ARGUMENT`，不做错误重定向。
