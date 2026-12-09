import { describe, expect, it } from "vitest";

import { ALL_PERMISSIONS } from "./permissions";

describe("permission registry", () => {
  it("registers exactly 11 unique codes", () => {
    expect(ALL_PERMISSIONS).toHaveLength(11);
    expect(new Set(ALL_PERMISSIONS).size).toBe(11);
  });

  it("uses lowercase text2sql:<resource>:<action> naming", () => {
    for (const code of ALL_PERMISSIONS) {
      expect(code).toBe(code.toLowerCase());
      expect(code.startsWith("text2sql:")).toBe(true);
      expect(code.split(":").length).toBeGreaterThanOrEqual(2);
    }
  });
});
