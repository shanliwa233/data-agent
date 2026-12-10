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

export type AskAccepted = components["schemas"]["AskAccepted"];

export type QueryCell = string | number | boolean | null;

/** 前端问数结果视图；/queries/{id} 后端返回 QueryLogDetailOut，复用生成类型。 */
export type QueryResultOut = components["schemas"]["QueryLogDetailOut"];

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

/* ---- 历史结果卡（与刚执行完同形，只是数据来自快照） ---- */

export type QueryCard = components["schemas"]["QueryCardOut"];

/** 命中快照就返回结论 + 图表 + 前 20 行；过期或非本人 404，调用方降级为「只看 SQL」。 */
export function getQueryCard(queryId: string): Promise<QueryCard> {
  return apiFetch<QueryCard>(`/api/v1/queries/${queryId}/card`);
}

/* ---- 反馈与归因（W8） ---- */

export type FeedbackType = "useful" | "useless" | "wrong";
export type FeedbackReason = "WRONG_METRIC" | "WRONG_TABLE" | "EMPTY" | "NO_PERM";
export type FeedbackAttribution = "semantic" | "prompt" | "model" | "knowledge";

export type FeedbackOut = components["schemas"]["FeedbackOut"];
export type FeedbackCreate = components["schemas"]["FeedbackCreate"];

/** 同提问同人只保留一条：改判覆盖，撤销走 revokeFeedback。 */
export function submitFeedback(payload: FeedbackCreate): Promise<FeedbackOut> {
  return apiFetch<FeedbackOut>("/api/v1/feedback", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listFeedback(
  /** 数字主键或 SSE 下发的 query_id（uuid），后端两种都认 */
  queryId: number | string,
): Promise<{ items: FeedbackOut[] }> {
  return apiFetch<{ items: FeedbackOut[] }>(
    `/api/v1/feedback?query_id=${encodeURIComponent(String(queryId))}`,
  );
}

export function revokeFeedback(feedbackId: number): Promise<void> {
  return apiFetch<void>(`/api/v1/feedback/${feedbackId}`, { method: "DELETE" });
}

/* ---- 历史回放（W4） ---- */

export type QueryLogItem = components["schemas"]["QueryLogItem"];
export type QueryLogDetail = components["schemas"]["QueryLogDetailOut"];

/** 历史列表的前端筛选条件，最终拼成 query 参数，不是后端响应 DTO。 */
export type QueryListFilter = {
  /** 状态多选，后端按命中任一即返回 */
  statuses?: string[];
  /** 起始日（含），YYYY-MM-DD，按上海时区切日 */
  fromDate?: string;
  /** 结束日（含），YYYY-MM-DD */
  toDate?: string;
  /** 提问人 sub；非本人需要 text2sql:audit:read */
  subject?: string;
};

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

export type DimensionType = components["schemas"]["MdlDimension"]["type"];
export type JoinType = components["schemas"]["JoinPathOut"]["join_type"];
export type TermTargetType = components["schemas"]["TermOut"]["target_type"];
export type ModelStatus = components["schemas"]["ModelVersionOut"]["status"];

export type MdlEntity = components["schemas"]["MdlEntity"];
export type MdlDimension = components["schemas"]["MdlDimension"];
export type MdlMetric = components["schemas"]["MdlMetric"];
export type MdlHierarchy = components["schemas"]["MdlHierarchy"];
export type MdlSynonym = components["schemas"]["MdlSynonym"];
export type MdlDocument = components["schemas"]["MdlDocument"];
export type MdlDiffEntry = components["schemas"]["MdlDiffEntry"];
export type MdlDiff = components["schemas"]["MdlDiff"];
export type SemanticDatasource = components["schemas"]["SemanticDatasourceOut"];
export type ModelVersion = components["schemas"]["ModelVersionOut"];
export type ModelVersionDetail = components["schemas"]["ModelVersionDetail"];
export type PublishResult = components["schemas"]["PublishResult"];
export type Metric = components["schemas"]["MetricOut"];
export type MetricCreate = components["schemas"]["MetricCreate"];
export type JoinPath = components["schemas"]["JoinPathOut"];
export type JoinPathCreate = components["schemas"]["JoinPathCreate"];
export type Term = components["schemas"]["TermOut"];
export type TermCreate = components["schemas"]["TermCreate"];
export type SampleQa = components["schemas"]["SampleQaOut"];
export type SampleQaCreate = components["schemas"]["SampleQaCreate"];
export type SampleValidation = components["schemas"]["SampleValidation"];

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
export type PromptVersionCreate = components["schemas"]["PromptVersionCreate"];
export type PromptPublishIn = components["schemas"]["PromptPublishIn"];
export type PromptPreviewIn = components["schemas"]["PromptPreviewIn"];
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

/* ---- 评测中心与发布门禁（W9） ---- */

export type EvalDataset = components["schemas"]["DatasetOut"];
export type EvalCase = components["schemas"]["CaseOut"];
export type EvalRun = components["schemas"]["RunOut"];
export type EvalRunStart = components["schemas"]["RunStartOut"];
export type EvalRunStartIn = components["schemas"]["RunStartIn"];
export type EvalReport = components["schemas"]["EvalReportOut"];
export type EvalCaseDetail = components["schemas"]["CaseDetailOut"];
export type GateIn = components["schemas"]["GateIn"];
export type GateResult = components["schemas"]["GateOut"];
export type ReleaseVersion = components["schemas"]["ReleaseVersionOut"];
export type CanaryIn = components["schemas"]["CanaryIn"];
export type RollbackIn = components["schemas"]["RollbackIn"];
export type GrayBucket = components["schemas"]["BucketOut"];

export function listEvalDatasets(): Promise<EvalDataset[]> {
  return apiFetch<EvalDataset[]>("/api/v1/eval/datasets");
}

export function listEvalCases(datasetId: number): Promise<EvalCase[]> {
  return apiFetch<EvalCase[]>(`/api/v1/eval/datasets/${datasetId}/cases`);
}

export function startEvalRun(
  datasetId: number,
  payload: EvalRunStartIn,
): Promise<EvalRunStart> {
  return apiFetch<EvalRunStart>(`/api/v1/eval/datasets/${datasetId}/runs`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listEvalRuns(datasetId?: number): Promise<EvalRun[]> {
  const query = datasetId ? `?dataset_id=${datasetId}` : "";
  return apiFetch<EvalRun[]>(`/api/v1/eval/runs${query}`);
}

export function getEvalRun(runId: number): Promise<EvalRun> {
  return apiFetch<EvalRun>(`/api/v1/eval/runs/${runId}`);
}

export function getEvalReport(runId: number): Promise<EvalReport> {
  return apiFetch<EvalReport>(`/api/v1/eval/runs/${runId}/report`);
}

export function evaluateGate(payload: GateIn): Promise<GateResult> {
  return apiFetch<GateResult>("/api/v1/eval/gate", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listReleases(code = "sql_generate"): Promise<ReleaseVersion[]> {
  return apiFetch<ReleaseVersion[]>(
    `/api/v1/admin/releases?code=${encodeURIComponent(code)}`,
  );
}

export function setCanary(
  code: string,
  payload: CanaryIn,
): Promise<ReleaseVersion> {
  return apiFetch<ReleaseVersion>(
    `/api/v1/admin/releases/${encodeURIComponent(code)}/canary`,
    { method: "PUT", body: JSON.stringify(payload) },
  );
}

export function rollbackRelease(
  code: string,
  payload: RollbackIn,
): Promise<ReleaseVersion> {
  return apiFetch<ReleaseVersion>(
    `/api/v1/admin/releases/${encodeURIComponent(code)}/rollback`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function myGrayBucket(
  code: string,
  sub: string,
  percent: number,
): Promise<GrayBucket> {
  return apiFetch<GrayBucket>(
    `/api/v1/admin/releases/${encodeURIComponent(code)}/hit?sub=${encodeURIComponent(sub)}&percent=${percent}`,
  );
}

/* ---- Badcase 待办池（W10 P2-11） ---- */

export type Badcase = components["schemas"]["BadcaseOut"];
export type BadcaseDetail = components["schemas"]["BadcaseDetailOut"];
export type BadcaseStats = components["schemas"]["BadcaseStatsOut"];
export type BadcaseStatus = NonNullable<Badcase["status"]>;

export type BadcaseFilter = {
  status?: BadcaseStatus;
  owner?: string;
  overdue?: boolean;
  keyword?: string;
};

export function listBadcases(filter: BadcaseFilter = {}): Promise<{
  items: Badcase[];
  total: number;
}> {
  const query = new URLSearchParams({ limit: "100" });
  if (filter.status) query.set("status", filter.status);
  if (filter.owner) query.set("owner", filter.owner);
  if (filter.overdue) query.set("overdue", "true");
  if (filter.keyword) query.set("keyword", filter.keyword);
  return apiFetch<{ items: Badcase[]; total: number }>(
    `/api/v1/badcases?${query.toString()}`,
  );
}

export function badcaseStats(): Promise<BadcaseStats> {
  return apiFetch<BadcaseStats>("/api/v1/badcases/stats");
}

export function getBadcase(id: number): Promise<BadcaseDetail> {
  return apiFetch<BadcaseDetail>(`/api/v1/badcases/${id}`);
}

export function assignBadcase(
  id: number,
  ownerSub: string,
  note?: string,
): Promise<Badcase> {
  return apiFetch<Badcase>(`/api/v1/badcases/${id}/assign`, {
    method: "POST",
    body: JSON.stringify({ owner_sub: ownerSub, note: note ?? null }),
  });
}

export function transitionBadcase(
  id: number,
  toStatus: BadcaseStatus,
  note?: string,
): Promise<Badcase> {
  return apiFetch<Badcase>(`/api/v1/badcases/${id}/transition`, {
    method: "POST",
    body: JSON.stringify({ to_status: toStatus, note: note ?? null }),
  });
}

/* ---- 看板与订阅（W10 P2-12 / P2-14） ---- */

export type DashboardItem = components["schemas"]["DashboardOut"];
export type DashboardRun = components["schemas"]["DashboardRunOut"];
export type DashboardSubscription = components["schemas"]["SubscriptionOut"];
export type SubscriptionDispatch = components["schemas"]["SubscriptionDispatchOut"];

export function listDashboards(): Promise<DashboardItem[]> {
  return apiFetch<DashboardItem[]>("/api/v1/dashboards");
}

export function getDashboard(id: number): Promise<DashboardItem> {
  return apiFetch<DashboardItem>(`/api/v1/dashboards/${id}`);
}

export function createDashboard(payload: {
  /** 数字主键或 SSE 下发的 query_id（uuid），后端两种都认 */
  query_id: number | string;
  name: string;
  visibility?: "private" | "org" | "public";
  chart_type?: string;
  chart_config?: Record<string, unknown>;
}): Promise<DashboardItem> {
  return apiFetch<DashboardItem>("/api/v1/dashboards", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateDashboard(
  id: number,
  payload: {
    name?: string;
    visibility?: "private" | "org" | "public";
    chart_type?: string;
    chart_config?: Record<string, unknown>;
  },
): Promise<DashboardItem> {
  return apiFetch<DashboardItem>(`/api/v1/dashboards/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteDashboard(id: number): Promise<void> {
  return apiFetch<void>(`/api/v1/dashboards/${id}`, { method: "DELETE" });
}

export function runDashboard(id: number): Promise<DashboardRun> {
  return apiFetch<DashboardRun>(`/api/v1/dashboards/${id}/run`, { method: "POST" });
}

export function listSubscriptions(
  dashboardId: number,
): Promise<DashboardSubscription[]> {
  return apiFetch<DashboardSubscription[]>(
    `/api/v1/dashboards/${dashboardId}/subscriptions`,
  );
}

export function createSubscription(
  dashboardId: number,
  payload: {
    channel: "feishu" | "wecom" | "email" | "miniapp";
    target: string;
    cron: string;
    enabled?: boolean;
  },
): Promise<DashboardSubscription> {
  return apiFetch<DashboardSubscription>(
    `/api/v1/dashboards/${dashboardId}/subscriptions`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function updateSubscription(
  id: number,
  payload: { target?: string; cron?: string; enabled?: boolean },
): Promise<DashboardSubscription> {
  return apiFetch<DashboardSubscription>(`/api/v1/subscriptions/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteSubscription(id: number): Promise<void> {
  return apiFetch<void>(`/api/v1/subscriptions/${id}`, { method: "DELETE" });
}

export function sendSubscriptionNow(id: number): Promise<SubscriptionDispatch> {
  return apiFetch<SubscriptionDispatch>(`/api/v1/subscriptions/${id}/send`, {
    method: "POST",
  });
}

/* ---- 导出（W10 P2-13） ---- */

export type ExportJob = components["schemas"]["ExportOut"];

export function createExport(payload: {
  query_id: number;
  format: "csv" | "xlsx";
  row_limit?: number;
}): Promise<ExportJob> {
  return apiFetch<ExportJob>("/api/v1/exports", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listExports(): Promise<ExportJob[]> {
  return apiFetch<ExportJob[]>("/api/v1/exports");
}

export function getExport(id: number): Promise<ExportJob> {
  return apiFetch<ExportJob>(`/api/v1/exports/${id}`);
}

/* ---- 观测与链路（W11 P2-25） ---- */

export type ObservabilityConfig = components["schemas"]["ObservabilityConfigOut"];
export type TraceDetail = components["schemas"]["TraceOut"];
export type TraceSpan = components["schemas"]["SpanOut"];
export type TraceQuery = components["schemas"]["TraceQueryOut"];
export type ReconcileReport = components["schemas"]["ReconcileReportOut"];

export function observabilityConfig(): Promise<ObservabilityConfig> {
  return apiFetch<ObservabilityConfig>("/api/v1/observability/config");
}

/** 链路页默认列表：最近有 trace 的问数，用户点一条即可，不用记任何 id。 */
export function observabilityQueries(limit = 20): Promise<{ items: TraceQuery[] }> {
  return apiFetch<{ items: TraceQuery[] }>(
    `/api/v1/observability/queries?limit=${limit}`,
  );
}

/** 后端同时接受 trace_id、query_id（uuid.hex）与 query 主键（数字）。 */
export function observabilityTrace(ref: string): Promise<TraceDetail> {
  return apiFetch<TraceDetail>(`/api/v1/observability/trace/${encodeURIComponent(ref)}`);
}

export function reconcileReports(limit = 14): Promise<ReconcileReport[]> {
  return apiFetch<ReconcileReport[]>(`/api/v1/audit/reconcile/reports?limit=${limit}`);
}
