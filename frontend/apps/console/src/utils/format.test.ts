import { describe, expect, it } from "vitest";

import {
  formatCount,
  formatDateTime,
  formatDuration,
  formatPercent,
  formatRelative,
  statusLabel,
} from "./format";

describe("formatDuration", () => {
  it("1s 以下用毫秒", () => {
    expect(formatDuration(820)).toBe("820 ms");
    expect(formatDuration(0)).toBe("0 ms");
  });

  it("1s 以上用秒并保留一位", () => {
    expect(formatDuration(2476)).toBe("2.5 s");
    expect(formatDuration(30000)).toBe("30.0 s");
  });

  it("空值显示破折号", () => {
    expect(formatDuration(null)).toBe("—");
    expect(formatDuration(undefined)).toBe("—");
  });
});

describe("formatPercent", () => {
  it("0–1 小数转百分数", () => {
    expect(formatPercent(0.6923)).toBe("69.2%");
    expect(formatPercent(1)).toBe("100.0%");
  });

  it("空值显示破折号", () => {
    expect(formatPercent(null)).toBe("—");
  });
});

describe("formatCount", () => {
  it("千分位", () => {
    expect(formatCount(587534)).toBe("587,534");
    expect(formatCount(0)).toBe("0");
  });
});

describe("formatDateTime", () => {
  it("固定 Asia/Shanghai 且补零", () => {
    expect(formatDateTime("2026-12-09T07:34:27Z")).toBe("2026-12-09 15:34");
  });

  it("非法值回退破折号", () => {
    expect(formatDateTime("not-a-date")).toBe("—");
    expect(formatDateTime(null)).toBe("—");
  });
});

describe("formatRelative", () => {
  it("一分钟内显示刚刚", () => {
    expect(formatRelative(new Date().toISOString())).toBe("刚刚");
  });
});

describe("statusLabel", () => {
  it("已知状态中文", () => {
    expect(statusLabel("denied")).toBe("权限拒绝");
    expect(statusLabel("timeout")).toBe("超时");
  });

  it("未知状态原样返回", () => {
    expect(statusLabel("cancelled")).toBe("cancelled");
  });
});