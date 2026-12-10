/**
 * 小程序传输层：`uni.request` 包一层，只做三件事——拼 base、带令牌、401 时刷新一次。
 *
 * 令牌策略（红线 6 在小程序侧的唯一例外，前端 AGENTS.md §9 已定）：
 * - access_token 只放模块内存，不落任何存储，冷启动即失效；
 * - refresh_token 落 `uni.setStorageSync`（小程序没有 HttpOnly Cookie），退出即清；
 * - 刷新失败一律当未登录，跳我的页重新登录，不做静默重试。
 */

import type { MpLoginOut } from "./types";

const API_BASE: string =
  (import.meta.env.VITE_API_BASE as string | undefined) ?? "http://127.0.0.1:8080";

const REFRESH_KEY = "iq.refresh";

let accessToken: string | null = null;
let refreshing: Promise<string> | null = null;

export class HttpError extends Error {
  readonly status: number;
  readonly code: string;
  /** 后端追踪号：响应体里的 `trace_id`，反馈问题时用它定位这一次请求。 */
  readonly traceId: string | null;

  constructor(status: number, code: string, message: string, traceId: string | null = null) {
    super(message);
    this.name = "HttpError";
    this.status = status;
    this.code = code;
    this.traceId = traceId;
  }
}

export function apiBase(): string {
  return API_BASE;
}

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function hasAccessToken(): boolean {
  return accessToken !== null;
}

/** SSE 需要自己拼请求头（不经 `request`），这里给出当前内存令牌。 */
export function currentAccessToken(): string {
  return accessToken ?? "";
}

export function readRefreshToken(): string {
  const value = uni.getStorageSync(REFRESH_KEY) as unknown;
  return typeof value === "string" ? value : "";
}

export function saveRefreshToken(token: string): void {
  uni.setStorageSync(REFRESH_KEY, token);
}

export function clearTokens(): void {
  accessToken = null;
  uni.removeStorageSync(REFRESH_KEY);
}

async function refreshAccessToken(): Promise<string> {
  if (refreshing) {
    return refreshing;
  }
  const refreshToken = readRefreshToken();
  if (!refreshToken) {
    throw new HttpError(401, "AUTH_REQUIRED", "登录已过期，请重新登录");
  }
  refreshing = (async () => {
    const body = await request<MpLoginOut>("/api/v1/mp/refresh", {
      method: "POST",
      data: { refresh_token: refreshToken },
      skipAuth: true,
      skipRetry: true,
    });
    setAccessToken(body.access_token);
    saveRefreshToken(body.refresh_token);
    return body.access_token;
  })();
  try {
    return await refreshing;
  } finally {
    refreshing = null;
  }
}

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  data?: unknown;
  skipAuth?: boolean;
  skipRetry?: boolean;
  timeoutMs?: number;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const send = (token: string | null): Promise<T> =>
    new Promise<T>((resolve, reject) => {
      const header: Record<string, string> = { "content-type": "application/json" };
      if (token) {
        header.Authorization = `Bearer ${token}`;
      }
      const options2: UniApp.RequestOptions = {
        url: `${API_BASE}${path}`,
        method: options.method ?? "GET",
        header,
        timeout: options.timeoutMs ?? 30000,
        success: (response) => {
          const status = response.statusCode;
          if (status >= 200 && status < 300) {
            resolve(response.data as T);
            return;
          }
          const body = (response.data ?? {}) as {
            code?: string;
            message?: string;
            trace_id?: string;
          };
          reject(
            new HttpError(
              status,
              body.code ?? "INVALID_ARGUMENT",
              body.message ?? "请求失败",
              body.trace_id ?? null,
            ),
          );
        },
        fail: () => {
          reject(new HttpError(0, "NETWORK_ERROR", "网络不可用，请检查连接"));
        },
      };
      if (options.data !== undefined) {
        options2.data = options.data as Record<string, unknown>;
      }
      uni.request(options2);
    });

  try {
    return await send(options.skipAuth ? null : accessToken);
  } catch (error) {
    if (error instanceof HttpError && error.status === 401 && !options.skipAuth && !options.skipRetry) {
      const token = await refreshAccessToken();
      return send(token);
    }
    throw error;
  }
}