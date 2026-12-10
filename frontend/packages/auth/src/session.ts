import { defineStore } from "pinia";

import { apiFetch, myPermissions, setAccessTokenProvider } from "@insightql/api";
import type { PermissionItem } from "@insightql/api";

import { PERMISSION_REFRESH_MS } from "./permissions";

/**
 * 同机其他端口的绝对地址：三段服务按「问数 8080 / 认证 8081 / 小程序 8082」
 * 顺序部署，用当前页面的 host 加端口偏移推导。
 *
 * 不能写死 localhost:8081 或 5174 —— 构建产物是给服务器用的，localhost 会指回
 * 访问者自己的电脑（表现为页面去请求本机 8081，500 或拒绝连接）。
 */
export function siblingOrigin(offset: number): string {
  const { protocol, hostname, port } = window.location;
  if (!hostname) {
    return "";
  }
  const current = Number(port) || (protocol === "https:" ? 443 : 80);
  return `${protocol}//${hostname}:${current + offset}`;
}

/** 认证中心地址：只用于登出后的整页跳转，不参与任何权限判定。 */
const AUTH_CENTER_URL: string =
  (
    import.meta as ImportMeta & { env?: Record<string, string | undefined> }
  ).env?.VITE_AUTH_CONSOLE_URL ?? siblingOrigin(1);

/**
 * 浏览器登出地址。
 *
 * 平台侧 `POST /oauth/logout` 是服务端调用，只能吊销令牌、带不上浏览器 Cookie，
 * 所以认证中心的 SSO 会话还在；此时再点「企业账号登录」会被静默放行。
 * 必须先整页跳到认证中心的 end-session，由它清会话、删授权，再回跳 returnTo。
 */
export function authEndSessionUrl(returnTo: string = window.location.origin): string {
  const url = new URL("/oauth/end-session", AUTH_CENTER_URL);
  url.searchParams.set("post_logout_redirect_uri", returnTo);
  return url.toString();
}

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