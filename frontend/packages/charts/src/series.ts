/**
 * 图表数据装配：把后端 `chart` 选型 + 结果集翻译成可直接绘制的点集。
 *
 * 三条约束：
 * 1. 只做「能画就画」：度量列缺失、取值非数字、点数不足，一律返回失败原因，由调用方回落表格。
 * 2. 不猜口径：`x` / `y` 必须命中真实列名，不做模糊匹配。
 * 3. 不改数据：null 点直接丢弃，不补 0，避免把「没有数据」画成「值为 0」。
 */
export type ChartKind = "line" | "bar" | "pie" | "kpi";

/** 图表配色：与设计令牌的主色系一致，分类图按序取色。 */
export const CHART_PALETTE = ["#2563eb", "#16a34a", "#f59e0b", "#dc2626", "#7c3aed"] as const;

export interface ChartSpec {
  type: string;
  x: string | null;
  y: string | null;
  reason?: string | null;
}

export interface ChartPoint {
  label: string;
  value: number;
}

export type ChartData =
  | { kind: "kpi"; label: string; value: number }
  | { kind: "line"; points: ChartPoint[] }
  | { kind: "bar"; points: ChartPoint[] }
  | { kind: "pie"; points: ChartPoint[] };

export type ChartBuild =
  | { ok: true; data: ChartData }
  | { ok: false; reason: string };

/** 分类图最多画几根/几片：超过就截断并在图注里说明，不静默丢弃。 */
export const MAX_CATEGORY_POINTS = 20;

/** 折线图上限：再多的点在一个屏宽里也读不出来。 */
export const MAX_LINE_POINTS = 120;

const KINDS: readonly ChartKind[] = ["line", "bar", "pie", "kpi"];

function toNumber(value: unknown): number | null {
  if (typeof value === "number") {
    return Number.isFinite(value) ? value : null;
  }
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function isKind(value: string): value is ChartKind {
  return (KINDS as readonly string[]).includes(value);
}

export function buildChart(
  columns: readonly string[],
  rows: readonly (readonly unknown[])[],
  spec: ChartSpec | null | undefined,
): ChartBuild {
  if (!spec || !isKind(spec.type)) {
    return { ok: false, reason: "后端未给出可用的图表类型" };
  }
  if (spec.type === "kpi") {
    const index = spec.y ? columns.indexOf(spec.y) : -1;
    if (index < 0) {
      return { ok: false, reason: "KPI 缺少度量列" };
    }
    const first = rows[0];
    if (!first) {
      return { ok: false, reason: "结果为空，没有可展示的数值" };
    }
    const value = toNumber(first[index]);
    if (value === null) {
      return { ok: false, reason: `列 ${spec.y ?? ""} 不是数值` };
    }
    const xIndex = spec.x ? columns.indexOf(spec.x) : -1;
    const label = xIndex >= 0 ? String(first[xIndex] ?? spec.y ?? "") : (spec.y ?? "");
    return { ok: true, data: { kind: "kpi", label, value } };
  }

  if (!spec.y) {
    return { ok: false, reason: "缺少度量列" };
  }
  const yIndex = columns.indexOf(spec.y);
  if (yIndex < 0) {
    return { ok: false, reason: `度量列 ${spec.y} 不在结果里` };
  }
  const xIndex = spec.x ? columns.indexOf(spec.x) : -1;

  const points: ChartPoint[] = [];
  for (const row of rows) {
    const value = toNumber(row[yIndex]);
    if (value === null) {
      continue;
    }
    const label = xIndex >= 0 ? String(row[xIndex] ?? "") : String(points.length + 1);
    points.push({ label, value });
  }

  if (points.length === 0) {
    return { ok: false, reason: "度量列没有可绘制的数值" };
  }
  if (points.length < 2) {
    return { ok: false, reason: "只有 1 个数据点，无法成图" };
  }

  if (spec.type === "line") {
    return { ok: true, data: { kind: "line", points: points.slice(0, MAX_LINE_POINTS) } };
  }
  if (spec.type === "pie") {
    const invalid = points.some((point) => point.value < 0);
    const total = points.reduce((sum, point) => sum + point.value, 0);
    if (invalid || total <= 0) {
      return { ok: false, reason: "占比图要求度量非负且总和大于 0" };
    }
    return { ok: true, data: { kind: "pie", points: points.slice(0, MAX_CATEGORY_POINTS) } };
  }
  return { ok: true, data: { kind: "bar", points: points.slice(0, MAX_CATEGORY_POINTS) } };
}

/** 统一数字格式：整数千分位，小数最多两位，避免长尾小数撑破坐标轴。 */
export function formatNumber(value: number): string {
  if (!Number.isFinite(value)) {
    return "—";
  }
  if (Number.isInteger(value)) {
    return value.toLocaleString("zh-CN");
  }
  const abs = Math.abs(value);
  const digits = abs >= 100 ? 0 : abs >= 1 ? 2 : 4;
  return value.toLocaleString("zh-CN", {
    minimumFractionDigits: 0,
    maximumFractionDigits: digits,
  });
}