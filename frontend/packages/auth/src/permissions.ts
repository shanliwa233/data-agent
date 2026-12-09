/** 11 个权限点，与认证库种子、docs/04 口径三处一致（CI 有脚本比对）。 */
export const PERMISSIONS = {
  chatAsk: "text2sql:chat:ask",
  sqlView: "text2sql:sql:view",
  queryExport: "text2sql:query:export",
  queryCancel: "text2sql:query:cancel",
  datasourceManage: "text2sql:datasource:manage",
  semanticEdit: "text2sql:semantic:edit",
  semanticPublish: "text2sql:semantic:publish",
  knowledgeManage: "text2sql:knowledge:manage",
  evalRun: "text2sql:eval:run",
  auditRead: "text2sql:audit:read",
  admin: "text2sql:admin",
} as const;

export const ALL_PERMISSIONS: readonly string[] = Object.values(PERMISSIONS);

/** 权限点刷新周期：认证中心缓存上限 60s，前端不得更慢（红线 12）。 */
export const PERMISSION_REFRESH_MS = 60_000;
