/** 小程序用到的 DTO：全部来自 `pnpm gen:api` 生成的 OpenAPI 类型，不在前端手写字段。 */

import type { components } from "@insightql/api";

type Schemas = components["schemas"];

export type MpLoginOut = Schemas["MpLoginOut"];
export type MpCardOut = Schemas["MpCardOut"];
export type AskAccepted = Schemas["AskAccepted"];
export type QueryLogListOut = Schemas["QueryLogListOut"];
export type QueryLogDetailOut = Schemas["QueryLogDetailOut"];
export type DashboardOut = Schemas["DashboardOut"];
export type DashboardRunOut = Schemas["DashboardRunOut"];
export type SubscriptionOut = Schemas["SubscriptionOut"];
export type SubscriptionCreate = Schemas["SubscriptionCreate"];

/** SSE 帧：后端 `events.py` 的固定包装，`payload` 才是业务字段。 */
export interface AskFrame {
  seq: number;
  event: string;
  stage: string;
  elapsed_ms: number;
  payload: Record<string, unknown>;
}

/** `done` 帧的业务字段子集：结果卡直接由它派生。 */
export interface DonePayload {
  query_id: string;
  row_count: number;
  columns: string[];
  rows: string[][];
  truncated: boolean;
  chart: ChartSpec | null;
}

export interface ChartSpec {
  type: string;
  x: string | null;
  y: string | null;
  reason?: string;
}

/** 生成的 `MpCardOut.chart` 是宽松字典；渲染前收敛成 `ChartSpec`，缺字段按表格降级。 */
export function toChartSpec(raw: Record<string, unknown> | null | undefined): ChartSpec | null {
  if (!raw) {
    return null;
  }
  const type = typeof raw.type === "string" ? raw.type : "table";
  const x = typeof raw.x === "string" ? raw.x : null;
  const y = typeof raw.y === "string" ? raw.y : null;
  const reason = typeof raw.reason === "string" ? raw.reason : undefined;
  return reason ? { type, x, y, reason } : { type, x, y };
}