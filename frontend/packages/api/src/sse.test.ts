import { describe, expect, it } from "vitest";

import { parseSseBlock } from "./sse";

describe("SSE 帧解析", () => {
  it("解析 event/data 块并保留 seq 与 payload", () => {
    const block = [
      "event: done",
      'data: {"event":"done","stage":"done","seq":7,"elapsed_ms":320,"payload":{"row_count":2}}',
    ].join("\n");
    const frame = parseSseBlock(block);
    expect(frame).not.toBeNull();
    expect(frame?.event).toBe("done");
    expect(frame?.seq).toBe(7);
    expect(frame?.payload).toEqual({ row_count: 2 });
  });

  it("无 data 行返回 null", () => {
    expect(parseSseBlock(": keep-alive")).toBeNull();
  });

  it("data 多行拼接", () => {
    const block = ["event: guard", 'data: {"event":"guard",', 'data: "stage":"guard"}'].join("\n");
    const frame = parseSseBlock(block);
    expect(frame?.event).toBe("guard");
  });
});
