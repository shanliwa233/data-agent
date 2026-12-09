# InsightQL 前端

pnpm workspace：`apps/console`（问数控制台，5173）、`apps/admin`（认证管理台，5174）、`apps/mini`（小程序占位），
`packages/{api,auth,ui,charts}` 为共享包。

```bash
corepack enable
pnpm install
pnpm dev:console
pnpm typecheck
pnpm test
pnpm lint
```

登录：浏览器访问 `http://localhost:8080`（或控制台 5173 上的「企业账号登录」）→ 302 认证中心 8081 →
登录后回调 `/oauth/callback` 换令牌，refresh_token 写 HttpOnly Cookie，access_token 只回前端内存。
W1 权限点来自 `packages/auth/src/permissions.ts` 注册表常量，W2 换成 `/api/v1/authz/batch-check`。
