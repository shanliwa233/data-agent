export const ERROR_CODES = {
  AUTH_REQUIRED: 401,
  AUTHZ_DENIED: 403,
  SEMANTIC_VERSION_CONFLICT: 409,
  INVALID_ARGUMENT: 422,
  SQL_REJECTED: 422,
  RATE_LIMITED: 429,
  UPSTREAM_UNAVAILABLE: 503,
} as const;

export type ErrorCode = keyof typeof ERROR_CODES;

export function isErrorCode(value: string): value is ErrorCode {
  return Object.prototype.hasOwnProperty.call(ERROR_CODES, value);
}
