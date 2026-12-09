import { defineStore } from "pinia";

import { apiFetch } from "@insightql/api";

import { ALL_PERMISSIONS, PERMISSION_REFRESH_MS } from "./permissions";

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
  permissionsLoadedAt: number;
  error: string;
}

/**
 * 会话只存内存（Pinia state）；refresh_token 由 BFF 写进 HttpOnly Cookie，
 * 前端代码永不读写 localStorage / sessionStorage（红线 6）。
 */
export const useSessionStore = defineStore("session", {
  state: (): SessionState => ({
    accessToken: "",
    sub: "",
    name: "",
    orgPath: "",
    permissions: [],
    permissionsLoadedAt: 0,
    error: "",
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
        this.permissions = [...ALL_PERMISSIONS];
        this.permissionsLoadedAt = Date.now();
        this.error = "";
        return true;
      } catch {
        this.clear();
        return false;
      }
    },

    /** 权限点缓存超过 60s 主动重拉；W1 数据源为注册表常量，W2 换成 batch-check 返回值。 */
    async ensurePermissionsFresh(): Promise<void> {
      if (!this.sub) {
        return;
      }
      if (Date.now() - this.permissionsLoadedAt > PERMISSION_REFRESH_MS) {
        await this.refreshSession();
      }
    },

    clear(): void {
      this.$reset();
    },

    async logout(): Promise<void> {
      try {
        await apiFetch<void>("/oauth/logout", {
          method: "POST",
          headers: this.accessToken ? { Authorization: `Bearer ${this.accessToken}` } : {},
        });
      } finally {
        this.clear();
      }
    },
  },
});
