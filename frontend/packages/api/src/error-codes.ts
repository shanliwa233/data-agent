/**
 * 错误码契约：与 `backend/insightql/app/core/errors.py` 的 `ERROR_CODES` 保持同集。
 * 状态码用于本地判定「这个码该不该跳登录 / 该不该重试」，不做文案（文案在 `failures.ts`）。
 */
export const ERROR_CODES = {
  AUTH_REQUIRED: 401,
  AUTHZ_DENIED: 403,
  SEMANTIC_VERSION_CONFLICT: 409,
  INVALID_ARGUMENT: 422,
  SQL_REJECTED: 422,
  /** 模型把输出预算全用在推理上，正文为空（W12）。 */
  MODEL_TOKEN_EXHAUSTED: 422,
  /** 问句时段与数仓覆盖区间不相交（W12）。 */
  DATA_WINDOW_EMPTY: 422,
  /** 同比缺上一年同期基数（W12）。 */
  DATA_WINDOW_NO_BASELINE: 422,
  RATE_LIMITED: 429,
  UPSTREAM_UNAVAILABLE: 503,
} as const;

export type ErrorCode = keyof typeof ERROR_CODES;

export function isErrorCode(value: string): value is ErrorCode {
  return Object.prototype.hasOwnProperty.call(ERROR_CODES, value);
}