/**
 * 业务接口封装：路径与 DTO 全部来自 `pnpm gen:api` 生成的 OpenAPI 类型。
 * 组件不拼路径、不写字段名，字段改名时先改后端再重生成（frontend/AGENTS.md §6）。
 */

import { apiFetch } from "./index";
import type { components } from "./generated/openapi";

export type Datasource = components["schemas"]["DatasourceOut"];
export type DatasourceCreate = components["schemas"]["DatasourceCreate"];
export type ConnectionTestResult = components["schemas"]["ConnectionTestResult"];
export type SyncDiff = components["schemas"]["SyncDiff"];
export type TableMeta = components["schemas"]["TableMetaOut"];
export type DataScope = components["schemas"]["DataScopeOut"];
export type StatsOverview = components["schemas"]["StatsOverviewOut"];
export type MyPermissions = components["schemas"]["MyPermissionsOut"];
export type PermissionItem = components["schemas"]["PermissionItem"];

export function listDatasources(): Promise<Datasource[]> {
  return apiFetch<Datasource[]>("/api/v1/datasources");
}

export function createDatasource(payload: DatasourceCreate): Promise<Datasource> {
  return apiFetch<Datasource>("/api/v1/datasources", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteDatasource(id: number): Promise<void> {
  return apiFetch<void>(`/api/v1/datasources/${id}`, { method: "DELETE" });
}

export function testDatasource(id: number): Promise<ConnectionTestResult> {
  return apiFetch<ConnectionTestResult>(`/api/v1/datasources/${id}/test`, { method: "POST" });
}

export function syncDatasource(id: number): Promise<SyncDiff> {
  return apiFetch<SyncDiff>(`/api/v1/datasources/${id}/sync`, { method: "POST" });
}

export function listTables(id: number): Promise<TableMeta[]> {
  return apiFetch<TableMeta[]>(`/api/v1/datasources/${id}/tables`);
}

export function previewScope(id: number): Promise<DataScope> {
  return apiFetch<DataScope>(`/api/v1/datasources/${id}/scope`);
}

export function statsOverview(): Promise<StatsOverview> {
  return apiFetch<StatsOverview>("/api/v1/stats/overview");
}

export function myPermissions(): Promise<MyPermissions> {
  return apiFetch<MyPermissions>("/api/v1/me/permissions");
}

/* ---- 问数（W3） ---- */

export interface AskAccepted {
  query_id: string;
  stream_url: string;
}

export type QueryCell = string | number | boolean | null;

export interface QueryErrorBody {
  code: string;
  message: string;
  trace_id: string;
  details: Record<string, unknown>;
}

export interface QueryResultOut {
  query_id: string;
  status: string;
  columns: string[];
  rows: QueryCell[][];
  row_count: number;
  elapsed_ms: number;
  sql_text: string | null;
  error: QueryErrorBody | null;
}

export function askQuestion(
  question: string,
  datasourceId?: string,
): Promise<AskAccepted> {
  return apiFetch<AskAccepted>("/api/v1/ask", {
    method: "POST",
    body: JSON.stringify({ question, datasource_id: datasourceId ?? null }),
  });
}

export function submitClarify(
  queryId: string,
  answer: string,
  optionId?: string | null,
): Promise<AskAccepted> {
  return apiFetch<AskAccepted>(`/api/v1/clarify/${queryId}`, {
    method: "POST",
    body: JSON.stringify({ answer, option_id: optionId ?? null }),
  });
}

export function getQuery(queryId: string): Promise<QueryResultOut> {
  return apiFetch<QueryResultOut>(`/api/v1/queries/${queryId}`);
}