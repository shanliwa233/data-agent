import { ApiError } from "./failures";

export { ERROR_CODES, isErrorCode } from "./error-codes";
export type { ErrorCode } from "./error-codes";
export {
  ApiError,
  describeFailure,
  describeFailureText,
  isAbortError,
  isNetworkError,
  serverFailure,
} from "./failures";
export type { Failure } from "./failures";
export * from "./endpoints";
export * from "./sse";
export type { components, paths } from "./generated/openapi";

export const API_BASE: string =
  (import.meta.env.VITE_API_BASE as string | undefined) ?? "http://localhost:8080";

type UnauthorizedHandler = () => void;
type ForbiddenHandler = (error: ApiError) => void;

let unauthorizedHandler: UnauthorizedHandler | null = null;
let forbiddenHandler: ForbiddenHandler | null = null;
let accessTokenProvider: () => string = () => "";

export function onUnauthorized(handler: UnauthorizedHandler): void {
  unauthorizedHandler = handler;
}

export function onForbidden(handler: ForbiddenHandler): void {
  forbiddenHandler = handler;
}

/** 访问令牌只存内存：由会话 store 提供读取函数，api 层不接触存储介质（红线 6）。 */
export function setAccessTokenProvider(provider: () => string): void {
  accessTokenProvider = provider;
}

/** SSE 等非 fetch 封装通道取同一个内存令牌；不新增存储介质。 */
export function getAccessToken(): string {
  return accessTokenProvider();
}

function parseBody(text: string): Record<string, unknown> {
  try {
    const parsed: unknown = JSON.parse(text);
    return typeof parsed === "object" && parsed !== null
      ? (parsed as Record<string, unknown>)
      : {};
  } catch {
    return {};
  }
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = accessTokenProvider();
  const headers: Record<string, string> = {
    Accept: "application/json",
    ...(init.body ? { "Content-Type": "application/json" } : {}),
    ...((init.headers as Record<string, string> | undefined) ?? {}),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  const response = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    ...init,
    headers,
  });

  if (!response.ok) {
    const body = parseBody(await response.text());
    const code = typeof body["code"] === "string" ? body["code"] : "INTERNAL_ERROR";
    const message = typeof body["message"] === "string" ? body["message"] : "请求失败";
    const rawDetails = body["details"];
    const details =
      typeof rawDetails === "object" && rawDetails !== null
        ? (rawDetails as Record<string, unknown>)
        : {};
    const rawTrace = body["trace_id"];
    const traceId = typeof rawTrace === "string" ? rawTrace : null;
    const error = new ApiError(response.status, code, message, details, traceId);
    if (response.status === 401) {
      unauthorizedHandler?.();
    }
    if (response.status === 403) {
      forbiddenHandler?.(error);
    }
    throw error;
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}