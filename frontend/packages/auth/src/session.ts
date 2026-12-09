import { defineStore } from "pinia";

import { apiFetch, myPermissions, setAccessTokenProvider } from "@insightql/api";
import type { PermissionItem } from "@insightql/api";

import { PERMISSION_REFRESH_MS } from "./permissions";

interface SessionPayload {
  access_token: string;
  token_type: string;
  expires_in: number | null;
  sub: string;
  name: string | null;
  org_path: string | null;
  scope: string | null;
}

interface SessionState {
  accessToken: string;
  sub: string;
  name: string;
  orgPath: string;
  permissions: string[];
  /** 未授予的权限点也要留着，403 时要告诉用户缺哪个。 */
  permissionChecks: PermissionItem[];
  policyHash: string;
  permissionsLoadedAt: number;
  error: string;
  /** 403 拦截器写入：展示「申请权限」抽屉用，不参与路由判定。 */
  deniedPermission: string;
}

/**
 * 会话只存内存（Pinia state）；refresh_token 由 BFF 写进 HttpOnly Cookie，
 * 前端代码永不读写 localStorage / sessionStorage（红线 6）。
 * 权限点来源只有一个：后端 `/api/v1/me/permissions`（认证中心 batch-check 代取）。
 */
export const useSessionStore = defineStore("session", {
  state: (): SessionState => ({
    accessToken: "",
    sub: "",
    name: "",
    orgPath: "",
    permissions: [],
    permissionChecks: [],
    policyHash: "",
    permissionsLoadedAt: 0,
    error: "",
    deniedPermission: "",
  }),

  getters: {
    isAuthenticated: (state): boolean => state.sub !== "",
    hasPermission:
      (state) =>
      (code: string): boolean =>
        state.permissions.includes(code),
  },

  actions: {
    async refreshSession(): Promise<boolean> {
      try {
        const payload = await apiFetch<SessionPayload>("/oauth/refresh", { method: "POST" });
        this.accessToken = payload.access_token;
        this.sub = payload.sub;
        this.name = payload.name ?? "";
        this.orgPath = payload.org_path ?? "";
        this.error = "";
        setAccessTokenProvider(() => this.accessToken);
        return await this.refreshPermissions();
      } catch {
        this.clear();
        return false;
      }
    },

    /** 拉一次全部权限点；失败视为未登录（令牌可能已被吊销），不保留旧权限。 */
    async refreshPermissions(): Promise<boolean> {
      if (!this.accessToken) {
        return false;
      }
      try {
        const payload = await myPermissions();
        this.permissionChecks = payload.permissions;
        // `allowed` 是后端冗余字段，缺失时从逐项结果推导，避免把它当唯一来源
        this.permissions =
          payload.allowed ??
          payload.permissions.filter((item) => item.allowed).map((item) => item.code);
        this.policyHash = payload.policy_hash;
        this.permissionsLoadedAt = Date.now();
        return true;
      } catch {
        this.clear();
        return false;
      }
    },

    /** 权限点缓存超过 60s 主动重拉，与认证中心 TTL 对齐（红线 12）。 */
    async ensurePermissionsFresh(): Promise<void> {
      if (!this.sub) {
        return;
      }
      if (Date.now() - this.permissionsLoadedAt > PERMISSION_REFRESH_MS) {
        await this.refreshPermissions();
      }
    },

    /** 403 之后立刻失效缓存并重拉，避免继续用过期权限渲染入口。 */
    async handleDenied(code: string): Promise<void> {
      this.deniedPermission = code;
      await this.refreshPermissions();
    },

    clear(): void {
      this.$reset();
      setAccessTokenProvider(() => "");
    },

    async logout(): Promise<void> {
      try {
        await apiFetch<void>("/oauth/logout", { method: "POST" });
      } finally {
        this.clear();
      }
    },
  },
});