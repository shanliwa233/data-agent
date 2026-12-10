import { describe, expect, it } from "vitest";

import { ERROR_CODES, isErrorCode } from "./error-codes";

describe("error codes contract", () => {
  it("freezes the P0 error codes and statuses", () => {
    expect(ERROR_CODES).toEqual({
      AUTH_REQUIRED: 401,
      AUTHZ_DENIED: 403,
      SEMANTIC_VERSION_CONFLICT: 409,
      INVALID_ARGUMENT: 422,
      SQL_REJECTED: 422,
      MODEL_TOKEN_EXHAUSTED: 422,
      DATA_WINDOW_EMPTY: 422,
      DATA_WINDOW_NO_BASELINE: 422,
      RATE_LIMITED: 429,
      UPSTREAM_UNAVAILABLE: 503,
    });
  });

  it("rejects unregistered codes", () => {
    expect(isErrorCode("AUTH_REQUIRED")).toBe(true);
    expect(isErrorCode("INTERNAL_ERROR")).toBe(false);
  });
});
