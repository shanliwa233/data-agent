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

/* ---- 反馈与归因（W8） ---- */

export type FeedbackType = "useful" | "useless" | "wrong";
export type FeedbackReason = "WRONG_METRIC" | "WRONG_TABLE" | "EMPTY" | "NO_PERM";
export type FeedbackAttribution = "semantic" | "prompt" | "model" | "knowledge";

export interface FeedbackOut {
  id: number;
  query_id: number;
  type: FeedbackType;
  reason_code: FeedbackReason | null;
  comment: string | null;
  attributed_to: FeedbackAttribution | null;
  attribution_rule: string;
  created_at: string;
}

export interface FeedbackCreate {
  query_id: number;
  type: FeedbackType;
  reason_code?: FeedbackReason | null;
  comment?: string | null;
}

/** 同提问同人只保留一条：改判覆盖，撤销走 revokeFeedback。 */
export function submitFeedback(payload: FeedbackCreate): Promise<FeedbackOut> {
  return apiFetch<FeedbackOut>("/api/v1/feedback", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listFeedback(queryId: number): Promise<{ items: FeedbackOut[] }> {
  return apiFetch<{ items: FeedbackOut[] }>(`/api/v1/feedback?query_id=${queryId}`);
}

export function revokeFeedback(feedbackId: number): Promise<void> {
  return apiFetch<void>(`/api/v1/feedback/${feedbackId}`, { method: "DELETE" });
}

/* ---- 历史回放（W4） ---- */

export interface QueryLogItem {
  query_id: number;
  question: string;
  status: string;
  error_code: string | null;
  row_count: number | null;
  elapsed_ms: number | null;
  sql_fingerprint: string | null;
  policy_hash: string | null;
  model_code: string | null;
  created_at: string;
}

export interface QueryLogDetail extends QueryResultOut {
  question: string;
  sql_fingerprint: string | null;
  policy_hash: string | null;
  tokens_in: number | null;
  tokens_out: number | null;
  cost: number | null;
  model_code: string | null;
  step_ms: Record<string, number>;
}

export interface QueryListFilter {
  /** 状态多选，后端按命中任一即返回 */
  statuses?: string[];
  /** 起始日（含），YYYY-MM-DD，按上海时区切日 */
  fromDate?: string;
  /** 结束日（含），YYYY-MM-DD */
  toDate?: string;
  /** 提问人 sub；非本人需要 text2sql:audit:read */
  subject?: string;
}

export function listQueries(
  limit = 20,
  beforeId?: number,
  filter: QueryListFilter = {},
): Promise<{ items: QueryLogItem[] }> {
  const query = new URLSearchParams({ limit: String(limit) });
  if (beforeId !== undefined) {
    query.set("before_id", String(beforeId));
  }
  if (filter.statuses && filter.statuses.length > 0) {
    query.set("status", filter.statuses.join(","));
  }
  if (filter.fromDate) {
    query.set("from_date", filter.fromDate);
  }
  if (filter.toDate) {
    query.set("to_date", filter.toDate);
  }
  if (filter.subject) {
    query.set("subject", filter.subject);
  }
  return apiFetch<{ items: QueryLogItem[] }>(`/api/v1/queries?${query.toString()}`);
}

export function getQueryDetail(queryId: string): Promise<QueryLogDetail> {
  return apiFetch<QueryLogDetail>(`/api/v1/queries/${queryId}`);
}

/* ---- 语义层与知识库（W5） ---- */

export type DimensionType = "categorical" | "time" | "number";
export type JoinType = "left" | "inner";
export type TermTargetType = "metric" | "column" | "table";
export type ModelStatus = "draft" | "published" | "archived";

export interface MdlEntity {
  name: string;
  table: string;
  primary_key: string;
}

export interface MdlDimension {
  name: string;
  column: string;
  type: DimensionType;
}

export interface MdlMetric {
  code: string;
  name: string;
  definition: string;
  expr: string;
  depends_tables: string[];
  unit?: string | null;
}

export interface MdlHierarchy {
  name: string;
  levels: string[];
}

export interface MdlSynonym {
  word: string;
  target: string;
}

export interface MdlDocument {
  entities: MdlEntity[];
  dimensions: MdlDimension[];
  metrics: MdlMetric[];
  hierarchies: MdlHierarchy[];
  synonyms: MdlSynonym[];
}

export interface MdlDiffEntry {
  kind: "added" | "removed" | "changed";
  key: string;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  fields: string[];
}

export interface MdlDiff {
  entities: MdlDiffEntry[];
  dimensions: MdlDiffEntry[];
  metrics: MdlDiffEntry[];
  hierarchies: MdlDiffEntry[];
  synonyms: MdlDiffEntry[];
}

export interface SemanticDatasource {
  id: number;
  code: string;
  name: string;
}

export interface ModelVersion {
  id: number;
  datasource_id: number;
  datasource_code: string | null;
  version: number;
  status: ModelStatus;
  changelog: string | null;
  published_by: string | null;
  published_at: string | null;
  created_at: string;
  metric_count: number;
  join_path_count: number;
}

export interface ModelVersionDetail extends ModelVersion {
  mdl: MdlDocument;
  diff: MdlDiff | null;
}

export interface PublishResult {
  version: ModelVersion;
  diff: MdlDiff;
  changed_metrics: string[];
  rolled_back: boolean;
}

export interface Metric {
  id: number;
  semantic_model_id: number;
  code: string;
  name: string;
  definition: string;
  expr: string;
  depends_tables: string[];
  unit: string | null;
  status: number;
}

export interface MetricCreate {
  datasource_id: number;
  code: string;
  name: string;
  definition: string;
  expr: string;
  depends_tables: string[];
  unit?: string | null;
}

export interface JoinPath {
  id: number;
  semantic_model_id: number;
  left_table: string;
  left_column: string;
  right_table: string;
  right_column: string;
  join_type: JoinType;
  priority: number;
  note: string | null;
}

export interface JoinPathCreate {
  datasource_id: number;
  left_table: string;
  left_column: string;
  right_table: string;
  right_column: string;
  join_type?: JoinType;
  priority?: number;
  note?: string | null;
}

export interface Term {
  id: number;
  datasource_id: number;
  word: string;
  synonyms: string[];
  target_type: TermTargetType;
  target_ref: string;
  status: number;
}

export interface TermCreate {
  datasource_id: number;
  word: string;
  synonyms: string[];
  target_type: TermTargetType;
  target_ref: string;
  status?: number;
}

export interface SampleQa {
  id: number;
  datasource_id: number;
  question: string;
  sql_text: string;
  tables: string[];
  difficulty: number;
  source: string;
  enabled: boolean;
  created_by: string | null;
  created_at: string;
}

export interface SampleQaCreate {
  datasource_id: number;
  question: string;
  sql_text: string;
  tables?: string[];
  difficulty?: number;
  source?: "manual" | "feedback";
}

export interface SampleValidation {
  ok: boolean;
  errors: string[];
  tables: string[];
}

export function listSemanticDatasources(): Promise<SemanticDatasource[]> {
  return apiFetch<SemanticDatasource[]>("/api/v1/semantic/datasources");
}

export function listKnowledgeDatasources(): Promise<SemanticDatasource[]> {
  return apiFetch<SemanticDatasource[]>("/api/v1/knowledge/datasources");
}

export function listSemanticModels(datasourceId: number): Promise<ModelVersion[]> {
  return apiFetch<ModelVersion[]>(`/api/v1/semantic/models?datasource_id=${datasourceId}`);
}

export function getSemanticModel(modelId: number): Promise<ModelVersionDetail> {
  return apiFetch<ModelVersionDetail>(`/api/v1/semantic/models/${modelId}`);
}

export function createSemanticDraft(
  datasourceId: number,
  changelog?: string,
): Promise<ModelVersionDetail> {
  return apiFetch<ModelVersionDetail>("/api/v1/semantic/models", {
    method: "POST",
    body: JSON.stringify({ datasource_id: datasourceId, changelog: changelog ?? null }),
  });
}

export function updateSemanticDraft(
  modelId: number,
  mdl: MdlDocument,
  expectedVersion?: number,
): Promise<ModelVersionDetail> {
  return apiFetch<ModelVersionDetail>(`/api/v1/semantic/models/${modelId}`, {
    method: "PUT",
    body: JSON.stringify({ mdl, expected_version: expectedVersion ?? null }),
  });
}

export function publishSemanticModel(
  modelId: number,
  changelog: string,
  expectedVersion?: number,
): Promise<PublishResult> {
  return apiFetch<PublishResult>(`/api/v1/semantic/models/${modelId}/publish`, {
    method: "POST",
    body: JSON.stringify({ changelog, expected_version: expectedVersion ?? null }),
  });
}

export function rollbackSemanticModel(
  modelId: number,
  changelog: string,
): Promise<PublishResult> {
  return apiFetch<PublishResult>(`/api/v1/semantic/models/${modelId}/rollback`, {
    method: "POST",
    body: JSON.stringify({ changelog }),
  });
}

export function deleteSemanticDraft(modelId: number): Promise<void> {
  return apiFetch<void>(`/api/v1/semantic/models/${modelId}`, { method: "DELETE" });
}

export function listMetrics(datasourceId: number, modelId?: number): Promise<Metric[]> {
  const query = new URLSearchParams({ datasource_id: String(datasourceId) });
  if (modelId !== undefined) {
    query.set("model_id", String(modelId));
  }
  return apiFetch<Metric[]>(`/api/v1/semantic/metrics?${query.toString()}`);
}

export function createMetric(payload: MetricCreate): Promise<Metric> {
  return apiFetch<Metric>("/api/v1/semantic/metrics", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateMetric(
  datasourceId: number,
  code: string,
  payload: MetricCreate,
): Promise<Metric> {
  return apiFetch<Metric>(`/api/v1/semantic/metrics/${code}?datasource_id=${datasourceId}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function deleteMetric(datasourceId: number, code: string): Promise<void> {
  return apiFetch<void>(`/api/v1/semantic/metrics/${code}?datasource_id=${datasourceId}`, {
    method: "DELETE",
  });
}

export function listJoinPaths(datasourceId: number, modelId?: number): Promise<JoinPath[]> {
  const query = new URLSearchParams({ datasource_id: String(datasourceId) });
  if (modelId !== undefined) {
    query.set("model_id", String(modelId));
  }
  return apiFetch<JoinPath[]>(`/api/v1/semantic/join-paths?${query.toString()}`);
}

export function createJoinPath(payload: JoinPathCreate): Promise<JoinPath> {
  return apiFetch<JoinPath>("/api/v1/semantic/join-paths", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteJoinPath(datasourceId: number, pathId: number): Promise<void> {
  return apiFetch<void>(
    `/api/v1/semantic/join-paths/${pathId}?datasource_id=${datasourceId}`,
    { method: "DELETE" },
  );
}

export function listTerms(datasourceId: number, keyword?: string): Promise<Term[]> {
  const query = new URLSearchParams({ datasource_id: String(datasourceId) });
  if (keyword) {
    query.set("keyword", keyword);
  }
  return apiFetch<Term[]>(`/api/v1/knowledge/terms?${query.toString()}`);
}

export function saveTerm(payload: TermCreate): Promise<Term> {
  return apiFetch<Term>("/api/v1/knowledge/terms", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function deleteTerm(datasourceId: number, word: string): Promise<void> {
  return apiFetch<void>(
    `/api/v1/knowledge/terms/${encodeURIComponent(word)}?datasource_id=${datasourceId}`,
    { method: "DELETE" },
  );
}

export function listSamples(
  datasourceId: number,
  table?: string,
): Promise<SampleQa[]> {
  const query = new URLSearchParams({ datasource_id: String(datasourceId) });
  if (table) {
    query.set("table", table);
  }
  return apiFetch<SampleQa[]>(`/api/v1/knowledge/samples?${query.toString()}`);
}

export function validateSample(payload: SampleQaCreate): Promise<SampleValidation> {
  return apiFetch<SampleValidation>("/api/v1/knowledge/samples/validate", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function createSample(payload: SampleQaCreate): Promise<SampleQa> {
  return apiFetch<SampleQa>("/api/v1/knowledge/samples", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
/* ---- 提示词与模型配置（P1 W6） ---- */

export type PromptTemplate = components["schemas"]["PromptTemplateOut"];
export type PromptVersion = components["schemas"]["PromptVersionOut"];
export type PromptVersionCreate = { content: string };
export type PromptPublishIn = components["schemas"]["PromptPublishIn"];
export type PromptPreviewIn = {
  code: string;
  content: string;
  variables?: Record<string, string>;
};
export type PromptPreviewOut = components["schemas"]["PromptPreviewOut"];

export type ModelConfigItem = components["schemas"]["ModelOut"];
export type ModelList = components["schemas"]["ModelListOut"];
export type ModelUpdateIn = components["schemas"]["ModelUpdateIn"];
export type ModelHealth = components["schemas"]["ModelHealthOut"];
export type RecallIndex = components["schemas"]["RecallIndexOut"];

export function listPromptTemplates(): Promise<PromptTemplate[]> {
  return apiFetch<PromptTemplate[]>("/api/v1/prompts/templates");
}

export function listPromptVersions(code: string): Promise<PromptVersion[]> {
  return apiFetch<PromptVersion[]>(
    `/api/v1/prompts/templates/${encodeURIComponent(code)}/versions`,
  );
}

export function createPromptVersion(
  code: string,
  payload: PromptVersionCreate,
): Promise<PromptVersion> {
  return apiFetch<PromptVersion>(
    `/api/v1/prompts/templates/${encodeURIComponent(code)}/versions`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function publishPromptVersion(
  versionId: number,
  payload: PromptPublishIn,
): Promise<PromptVersion> {
  return apiFetch<PromptVersion>(`/api/v1/prompts/versions/${versionId}/publish`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function previewPrompt(payload: PromptPreviewIn): Promise<PromptPreviewOut> {
  return apiFetch<PromptPreviewOut>("/api/v1/prompts/preview", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listModels(): Promise<ModelList> {
  return apiFetch<ModelList>("/api/v1/models");
}

export function updateModel(code: string, payload: ModelUpdateIn): Promise<ModelConfigItem> {
  return apiFetch<ModelConfigItem>(`/api/v1/models/${encodeURIComponent(code)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function modelHealth(code: string): Promise<ModelHealth> {
  return apiFetch<ModelHealth>(`/api/v1/models/${encodeURIComponent(code)}/health`);
}

export function recallStatus(datasource = "live_dw"): Promise<RecallIndex | null> {
  return apiFetch<RecallIndex | null>(
    `/api/v1/recall/status?datasource=${encodeURIComponent(datasource)}`,
  );
}

export function rebuildRecallIndex(datasource = "live_dw"): Promise<RecallIndex> {
  return apiFetch<RecallIndex>("/api/v1/recall/rebuild", {
    method: "POST",
    body: JSON.stringify({ datasource }),
  });
}
