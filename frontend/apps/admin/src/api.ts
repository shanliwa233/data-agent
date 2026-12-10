/**
 * 认证管理台的接口层：与管理台同源、走浏览器会话（JSESSIONID），不使用 access_token。
 * 写请求带 X-XSRF-TOKEN（值来自非 HttpOnly 的 XSRF-TOKEN Cookie），不落到 localStorage。
 */

const API_BASE = import.meta.env.VITE_ADMIN_API ?? "";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, message: string, code = "") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

interface ErrorBody {
  code?: string;
  message?: string;
}

function csrfToken(): string {
  const matched = /(?:^|;\s*)XSRF-TOKEN=([^;]+)/.exec(document.cookie);
  return matched?.[1] ? decodeURIComponent(matched[1]) : "";
}

function redirectToLogin(): void {
  const target = `${window.location.pathname}${window.location.search}`;
  window.location.href = `/login?redirect=${encodeURIComponent(target)}`;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (init.body !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  if (method !== "GET") {
    headers.set("X-XSRF-TOKEN", csrfToken());
  }
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });
  if (response.status === 401) {
    redirectToLogin();
    throw new ApiError(401, "登录已过期，请重新登录");
  }
  if (!response.ok) {
    let message = `请求失败（HTTP ${response.status}）`;
    let code = "";
    try {
      const body = (await response.json()) as ErrorBody;
      message = body.message ?? message;
      code = body.code ?? "";
    } catch {
      // 非 JSON 响应（如网关错误页）沿用默认文案
    }
    throw new ApiError(response.status, message, code);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export interface Me {
  sub: string;
  login_name?: string;
  display_name?: string;
  org_path?: string;
  permissions: string[];
  admin: boolean;
  csrf_header_name?: string;
}

export interface UserRow {
  id: number;
  sub: string;
  username: string;
  display_name: string;
  email?: string;
  status: number;
  mfa_enabled: boolean;
  last_login_at?: string;
  org_name?: string;
  org_path?: string;
  role_names: string[];
  role_ids: number[];
}

export interface UserPage {
  total: number;
  items: UserRow[];
}

export interface OrgRow {
  id: number;
  parent_id?: number;
  code: string;
  name: string;
  path: string;
  level: number;
  sort: number;
  status: number;
  user_count: number;
}

export interface RoleRow {
  id: number;
  code: string;
  name: string;
  parent_id?: number;
  scope: string;
  status: number;
  permissions: string[];
  user_count: number;
}

export interface PermissionRow {
  code: string;
  name: string;
  description: string;
}

export interface UserQuery {
  keyword: string;
  status: "" | "0" | "1";
  page: number;
  size: number;
}

export function getMe(): Promise<Me> {
  return request<Me>("/api/v1/admin/me");
}

export function listUsers(query: UserQuery): Promise<UserPage> {
  const params = new URLSearchParams({
    page: String(query.page),
    size: String(query.size),
  });
  if (query.keyword.trim()) {
    params.set("keyword", query.keyword.trim());
  }
  if (query.status !== "") {
    params.set("status", query.status);
  }
  return request<UserPage>(`/api/v1/admin/users?${params.toString()}`);
}

export function setUserStatus(id: number, status: 0 | 1, reason: string): Promise<UserRow> {
  return request<UserRow>(`/api/v1/admin/users/${id}/status`, {
    method: "PATCH",
    body: JSON.stringify({ status, reason }),
  });
}

export function createUser(payload: {
  username: string;
  display_name: string;
  email: string;
  password: string;
  org_id: number;
  role_ids: number[];
}): Promise<UserRow> {
  return request<UserRow>("/api/v1/admin/users", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function setUserRoles(id: number, roleIds: number[]): Promise<UserRow> {
  return request<UserRow>(`/api/v1/admin/users/${id}/roles`, {
    method: "PUT",
    body: JSON.stringify({ role_ids: roleIds }),
  });
}

export function listOrgs(): Promise<OrgRow[]> {
  return request<OrgRow[]>("/api/v1/admin/orgs");
}

export function createOrg(payload: {
  code: string;
  name: string;
  parent_id: number | null;
  sort: number;
}): Promise<OrgRow> {
  return request<OrgRow>("/api/v1/admin/orgs", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateOrg(
  id: number,
  payload: { name?: string; sort?: number; status?: number; parent_id?: number },
): Promise<OrgRow> {
  return request<OrgRow>(`/api/v1/admin/orgs/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function listRoles(): Promise<RoleRow[]> {
  return request<RoleRow[]>("/api/v1/admin/roles");
}

export function listPermissions(): Promise<PermissionRow[]> {
  return request<PermissionRow[]>("/api/v1/admin/permissions");
}

export function createRole(payload: {
  code: string;
  name: string;
  parent_id: number | null;
  scope: string;
  permissions: string[];
}): Promise<RoleRow> {
  return request<RoleRow>("/api/v1/admin/roles", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateRole(
  id: number,
  payload: {
    name?: string;
    parent_id?: number;
    scope?: string;
    status?: number;
    permissions?: string[];
  },
): Promise<RoleRow> {
  return request<RoleRow>(`/api/v1/admin/roles/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export interface AppItem {
  id: number;
  code: string;
  name: string;
  clientId: string;
  redirectUris: string[];
  scopes: string[];
  tokenTtl: number;
  status: number;
  createdAt: string;
}

export function listApps(): Promise<AppItem[]> {
  return request<AppItem[]>("/api/v1/admin/apps");
}

export function updateApp(
  id: number,
  payload: {
    redirectUris: string[];
    scopes: string[];
    tokenTtl: number;
    status: number;
    reason: string;
  },
): Promise<AppItem> {
  return request<AppItem>(`/api/v1/admin/apps/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export type PolicyEffect = "allow" | "deny";

export interface PolicyItem {
  id: number;
  name: string;
  subjectType: string;
  subjectId: string;
  resource: string;
  effect: PolicyEffect;
  condition: string | null;
  maskColumns: string | null;
  priority: number;
  status: number;
  updatedAt: string;
}

export interface PolicyConflict {
  severity: "high" | "medium" | "low";
  rule: string;
  leftId: number;
  rightId: number;
  message: string;
}

export interface PolicySimulation {
  tables: string[];
  denyTables: string[];
  rowFilter: string;
  denyColumns: string[];
  maskColumns: Record<string, string>;
  policyHash: string;
  activePolicies: number;
}

export function listPolicies(): Promise<PolicyItem[]> {
  return request<PolicyItem[]>("/api/v1/admin/policies");
}

export function formatPolicy(condition: string): Promise<{ formatted: string }> {
  return request<{ formatted: string }>("/api/v1/admin/policies/format", {
    method: "POST",
    body: JSON.stringify({ condition }),
  });
}

export function simulatePolicy(sub: string, datasource: string): Promise<PolicySimulation> {
  return request<PolicySimulation>("/api/v1/admin/policies/simulate", {
    method: "POST",
    body: JSON.stringify({ sub, datasource }),
  });
}

export function listPolicyConflicts(): Promise<PolicyConflict[]> {
  return request<PolicyConflict[]>("/api/v1/admin/policies/conflicts");
}

// ---------------------------------------------------------------- 会话

export interface SessionRow {
  id: string;
  sub: string;
  display_name: string;
  app_name: string;
  device?: string;
  ip?: string;
  ua?: string;
  issued_at: string;
  expires_at: string;
  revoked: boolean;
  online: boolean;
}

export interface SessionPage {
  total: number;
  items: SessionRow[];
}

export interface SessionQuery {
  keyword: string;
  state: "online" | "revoked" | "all";
  page: number;
  size: number;
}

export function listSessions(query: SessionQuery): Promise<SessionPage> {
  const params = new URLSearchParams({
    state: query.state,
    page: String(query.page),
    size: String(query.size),
  });
  if (query.keyword.trim()) {
    params.set("keyword", query.keyword.trim());
  }
  return request<SessionPage>(`/api/v1/admin/sessions?${params.toString()}`);
}

/** 强制下线：服务端只把 revoked_at 置为当前时间，令牌行保留供取证。 */
export function revokeSession(id: string, reason: string): Promise<{ changed: number }> {
  return request<{ changed: number }>(`/api/v1/admin/sessions/${encodeURIComponent(id)}/revoke`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export function revokeAllSessions(reason: string): Promise<{ changed: number }> {
  return request<{ changed: number }>("/api/v1/admin/sessions/revoke-all", {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

// ---------------------------------------------------------------- 审计

export interface AuditRow {
  id: number;
  ts: string;
  subject?: string;
  app?: string;
  event: string;
  object?: string;
  result: string;
  reason?: string;
  ip?: string;
  trace_id?: string;
  hash: string;
}

export interface AuditPage {
  total: number;
  items: AuditRow[];
}

export interface AuditChain {
  ok: boolean;
  checked: number;
  newest_id: number;
  oldest_id: number;
  reason?: string;
}

export interface AuditStats {
  today_count: number;
  total: number;
  chain: AuditChain;
  write_mode: string;
  pending: number;
}

export interface AuditQuery {
  keyword: string;
  event: string;
  result: string;
  from: string;
  to: string;
  page: number;
  size: number;
}

export function listAudit(query: AuditQuery): Promise<AuditPage> {
  const params = new URLSearchParams({
    page: String(query.page),
    size: String(query.size),
  });
  if (query.keyword.trim()) {
    params.set("keyword", query.keyword.trim());
  }
  if (query.event) {
    params.set("event", query.event);
  }
  if (query.result) {
    params.set("result", query.result);
  }
  if (query.from) {
    params.set("from", query.from);
  }
  if (query.to) {
    params.set("to", query.to);
  }
  return request<AuditPage>(`/api/v1/admin/audit?${params.toString()}`);
}

export function getAuditStats(): Promise<AuditStats> {
  return request<AuditStats>("/api/v1/admin/audit/stats");
}