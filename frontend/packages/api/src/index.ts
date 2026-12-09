export { ERROR_CODES, isErrorCode } from "./error-codes";
export type { ErrorCode } from "./error-codes";

export const API_BASE: string =
  (import.meta.env.VITE_API_BASE as string | undefined) ?? "http://localhost:8080";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

type UnauthorizedHandler = () => void;

let unauthorizedHandler: UnauthorizedHandler | null = null;
let forbiddenHandler: UnauthorizedHandler | null = null;

export function onUnauthorized(handler: UnauthorizedHandler): void {
  unauthorizedHandler = handler;
}

export function onForbidden(handler: UnauthorizedHandler): void {
  forbiddenHandler = handler;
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
  const response = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    ...init,
    headers: { Accept: "application/json", ...(init.headers ?? {}) },
  });

  if (!response.ok) {
    const body = parseBody(await response.text());
    const code = typeof body["code"] === "string" ? body["code"] : "INTERNAL_ERROR";
    const message = typeof body["message"] === "string" ? body["message"] : "请求失败";
    if (response.status === 401) {
      unauthorizedHandler?.();
    }
    if (response.status === 403) {
      forbiddenHandler?.();
    }
    throw new ApiError(response.status, code, message);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}
