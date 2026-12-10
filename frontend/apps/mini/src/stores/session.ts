/**
 * 登录态：唯一持有令牌的地方，页面只读 `session` 与调 `login*`。
 *
 * access_token 在内存（`api/http.ts`），refresh_token 在本地存储——这是小程序唯一的
 * 持久化通道，退出登录必须两边一起清（红线 6 的例外只到「存 refresh」为止）。
 */

import { reactive } from "vue";

import { clearTokens, HttpError, readRefreshToken, request, saveRefreshToken, setAccessToken } from "../api/http";
import type { MpLoginOut } from "../api/types";

export const session = reactive({
  sub: "",
  name: "",
  orgPath: "",
  ready: false,
  channel: "",
});

let restoring: Promise<boolean> | null = null;

function apply(result: MpLoginOut): void {
  setAccessToken(result.access_token);
  if (result.refresh_token) {
    saveRefreshToken(result.refresh_token);
  }
  session.sub = result.sub;
  session.name = result.name;
  session.orgPath = result.org_path;
  session.channel = result.channel;
  session.ready = true;
}

export function isLoggedIn(): boolean {
  return session.ready && session.sub !== "";
}

/** 冷启动恢复：有 refresh 就换一次；失败静默当未登录，不打断首屏。 */
export async function restoreSession(): Promise<boolean> {
  if (isLoggedIn()) {
    return true;
  }
  if (restoring) {
    return restoring;
  }
  const refreshToken = readRefreshToken();
  if (!refreshToken) {
    session.ready = true;
    return false;
  }
  restoring = (async () => {
    try {
      const result = await request<MpLoginOut>("/api/v1/mp/refresh", {
        method: "POST",
        data: { refresh_token: refreshToken },
        skipAuth: true,
        skipRetry: true,
      });
      apply(result);
      return true;
    } catch {
      clearTokens();
      session.ready = true;
      return false;
    } finally {
      restoring = null;
    }
  })();
  return restoring;
}

/** 本地 / 体验版通道：账号密码换令牌（正式版由后端 `MP_DEV_LOGIN=false` 关掉）。 */
export async function loginWithPassword(username: string, password: string): Promise<void> {
  const result = await request<MpLoginOut>("/api/v1/mp/login", {
    method: "POST",
    data: { channel: "dev", username, password },
    skipAuth: true,
    skipRetry: true,
  });
  apply(result);
}

/** 微信通道：`wx.login` 只把 code 交后端，前端不碰 appsecret（frontend/AGENTS.md §9）。 */
export async function loginWithWechat(): Promise<void> {
  const code = await new Promise<string>((resolve, reject) => {
    uni.login({
      provider: "weixin",
      success: (result) => {
        if (result.code) {
          resolve(result.code);
        } else {
          reject(new HttpError(401, "AUTH_REQUIRED", "未取得微信登录凭证"));
        }
      },
      fail: () => reject(new HttpError(401, "AUTH_REQUIRED", "微信登录被取消")),
    });
  });
  const result = await request<MpLoginOut>("/api/v1/mp/login", {
    method: "POST",
    data: { channel: "wechat", code },
    skipAuth: true,
    skipRetry: true,
  });
  apply(result);
}

export async function logout(): Promise<void> {
  clearTokens();
  session.sub = "";
  session.name = "";
  session.orgPath = "";
  session.channel = "";
}

/** 页面守卫：未登录直接跳「我的」页登录，返回 false。 */
export function ensureSession(): boolean {
  if (isLoggedIn()) {
    return true;
  }
  uni.showToast({ title: "请先登录", icon: "none" });
  uni.switchTab({ url: "/pages/me/index" });
  return false;
}