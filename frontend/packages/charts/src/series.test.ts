import { describe, expect, it } from "vitest";

import { buildChart, formatNumber, MAX_CATEGORY_POINTS } from "./series";

describe("buildChart", () => {
  it("单值结果出 KPI，标签取维度列", () => {
    const built = buildChart(["region", "gmv"], [["华东", 1280]], {
      type: "kpi",
      x: "region",
      y: "gmv",
    });
    expect(built).toEqual({ ok: true, data: { kind: "kpi", label: "华东", value: 1280 } });
  });

  it("时间列 + 度量出折线，按行序保留标签", () => {
    const built = buildChart(
      ["dt", "gmv"],
      [
        ["2026-12-01", 100],
        ["2026-12-02", 120],
      ],
      { type: "line", x: "dt", y: "gmv" },
    );
    expect(built.ok).toBe(true);
    if (built.ok && built.data.kind === "line") {
      expect(built.data.points.map((point) => point.label)).toEqual([
        "2026-12-01",
        "2026-12-02",
      ]);
    }
  });

  it("null 度量被丢弃而不是补 0", () => {
    const built = buildChart(
      ["channel", "refund_rate"],
      [
        ["直播", 1.2],
        ["短视频", null],
        ["搜索", 0.8],
      ],
      { type: "bar", x: "channel", y: "refund_rate" },
    );
    expect(built.ok).toBe(true);
    if (built.ok && built.data.kind === "bar") {
      expect(built.data.points).toHaveLength(2);
      expect(built.data.points.map((point) => point.value)).toEqual([1.2, 0.8]);
    }
  });

  it("饼图拒绝负数与零总和", () => {
    const negative = buildChart(
      ["channel", "gmv"],
      [
        ["A", -1],
        ["B", 2],
      ],
      { type: "pie", x: "channel", y: "gmv" },
    );
    expect(negative.ok).toBe(false);

    const zero = buildChart(
      ["channel", "gmv"],
      [
        ["A", 0],
        ["B", 0],
      ],
      { type: "pie", x: "channel", y: "gmv" },
    );
    expect(zero.ok).toBe(false);
  });

  it("度量列不存在或非数字时回落表格", () => {
    const missing = buildChart(["a"], [["x"]], { type: "bar", x: "a", y: null });
    expect(missing).toEqual({ ok: false, reason: "缺少度量列" });

    const absent = buildChart(["a"], [["x"]], { type: "bar", x: "a", y: "gmv" });
    expect(absent).toEqual({ ok: false, reason: "度量列 gmv 不在结果里" });

    const text = buildChart(
      ["channel", "gmv"],
      [
        ["直播", "高"],
        ["短视频", "低"],
      ],
      { type: "bar", x: "channel", y: "gmv" },
    );
    expect(text.ok).toBe(false);
  });

  it("只有 1 个数据点不成图", () => {
    const built = buildChart(["channel", "gmv"], [["直播", 10]], {
      type: "bar",
      x: "channel",
      y: "gmv",
    });
    expect(built).toEqual({ ok: false, reason: "只有 1 个数据点，无法成图" });
  });

  it("未知图表类型直接失败，不猜", () => {
    const built = buildChart(["a"], [[1]], { type: "radar", x: null, y: "a" });
    expect(built.ok).toBe(false);
  });

  it("分类图超过上限时截断", () => {
    const rows = Array.from({ length: MAX_CATEGORY_POINTS + 5 }, (_, index) => [
      `类目${index}`,
      index + 1,
    ]);
    const built = buildChart(["label", "value"], rows, {
      type: "bar",
      x: "label",
      y: "value",
    });
    expect(built.ok).toBe(true);
    if (built.ok && built.data.kind === "bar") {
      expect(built.data.points).toHaveLength(MAX_CATEGORY_POINTS);
    }
  });
});

describe("formatNumber", () => {
  it("整数千分位、小数控制位数", () => {
    expect(formatNumber(1280)).toBe("1,280");
    expect(formatNumber(1.23456)).toBe("1.23");
    expect(formatNumber(0.0012345)).toBe("0.0012");
  });
});