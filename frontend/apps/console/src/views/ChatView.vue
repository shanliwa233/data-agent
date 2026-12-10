<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from "vue";
import { RouterLink } from "vue-router";

import {
  askQuestion,
  createDashboard,
  describeFailure,
  describeFailureText,
  getQuery,
  getQueryCard,
  getQueryDetail,
  isAbortError,
  listFeedback,
  listQueries,
  revokeFeedback,
  serverFailure,
  streamAsk,
  submitClarify,
  submitFeedback,
} from "@insightql/api";
import type {
  Failure,
  FeedbackAttribution,
  FeedbackOut,
  FeedbackReason,
  QueryCell,
  QueryCard,
  QueryLogDetail,
  QueryLogItem,
  SseFrame,
} from "@insightql/api";
import { PERMISSIONS, useSessionStore } from "@insightql/auth";
import { buildChart, QChart } from "@insightql/charts";
import type { ChartData, ChartSpec } from "@insightql/charts";
import { QErrorState, QTable } from "@insightql/ui";
import type { TableColumn } from "@insightql/ui";

import NavIcon from "../components/NavIcon.vue";

type StepStatus = "pending" | "active" | "done" | "error";

interface Step {
  key: string;
  label: string;
  status: StepStatus;
  durationMs?: number;
}

interface ClarifyState {
  question: string;
  options: string[];
  missing: string[];
  round: number;
}

interface RecallState {
  tables: string[];
  terms: string[];
  metrics: string[];
  examples: number;
  values: number;
  confidence: number | null;
}

interface ResultState {
  columns: string[];
  rows: QueryCell[][];
  rowCount: number;
  truncated: boolean;
  sqlText: string | null;
  bullets: string[];
  chart: ChartSpec | null;
  chartData: ChartData | null;
  chartReason: string;
  /** 0 行结果的可读解释；空表不该让用户自己猜原因 */
  emptyHint: string | null;
}

interface SqlToken {
  cls: "" | "k" | "k2" | "s" | "c";
  text: string;
}

interface ReplayState {
  /** 快照记录时间（上海时区，后端已格式化） */
  createdAt: string;
  /** 当时记录的策略指纹 */
  policyHash: string | null;
  /** 当前会话策略指纹与记录不一致：结果不能当成「现在也能看到」 */
  policyChanged: boolean;
  /** 快照过期或缺失：只回放 SQL 与耗时，数据要重跑 */
  cardMissing: boolean;
  /** 记录里的结果行数（快照只有前 20 行，总数仍然可查） */
  totalRows: number;
}

const session = useSessionStore();

const question = ref("");
const askedQuestion = ref("");
const questionInput = ref<HTMLTextAreaElement | null>(null);
const streamEl = ref<HTMLElement | null>(null);
const busy = ref(false);
const queryId = ref<string | null>(null);
const lastSeq = ref(0);
const clarifyText = ref("");
const page = ref(1);
const lowConfidence = ref(false);
const applyOpen = ref(false);
const applyReason = ref("");
const applySubmitted = ref(false);
const applyPolicyHash = ref<string | null>(null);
const feedback = ref<FeedbackOut | null>(null);
const feedbackOpen = ref(false);
const feedbackReason = ref<FeedbackReason | null>(null);
const feedbackComment = ref("");
const feedbackBusy = ref(false);
const feedbackError = ref("");
const history = ref<QueryLogItem[]>([]);
/** 回放态：结果来自快照而不是本次实时执行，页面要明确标出来。 */
const replay = ref<ReplayState | null>(null);
const replayBusy = ref(false);
/** 快照缺失时 SQL 仍要能看：单独存一份，不挂在不存在的 result 上。 */
const replaySql = ref<string | null>(null);
const recall = ref<RecallState | null>(null);
const modelCode = ref<string | null>(null);
const elapsedMs = ref<number | null>(null);
const sqlCopied = ref(false);
/** 结果卡视图：图表能画出来就给图表，画不出来退回表格；切换不重跑查询。 */
const view = ref<"chart" | "table">("table");
const boardUrl = ref<string | null>(null);
const boardError = ref("");
const boardBusy = ref(false);
let abortController: AbortController | null = null;
let pendingBullets: string[] = [];
let pendingChart: ChartSpec | null = null;
let startedAt = 0;

const steps = ref<Step[]>([
  { key: "intent", label: "意图识别", status: "pending" },
  { key: "recall", label: "上下文召回", status: "pending" },
  { key: "generate", label: "SQL 生成", status: "pending" },
  { key: "guard", label: "AST 校验", status: "pending" },
  { key: "execute", label: "数据执行", status: "pending" },
  { key: "insight", label: "结果洞察", status: "pending" },
]);

const clarify = ref<ClarifyState | null>(null);
const result = ref<ResultState | null>(null);
const error = ref<Failure | null>(null);

const PAGE_SIZE = 10;

/** SQL 面板只按 `text2sql:sql:view` 权限点渲染；判定来源是后端下发的权限点。 */
const canViewSql = computed(() => session.hasPermission(PERMISSIONS.sqlView));

const columns = computed<TableColumn[]>(() => {
  const names = result.value?.columns ?? [];
  const first = result.value?.rows[0] ?? [];
  return names.map((column, index) => ({
    key: column,
    label: column,
    align: typeof first[index] === "number" ? "right" : "left",
  }));
});

const pageRows = computed<Record<string, unknown>[]>(() => {
  if (!result.value) {
    return [];
  }
  const start = (page.value - 1) * PAGE_SIZE;
  return result.value.rows.slice(start, start + PAGE_SIZE).map((row) => {
    const record: Record<string, unknown> = {};
    result.value?.columns.forEach((column, index) => {
      record[column] = formatCell(row[index] ?? null);
    });
    return record;
  });
});

/** 数值加千分位，跟原型的金额展示对齐；不改值，只改显示。 */
function formatCell(value: QueryCell): unknown {
  if (typeof value === "number") {
    return value.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
  }
  return value;
}

/** 同比/环比这类增减列在原型里是绿涨红跌的小 tag，这里按列名识别，不改原始数值。 */
function isDeltaColumn(key: string): boolean {
  return /同比|环比|增长率|增速|增幅|变化率/.test(key);
}

function deltaNumber(value: unknown): number | null {
  const text = String(value ?? "").replace(/[,\s%+]/g, "");
  if (!text) {
    return null;
  }
  const parsed = Number(text);
  return Number.isFinite(parsed) ? parsed : null;
}

function deltaTone(value: unknown): "g" | "r" | "n" {
  const parsed = deltaNumber(value);
  if (parsed === null || parsed === 0) {
    return "n";
  }
  return parsed > 0 ? "g" : "r";
}

function deltaLabel(value: unknown): string {
  const parsed = deltaNumber(value);
  if (parsed === null) {
    return String(value ?? "—");
  }
  const sign = parsed > 0 ? "▲ " : parsed < 0 ? "▼ " : "";
  const abs = Math.abs(parsed);
  const body = abs.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
  return `${sign}${body}${String(value).includes("%") ? "%" : ""}`;
}

const totalPages = computed(() => {
  if (!result.value) {
    return 1;
  }
  // 回放只有快照里的行：翻页按实际拿到的行算，总数另外用文字交代，不能翻出空页。
  const rows = replay.value ? result.value.rows.length : result.value.rowCount;
  return Math.max(1, Math.ceil(rows / PAGE_SIZE));
});

const userInitial = computed(() => (session.name || "我").slice(0, 1));

const stepsWithState = computed(() =>
  steps.value.map((step) => ({
    ...step,
    badge:
      step.status === "done"
        ? "✓"
        : step.status === "error"
          ? "!"
          : step.status === "active"
            ? "…"
            : "·",
  })),
);

/** 召回上下文右栏：表 / 指标 / 字段 / 样例分组，不虚构单条相关度，只给聚合置信度。 */
const recallCards = computed(() => {
  const data = recall.value;
  if (!data) {
    return [] as { name: string; type: string; tone: string; detail: string }[];
  }
  const cards = data.tables.slice(0, 5).map((name) => ({
    name,
    type: "表",
    tone: "n",
    detail: "Schema 命中，进入 Prompt 前已按权限裁剪字段",
  }));
  data.metrics.slice(0, 3).forEach((code) => {
    cards.push({
      name: code,
      type: "指标",
      tone: "v",
      detail: "口径取自语义层已发布版本",
    });
  });
  if (data.terms.length > 0) {
    cards.push({
      name: "字段召回",
      type: "字段",
      tone: "g",
      detail: data.terms.slice(0, 6).join(", "),
    });
  }
  if (data.examples > 0 || data.values > 0) {
    cards.push({
      name: "样例与值",
      type: "样例",
      tone: "g",
      detail: `${data.examples} 条问答样例 · ${data.values} 个值样例`,
    });
  }
  return cards;
});

const recallSummary = computed(() => {
  const data = recall.value;
  if (!data) {
    return "";
  }
  return `共召回 ${data.tables.length} 表 / ${data.terms.length} 字段 / ${data.examples} 条样例`;
});

const confidencePercent = computed(() =>
  recall.value?.confidence === null || recall.value?.confidence === undefined
    ? null
    : Math.round(recall.value.confidence * 100),
);

/** 调用链只展示真实阶段与真实耗时，拿不到耗时的阶段显示状态。 */
const chain = computed(() =>
  steps.value.map((step, index) => ({
    key: step.key,
    index: index + 1,
    name: `${step.key}/${
      { intent: "parse", recall: "recall", generate: "generate", guard: "ast", execute: "readonly", insight: "render" }[
        step.key
      ] ?? "step"
    }`,
    value:
      step.durationMs !== undefined
        ? formatMs(step.durationMs)
        : step.status === "done"
          ? "done"
          : step.status === "error"
            ? "failed"
            : step.status === "active"
              ? "running"
              : "—",
    tone: step.status,
  })),
);

const chatGroups = computed(() => {
  const today: QueryLogItem[] = [];
  const yesterday: QueryLogItem[] = [];
  const earlier: QueryLogItem[] = [];
  const now = new Date();
  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  history.value.forEach((item) => {
    const created = new Date(item.created_at).getTime();
    if (Number.isNaN(created) || created < todayStart - 86_400_000) {
      earlier.push(item);
    } else if (created >= todayStart) {
      today.push(item);
    } else {
      yesterday.push(item);
    }
  });
  return [
    { label: "今天", items: today },
    { label: "昨天", items: yesterday },
    { label: "更早", items: earlier },
  ].filter((bucket) => bucket.items.length > 0);
});

const SQL_KEYWORDS =
  "SELECT|FROM|WHERE|GROUP BY|ORDER BY|HAVING|LEFT JOIN|RIGHT JOIN|INNER JOIN|JOIN|LIMIT|UNION|WITH|ON|AND|OR|NOT|AS|IN|BETWEEN|LIKE|IS|NULL|DESC|ASC|DISTINCT|CASE|WHEN|THEN|ELSE|END|INTERVAL";
const SQL_FUNCTIONS =
  "SUM|COUNT|AVG|MIN|MAX|ROUND|COALESCE|IFNULL|CAST|CONVERT|DATE_FORMAT|DATE_SUB|DATE_ADD|NOW|CONCAT|SUBSTR|ABS|ROW_NUMBER|RANK|OVER|PARTITION";

/** 实时结果与回放共用同一个 SQL 面板：快照缺失时 result 为空，SQL 仍在。 */
const sqlText = computed(() => result.value?.sqlText ?? replaySql.value);

/** 纯文本分词后按 span 渲染，不用 v-html，避免把模型输出的 SQL 当 HTML 执行。 */
const sqlTokens = computed<SqlToken[]>(() => {
  const sql = sqlText.value;
  if (!sql) {
    return [];
  }
  const pattern = new RegExp(
    `(--[^\\n]*)|('(?:[^'\\\\]|\\\\.)*'|"(?:[^"\\\\]|\\\\.)*")|\\b(${SQL_KEYWORDS})\\b|\\b(${SQL_FUNCTIONS})\\b`,
    "gi",
  );
  const tokens: SqlToken[] = [];
  let last = 0;
  for (let match = pattern.exec(sql); match; match = pattern.exec(sql)) {
    if (match.index > last) {
      tokens.push({ cls: "", text: sql.slice(last, match.index) });
    }
    const cls: SqlToken["cls"] = match[1]
      ? "c"
      : match[2]
        ? "s"
        : match[3]
          ? "k"
          : "k2";
    tokens.push({ cls, text: match[0] });
    last = match.index + match[0].length;
  }
  if (last < sql.length) {
    tokens.push({ cls: "", text: sql.slice(last) });
  }
  return tokens;
});

function formatMs(ms: number): string {
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.round(ms)}ms`;
}

function setStep(key: string, status: StepStatus): void {
  const step = steps.value.find((item) => item.key === key);
  if (step) {
    step.status = status;
  }
}

function resetSteps(): void {
  steps.value.forEach((step) => {
    step.status = "pending";
    delete step.durationMs;
  });
}

/** 阶段耗时只认 SSE 帧里的真实值，拿不到就不显示，避免本地估算冒充指标。 */
function setDuration(step: Step | undefined, raw: unknown): void {
  if (!step) {
    return;
  }
  const ms = Number(raw ?? 0);
  if (Number.isFinite(ms) && ms > 0) {
    step.durationMs = ms;
  }
}

function describeError(cause: unknown): string {
  return describeFailureText(cause);
}

function scrollToEnd(): void {
  void nextTick(() => {
    const el = streamEl.value;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  });
}

/** 回放从头看：问题在最上面，往下才是回放说明、时间线、结论与表格，不能一进来就停在底部。 */
function scrollToTop(): void {
  void nextTick(() => {
    const el = streamEl.value;
    if (el) {
      el.scrollTop = 0;
    }
  });
}

function handleFrame(frame: SseFrame): void {
  lastSeq.value = frame.seq;
  const payload = frame.payload;

  switch (frame.event) {
    case "recall": {
      const tables = (payload["tables"] as string[]) ?? [];
      const terms = (payload["terms"] as string[]) ?? [];
      const metrics = (payload["metrics"] as string[]) ?? [];
      recall.value = {
        tables,
        terms,
        metrics,
        examples: Number(payload["examples"] ?? 0),
        values: Number(payload["values"] ?? 0),
        confidence:
          typeof payload["confidence"] === "number" ? payload["confidence"] : null,
      };
      lowConfidence.value = payload["low_confidence"] === true;
      const recallStep = steps.value.find((item) => item.key === "recall");
      if (recallStep) {
        recallStep.status = "done";
        recallStep.label = tables.length > 0 ? `Schema 召回 ${tables.length} 表` : "上下文召回";
        setDuration(recallStep, payload["duration_ms"]);
      }
      setStep("intent", "done");
      setStep("generate", "active");
      break;
    }
    case "generate": {
      const step = steps.value.find((item) => item.key === "generate");
      if (step) {
        step.status = "done";
        setDuration(step, payload["duration_ms"]);
      }
      if (typeof payload["model"] === "string") {
        modelCode.value = payload["model"];
      }
      setStep("guard", "active");
      break;
    }
    case "guard": {
      const failed = payload["passed"] === false;
      setStep("guard", failed ? "error" : "done");
      if (!failed) {
        setStep("execute", "active");
      }
      break;
    }
    case "execute": {
      const step = steps.value.find((item) => item.key === "execute");
      if (step) {
        step.status = "done";
        setDuration(step, payload["duration_ms"]);
      }
      setStep("insight", "active");
      break;
    }
    case "insight":
      // insight 帧先于 done 到达，结果对象还没建；先暂存，done 时一次装配。
      pendingBullets = (payload["bullets"] as string[]) ?? [];
      pendingChart = (payload["chart"] as ChartSpec | null) ?? null;
      break;
    case "clarify":
      clarify.value = {
        question: String(payload["question"] ?? "请补充问题"),
        options: (payload["options"] as string[]) ?? [],
        missing: (payload["missing"] as string[]) ?? [],
        round: Number(payload["round"] ?? 1),
      };
      scrollToEnd();
      break;
    case "done": {
      const columns = (payload["columns"] as string[]) ?? [];
      const rows = (payload["rows"] as QueryCell[][]) ?? [];
      const chart = (payload["chart"] as ChartSpec | null) ?? pendingChart;
      const built = buildChart(columns, rows, chart);
      result.value = {
        columns,
        rows,
        rowCount: Number(payload["row_count"] ?? 0),
        truncated: Boolean(payload["truncated"]),
        sqlText: null,
        bullets: pendingBullets,
        chart,
        chartData: built.ok ? built.data : null,
        chartReason: built.ok ? "" : built.reason,
        emptyHint: (payload["empty_hint"] as string | null) ?? null,
      };
      elapsedMs.value = startedAt > 0 ? Date.now() - startedAt : null;
      // 能画图就先给图表，画不出来（形状不适合）直接进表格，省一次点击
      view.value = built.ok ? "chart" : "table";
      steps.value.forEach((step) => {
        step.status = "done";
      });
      const insightStep = steps.value.find((item) => item.key === "insight");
      if (insightStep && elapsedMs.value !== null) {
        insightStep.durationMs = elapsedMs.value;
      }
      void loadResult();
      void loadFeedback();
      void loadHistory();
      scrollToEnd();
      break;
    }
    case "error": {
      const details = (payload["details"] as Record<string, unknown>) ?? {};
      const rawTrace = payload["trace_id"];
      error.value = serverFailure(
        String(payload["code"] ?? "UPSTREAM_UNAVAILABLE"),
        String(payload["message"] ?? ""),
        typeof rawTrace === "string" ? rawTrace : null,
      );
      applyPolicyHash.value =
        typeof details["policy_hash"] === "string" ? details["policy_hash"] : null;
      applyOpen.value = false;
      applySubmitted.value = false;
      applyReason.value = "";
      steps.value
        .filter((step) => step.status === "active")
        .forEach((step) => {
          step.status = "error";
        });
      scrollToEnd();
      break;
    }
    default:
      break;
  }
  scrollToEnd();
}

const ATTRIBUTION_LABEL: Record<FeedbackAttribution, string> = {
  semantic: "语义层（口径/选表）",
  knowledge: "知识库（术语/值样例）",
  prompt: "提示词（结论组织）",
  model: "模型（生成与执行）",
};

const REASON_OPTIONS: { value: FeedbackReason; label: string }[] = [
  { value: "WRONG_METRIC", label: "口径不对" },
  { value: "WRONG_TABLE", label: "选错表" },
  { value: "EMPTY", label: "结果为空" },
  { value: "NO_PERM", label: "看不到该看的数据" },
];

const FOLLOW_UPS = ["换成周维度", "按渠道拆解", "补上同比口径"];

function resetFeedback(): void {
  feedback.value = null;
  feedbackOpen.value = false;
  feedbackReason.value = null;
  feedbackComment.value = "";
  feedbackError.value = "";
}

function resetBoard(): void {
  boardUrl.value = null;
  boardError.value = "";
}

async function loadHistory(): Promise<void> {
  try {
    const { items } = await listQueries(20);
    history.value = items;
  } catch {
    // 历史列表是辅助信息，取不到不影响问数主流程。
  }
}

async function loadFeedback(): Promise<void> {
  if (!queryId.value) {
    return;
  }
  try {
    // queryId 是 uuid，转 Number 会变 NaN → 422；两种形态后端都认
    const { items } = await listFeedback(queryId.value);
    feedback.value = items[0] ?? null;
  } catch {
    // 回显失败不影响问数主流程；用户仍可重新提交反馈。
  }
}

async function sendFeedback(
  type: "useful" | "useless" | "wrong",
  reason: FeedbackReason | null,
): Promise<void> {
  if (!queryId.value || feedbackBusy.value) {
    return;
  }
  feedbackBusy.value = true;
  feedbackError.value = "";
  try {
    feedback.value = await submitFeedback({
      query_id: queryId.value,
      type,
      reason_code: reason,
      comment: feedbackComment.value.trim() || null,
    });
    feedbackOpen.value = false;
  } catch (cause) {
    feedbackError.value = describeError(cause);
  } finally {
    feedbackBusy.value = false;
  }
}

function voteUseful(): void {
  if (feedback.value?.type === "useful") {
    void undoFeedback();
    return;
  }
  void sendFeedback("useful", null);
}

function openDownvote(): void {
  feedbackOpen.value = !feedbackOpen.value;
  feedbackError.value = "";
  if (feedbackOpen.value) {
    feedbackReason.value = (feedback.value?.reason_code ?? null) as FeedbackReason | null;
    feedbackComment.value = feedback.value?.comment ?? "";
  }
}

function submitDownvote(): void {
  if (!feedbackReason.value) {
    feedbackError.value = "请选择一项原因，归因规则依赖它分派责任人";
    return;
  }
  void sendFeedback("wrong", feedbackReason.value);
}

async function undoFeedback(): Promise<void> {
  if (!feedback.value || feedbackBusy.value) {
    return;
  }
  feedbackBusy.value = true;
  try {
    await revokeFeedback(feedback.value.id);
    resetFeedback();
  } catch (cause) {
    feedbackError.value = describeError(cause);
  } finally {
    feedbackBusy.value = false;
  }
}

function feedbackSummary(item: FeedbackOut): string {
  if (item.type === "useful") {
    return "已记录为有用，不计入 Badcase";
  }
  if (item.attributed_to) {
    return `已进入 Badcase 归因：${ATTRIBUTION_LABEL[item.attributed_to]}`;
  }
  return "已记录：权限类问题已转权限运营，不进入语义层归因";
}

async function loadResult(): Promise<void> {
  if (!queryId.value) {
    return;
  }
  try {
    const query = await getQuery(queryId.value);
    if (result.value) {
      result.value.sqlText = query.sql_text ?? null;
    }
  } catch {
    // 结果表已由 done 帧下发；SQL 面板取不到不阻断主结果。
  }
}

async function copySql(): Promise<void> {
  const sql = sqlText.value;
  if (!sql) {
    return;
  }
  try {
    await navigator.clipboard.writeText(sql);
    sqlCopied.value = true;
    window.setTimeout(() => {
      sqlCopied.value = false;
    }, 1600);
  } catch {
    sqlCopied.value = false;
  }
}

function downloadSql(): void {
  const sql = sqlText.value;
  if (!sql) {
    return;
  }
  const blob = new Blob([sql], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `insightql-${queryId.value ?? "query"}.sql`;
  anchor.click();
  URL.revokeObjectURL(url);
}

async function saveBoard(): Promise<void> {
  if (!queryId.value || boardBusy.value) {
    return;
  }
  boardBusy.value = true;
  boardError.value = "";
  try {
    const payload: Parameters<typeof createDashboard>[0] = {
      // 直接用 SSE 下发的 query_id：它是 uuid，转 Number 会变成 NaN → 后端 422
      query_id: queryId.value,
      name: (askedQuestion.value || "问数结果").slice(0, 60),
      visibility: "private",
    };
    const chartType = result.value?.chart?.type;
    if (chartType) {
      payload.chart_type = chartType;
    }
    await createDashboard(payload);
    boardUrl.value = "/boards";
  } catch (cause) {
    boardError.value = describeError(cause);
  } finally {
    boardBusy.value = false;
  }
}

async function submit(answer?: string, optionId?: string | null): Promise<void> {
  if (busy.value) {
    return;
  }
  if (answer === undefined) {
    askedQuestion.value = question.value.trim();
  }
  // 提交防抖：同步置位，避免回车连点/重复点击触发并发请求。
  busy.value = true;
  abortController?.abort();
  abortController = new AbortController();
  startedAt = Date.now();
  error.value = null;
  clarify.value = null;
  result.value = null;
  clarifyText.value = "";
  page.value = 1;
  lowConfidence.value = false;
  recall.value = null;
  modelCode.value = null;
  elapsedMs.value = null;
  sqlCopied.value = false;
  resetBoard();
  applyOpen.value = false;
  applySubmitted.value = false;
  applyReason.value = "";
  applyPolicyHash.value = null;
  resetFeedback();
  pendingBullets = [];
  pendingChart = null;
  replay.value = null;
  replaySql.value = null;
  resetSteps();
  setStep("intent", "active");

  try {
    const accepted =
      queryId.value && answer !== undefined
        ? await submitClarify(queryId.value, answer, optionId ?? null)
        : await askQuestion(question.value);
    queryId.value = accepted.query_id;
    await streamAsk(
      accepted.query_id,
      { onFrame: handleFrame },
      { lastEventId: lastSeq.value, signal: abortController.signal },
    );
    if (answer === undefined) {
      // 问题已经进入对话流，输入框回到占位符；失败时保留原文方便直接重试。
      question.value = "";
    }
  } catch (cause) {
    if (!isAbortError(cause)) {
      error.value = describeFailure(cause);
    }
  } finally {
    busy.value = false;
  }
}

onMounted(() => {
  void loadHistory();
});

onUnmounted(() => {
  abortController?.abort();
  abortController = null;
});

function pickOption(option: string): void {
  void submit(option, null);
}

/** 低置信度时的「换个问法」：清空本次结果、保留原问题，光标回到输入框。 */
async function askAgain(): Promise<void> {
  queryId.value = null;
  lastSeq.value = 0;
  result.value = null;
  error.value = null;
  clarify.value = null;
  recall.value = null;
  elapsedMs.value = null;
  lowConfidence.value = false;
  applyOpen.value = false;
  view.value = "table";
  resetFeedback();
  resetBoard();
  pendingBullets = [];
  pendingChart = null;
  resetSteps();
  replay.value = null;
  replaySql.value = null;
  await nextTick();
  questionInput.value?.focus();
}

const EXAMPLES = [
  "近 7 天各主播的销售额排行",
  "10 月华东区各品类销售额同比",
  "本周退款率最高的 3 个品类",
  "对比今年和去年双十一的 GMV 与退货金额",
];

/** 首屏无会话时展示引导；一旦提问或出结果就切到对话流。 */
const showGreeting = computed(
  () => !askedQuestion.value && !result.value && !error.value && !clarify.value && !busy.value,
);

async function newChat(): Promise<void> {
  await askAgain();
  question.value = "";
  askedQuestion.value = "";
}

function useExample(text: string): void {
  question.value = text;
  void submit();
}

function useFollowUp(text: string): void {
  question.value = askedQuestion.value ? `${askedQuestion.value}，${text}` : text;
  void nextTick(() => questionInput.value?.focus());
}

/** 快照里的图表 spec 是宽松字典，渲染前收敛成 `ChartSpec`；缺字段按表格降级。 */
function cardChart(card: QueryCard): ChartSpec | null {
  const raw = card.chart;
  if (!raw || typeof raw["type"] !== "string") {
    return null;
  }
  return raw as unknown as ChartSpec;
}

/** `query_log.step_ms` 只有 5 个固定键，与 6 步时间线不是一一对应（insight 不编造耗时）。 */
const STEP_MS_KEYS: Record<string, string> = {
  intent: "decode",
  recall: "recall",
  generate: "generate",
  guard: "guard",
  execute: "execute",
};

/** 回放的时间线只还原真实记录的耗时；失败的问数不猜卡在哪一步，交给错误态说明。 */
function restoreSteps(detail: QueryLogDetail, failed: boolean): void {
  if (failed) {
    return;
  }
  steps.value.forEach((step) => {
    step.status = "done";
    const source = STEP_MS_KEYS[step.key];
    const ms = source ? detail.step_ms?.[source] : undefined;
    if (typeof ms === "number" && ms > 0) {
      step.durationMs = ms;
    }
  });
}

/** 用快照还原「刚执行完」的形态：表格 + 图表 + 洞察 + SQL，行数按快照的真实总数展示。 */
function applyCard(card: QueryCard, detail: QueryLogDetail): void {
  const chart = cardChart(card);
  const cardColumns = card.columns ?? [];
  const cardRows = card.rows ?? [];
  const built = buildChart(cardColumns, cardRows, chart);
  result.value = {
    columns: cardColumns,
    rows: cardRows,
    rowCount: card.total_rows ?? 0,
    truncated: card.truncated ?? false,
    sqlText: detail.sql_text ?? null,
    bullets: card.headline ?? [],
    chart,
    chartData: built.ok ? built.data : null,
    chartReason: built.ok ? "" : built.reason,
    // 回放只存了非空结果快照，0 行没有快照可存；这里给一句通用解释，别让用户看空表
    emptyHint:
      (card.total_rows ?? 0) === 0
        ? "这次查询没有返回数据：可能是筛选条件过窄、所选维度在汇总表里没有记录，或这段时间本来就没有数据。"
        : null,
  };
  view.value = built.ok ? "chart" : "table";
}

/**
 * 点击左栏历史：拉详情 + 结果卡快照。
 *
 * 命中快照就按刚执行完的形态渲染；快照过期只回放 SQL 与耗时，
 * 不拿元数据冒充结果，也不静默重跑（重跑由用户点「按原问题重跑」触发）。
 */
async function openHistory(item: QueryLogItem): Promise<void> {
  if (busy.value || replayBusy.value) {
    return;
  }
  const ref = item.public_id ?? String(item.query_id);
  await askAgain();
  askedQuestion.value = item.question;
  queryId.value = ref;
  replayBusy.value = true;
  scrollToTop();
  try {
    const detail = await getQueryDetail(ref);
    const failed = detail.status !== "success" && detail.status !== "done";
    elapsedMs.value = detail.elapsed_ms > 0 ? detail.elapsed_ms : null;
    modelCode.value = detail.model_code ?? null;
    replaySql.value = detail.sql_text ?? null;
    restoreSteps(detail, failed);
    if (failed) {
      error.value = serverFailure(
        detail.error?.code ? String(detail.error.code) : item.error_code ?? "UPSTREAM_UNAVAILABLE",
        detail.error?.message
          ? String(detail.error.message)
          : "这次问数没有成功完成，可回到输入框按原问题重试",
      );
      replay.value = {
        createdAt: item.created_at,
        policyHash: detail.policy_hash ?? null,
        policyChanged: false,
        cardMissing: true,
        totalRows: detail.row_count,
      };
      return;
    }
    const policyChanged = Boolean(
      detail.policy_hash && session.policyHash && detail.policy_hash !== session.policyHash,
    );
    try {
      const card = await getQueryCard(ref);
      applyCard(card, detail);
      replay.value = {
        createdAt: card.created_at,
        policyHash: detail.policy_hash ?? null,
        policyChanged,
        cardMissing: false,
        totalRows: card.total_rows ?? 0,
      };
      void loadFeedback();
    } catch {
      replay.value = {
        createdAt: item.created_at,
        policyHash: detail.policy_hash ?? null,
        policyChanged,
        cardMissing: true,
        totalRows: detail.row_count,
      };
    }
  } catch (cause) {
    // 不再把任何失败都标成 QUERY_NOT_FOUND：断网、后端没起来是完全不同的原因。
    error.value = describeFailure(cause);
  } finally {
    replayBusy.value = false;
    scrollToTop();
  }
}

/** 回放里的「按原问题重跑」：走正常问数链路，重新生成 SQL 与结果。 */
function rerunReplay(): void {
  question.value = askedQuestion.value;
  void submit();
}

/** 选中态按对外 query_id（uuid）比对，兼容历史列表里的数字主键。 */
function isCurrent(item: QueryLogItem): boolean {
  if (!queryId.value) {
    return false;
  }
  const normalize = (value: string): string => value.replace(/-/g, "").toLowerCase();
  const current = normalize(queryId.value);
  return (
    normalize(item.public_id ?? "") === current || String(item.query_id) === queryId.value
  );
}

function submitApply(): void {
  // P0 只落信息收集：审批流与授权回写由认证中心承担，这里不伪造审批结果。
  applySubmitted.value = true;
}

const denied = computed(() => error.value?.code === "AUTHZ_DENIED");

function prevPage(): void {
  page.value = Math.max(1, page.value - 1);
}

function nextPage(): void {
  page.value = Math.min(totalPages.value, page.value + 1);
}
</script>

<template>
  <section class="chat">
    <aside class="col col--l">
      <button
        type="button"
        class="btn pri new-chat"
        @click="newChat"
      >
        + 新建对话
      </button>

      <p class="colhint xs muted">
        最近问过的问题。点一下回看当时的 SQL、图表与结论。
      </p>

      <template
        v-for="group in chatGroups"
        :key="group.label"
      >
        <p class="colhead">
          {{ group.label }}
        </p>
        <div class="chatlist">
          <button
            v-for="item in group.items"
            :key="item.query_id"
            type="button"
            class="chatlist__item"
            :class="{ on: isCurrent(item) }"
            :title="`${item.question}（点击回看这次问数）`"
            :disabled="replayBusy"
            @click="openHistory(item)"
          >
            {{ item.question }}
          </button>
        </div>
      </template>

      <p
        v-if="chatGroups.length === 0"
        class="colempty xs muted"
      >
        还没有历史会话，提问后会出现在这里。
      </p>

      <div class="sep" />
      <p class="scope xs muted">
        本会话可访问：<b>Doris 营销分析</b>，行级策略与可见列由认证中心下发（policy
        <code class="mono">{{ session.policyHash || "—" }}</code>）。
      </p>
    </aside>

    <div class="chatmain">
      <div
        ref="streamEl"
        class="stream"
      >
        <div
          v-if="showGreeting"
          class="greet"
        >
          <span class="greet__logo">IQ</span>
          <h2>用一句话问业务数据</h2>
          <p class="greet__lead">
            流水线按 意图 → 召回 → 生成 → 校验 → 执行 → 洞察 推进，结果只在执行完成后下发；
            行级权限在生成前注入，无权限列不进模型上下文。
          </p>
          <div class="greet__chips">
            <button
              v-for="example in EXAMPLES"
              :key="example"
              type="button"
              class="chip"
              @click="useExample(example)"
            >
              {{ example }}
            </button>
          </div>
        </div>

        <div
          v-if="askedQuestion"
          class="msg msg--u"
        >
          <div class="bubble bubble--u">
            {{ askedQuestion }}
          </div>
          <span class="who who--u">{{ userInitial }}</span>
        </div>

        <div
          v-if="askedQuestion || queryId"
          class="msg msg--a"
        >
          <span class="who who--a">IQ</span>
          <div class="bubble">
            <div
              v-if="replayBusy"
              class="replaybar"
              role="status"
            >
              <span class="tag n">历史回放</span>
              <span class="replaybar__text">正在读取这次问数的结果快照…</span>
            </div>

            <div
              v-if="replay"
              class="replaybar"
            >
              <span class="tag n">历史回放</span>
              <span class="replaybar__text">
                结果来自 <b>{{ replay.createdAt }}</b> 的结果快照（结论 + 图表 + 前 20 行），不是当前实时数据。
                <span
                  v-if="replay.policyChanged"
                  class="replaybar__warn"
                >策略指纹已变更：记录 <code class="mono">{{ replay.policyHash }}</code>，当前 <code class="mono">{{ session.policyHash }}</code>。</span>
              </span>
              <button
                type="button"
                class="link-btn"
                @click="rerunReplay"
              >
                按原问题重跑
              </button>
            </div>

            <div
              v-if="replay?.cardMissing"
              class="replaybar replaybar--warn"
              role="status"
            >
              <NavIcon
                name="clock"
                :size="13"
              />
              <span class="replaybar__text">
                结果快照已过期或不可用，只能回放 SQL、耗时与行数；要看数据请按原问题重跑。
              </span>
              <button
                type="button"
                class="link-btn"
                @click="rerunReplay"
              >
                重跑
              </button>
            </div>

            <div
              v-if="queryId"
              class="steps"
            >
              <span
                v-for="step in stepsWithState"
                :key="step.key"
                class="step"
                :class="`step--${step.status}`"
              >
                <i>{{ step.badge }}</i>
                {{ step.label }}
                <em
                  v-if="step.key === 'insight' && step.durationMs"
                  class="step__ms"
                >{{ formatMs(step.durationMs) }}</em>
              </span>
            </div>

            <QErrorState
              v-if="error"
              class="blk"
              :title="error.title"
              :message="error.message"
              :hint="error.hint"
              :code="error.code"
              :trace-id="error.traceId"
              :retryable="error.retryable"
              @retry="submit()"
            />

            <div
              v-if="denied && !applyOpen"
              class="apply-entry blk"
            >
              <button
                type="button"
                class="btn sm"
                @click="applyOpen = true"
              >
                申请权限
              </button>
              <span class="xs muted">审批由认证中心管理员处理，通过后重新提问即可生效。</span>
            </div>

            <section
              v-if="denied && applyOpen"
              class="card apply blk"
              aria-label="申请权限"
            >
              <h2 class="apply__title">
                申请访问权限
              </h2>
              <p class="hint">
                当前策略<template v-if="applyPolicyHash">
                  （<code class="mono">{{ applyPolicyHash }}</code>）
                </template>拒绝了本次查询。
                提交后由管理员在认证中心审批并下发数据范围，重新提问即可生效。
              </p>
              <template v-if="!applySubmitted">
                <textarea
                  v-model="applyReason"
                  class="apply__input"
                  rows="3"
                  placeholder="说明业务用途与所需数据范围"
                />
                <div class="apply__actions">
                  <button
                    type="button"
                    class="btn sm"
                    @click="applyOpen = false"
                  >
                    取消
                  </button>
                  <button
                    type="button"
                    class="btn sm pri"
                    :disabled="!applyReason.trim()"
                    @click="submitApply"
                  >
                    提交申请
                  </button>
                </div>
              </template>
              <p
                v-else
                class="apply__done"
              >
                申请已记录，待管理员审批；审批期间可用更窄的维度重试。
              </p>
            </section>

            <section
              v-if="clarify"
              class="card clarify blk"
              aria-live="polite"
            >
              <h2 class="clarify__title">
                需要补充信息（第 {{ clarify.round }} 轮）
              </h2>
              <p class="hint">
                {{ clarify.question }}
              </p>
              <div class="clarify__options">
                <button
                  v-for="option in clarify.options"
                  :key="option"
                  type="button"
                  class="chip"
                  :disabled="busy"
                  @click="pickOption(option)"
                >
                  {{ option }}
                </button>
              </div>
              <form
                class="clarify__free"
                @submit.prevent="submit(clarifyText)"
              >
                <input
                  v-model="clarifyText"
                  class="clarify__input"
                  placeholder="或自行补充时间、维度、口径"
                  :disabled="busy"
                >
                <button
                  type="submit"
                  class="btn sm pri"
                  :disabled="busy || !clarifyText.trim()"
                >
                  继续
                </button>
              </form>
            </section>

            <section
              v-if="lowConfidence"
              class="notice blk"
              role="status"
            >
              <span class="dot y" />
              <p class="notice__text">
                召回置信度偏低<template v-if="confidencePercent !== null">
                  （{{ confidencePercent }}%）
                </template>，
                结果可能与你的口径有偏差：补上时间范围、指标名或维度能让检索更准。
              </p>
              <button
                type="button"
                class="link-btn"
                @click="askAgain"
              >
                换个问法
              </button>
            </section>

            <section
              v-if="canViewSql && sqlText"
              class="card sq"
            >
              <div class="sqhead">
                <span class="mono">doris_sales · MySQL 8.0 方言</span>
                <div class="spacer" />
                <span class="tag n">只读连接</span>
                <span class="tag g">AST 校验通过</span>
                <button
                  type="button"
                  class="btn sm"
                  @click="copySql"
                >
                  {{ sqlCopied ? "已复制" : "复制" }}
                </button>
                <button
                  type="button"
                  class="btn sm"
                  @click="downloadSql"
                >
                  下载 .sql
                </button>
              </div>
              <pre class="code"><span
                v-for="(token, index) in sqlTokens"
                :key="index"
                :class="token.cls"
              >{{ token.text }}</span></pre>
            </section>

            <div
              v-if="result"
              class="tblbar"
            >
              <NavIcon
                name="shield"
                :size="13"
              />
              权限：行级过滤已按策略注入（policy
              <span class="mono">{{ session.policyHash || "—" }}</span>）；无权限列未进入模型上下文，也不在结果集中。
            </div>

            <section
              v-if="result"
              class="card sq"
            >
              <div class="sqhead">
                <b class="b">结果</b>
                <span class="tag n">{{ result.rowCount }} 行</span>
                <span
                  v-if="result.truncated && !replay"
                  class="tag y"
                >已按上限截断</span>
                <span
                  v-if="replay && result.truncated"
                  class="tag y"
                >快照仅前 20 行</span>
                <div class="spacer" />
              </div>

              <div
                v-if="result.chartData"
                class="view-toggle"
                role="tablist"
                aria-label="结果视图"
              >
                <button
                  type="button"
                  role="tab"
                  class="view-toggle__btn"
                  :class="{ 'view-toggle__btn--on': view === 'chart' }"
                  :aria-selected="view === 'chart'"
                  @click="view = 'chart'"
                >
                  图表
                </button>
                <button
                  type="button"
                  role="tab"
                  class="view-toggle__btn"
                  :class="{ 'view-toggle__btn--on': view === 'table' }"
                  :aria-selected="view === 'table'"
                  @click="view = 'table'"
                >
                  表格
                </button>
                <span class="view-toggle__hint">切换视图不重跑查询</span>
              </div>

              <QTable
                v-if="!result.chartData || view === 'table'"
                :columns="columns"
                :rows="pageRows"
                empty-text="结果集为空"
                dense
              >
                <template
                  v-for="column in columns.filter((item) => isDeltaColumn(item.key))"
                  :key="column.key"
                  #[`cell-${column.key}`]="{ value }"
                >
                  <span
                    class="tag"
                    :class="deltaTone(value)"
                  >{{ deltaLabel(value) }}</span>
                </template>
                <template #footer>
                  <div class="pager">
                    <button
                      type="button"
                      class="link-btn"
                      :disabled="page <= 1"
                      @click="prevPage"
                    >
                      上一页
                    </button>
                    <span>第 {{ page }} / {{ totalPages }} 页</span>
                    <button
                      type="button"
                      class="link-btn"
                      :disabled="page >= totalPages"
                      @click="nextPage"
                    >
                      下一页
                    </button>
                  </div>
                </template>
              </QTable>

              <div
                v-else
                class="resultchart"
              >
                <QChart :data="result.chartData" />
              </div>

              <p
                v-if="replay && result.rowCount > result.rows.length"
                class="chart-fallback"
              >
                快照只保留前 {{ result.rows.length }} 行，这次问数共 {{ result.rowCount }} 行；要看全量请按原问题重跑。
              </p>

              <p
                v-if="result.emptyHint"
                class="chart-fallback empty-hint"
              >
                {{ result.emptyHint }}
              </p>

              <p
                v-if="!result.chartData"
                class="chart-fallback"
              >
                图表已降级为表格：{{ result.chartReason || "结果形状不适合绘图" }}
              </p>
            </section>

            <section
              v-if="result && result.bullets.length"
              class="card sq insightcard"
            >
              <div class="insightcard__title b sm">
                洞察
              </div>
              <ul class="insight">
                <li
                  v-for="bullet in result.bullets"
                  :key="bullet"
                >
                  <span class="insight__dot">·</span>
                  <span>{{ bullet }}</span>
                </li>
              </ul>
              <div class="chips">
                <span class="xs muted">继续追问：</span>
                <button
                  v-for="text in FOLLOW_UPS"
                  :key="text"
                  type="button"
                  class="chip"
                  @click="useFollowUp(text)"
                >
                  {{ text }}
                </button>
              </div>
            </section>

            <div
              v-if="result"
              class="resultfoot"
            >
              <button
                type="button"
                class="btn sm"
                :class="{ 'btn--on': feedback?.type === 'useful' }"
                :disabled="feedbackBusy"
                @click="voteUseful"
              >
                👍 准确
              </button>
              <button
                type="button"
                class="btn sm"
                :class="{ 'btn--on': feedback?.type === 'wrong' }"
                :disabled="feedbackBusy"
                @click="openDownvote"
              >
                👎 有误
              </button>
              <button
                v-if="!boardUrl"
                type="button"
                class="btn sm"
                :disabled="boardBusy"
                @click="saveBoard"
              >
                {{ boardBusy ? "保存中…" : "转存为看板" }}
              </button>
              <RouterLink
                v-else
                to="/boards"
                class="link-btn"
              >
                已存为看板 · 去配置订阅
              </RouterLink>
              <button
                v-if="feedback"
                type="button"
                class="link-btn"
                :disabled="feedbackBusy"
                @click="undoFeedback"
              >
                撤销
              </button>
              <div class="spacer" />
              <span class="xs">模型 {{ modelCode || "insight-sql-v3" }}<template
                v-if="elapsedMs !== null"
              > · {{ replay ? "记录耗时" : "用时" }} {{ (elapsedMs / 1000).toFixed(1) }}s</template> · {{ result.rowCount }} 行</span>
            </div>

            <div
              v-if="replay && !result"
              class="resultfoot"
            >
              <span class="tag n">历史回放</span>
              <span class="xs">记录行数 {{ replay.totalRows }}<template
                v-if="elapsedMs !== null"
              > · 耗时 {{ (elapsedMs / 1000).toFixed(1) }}s</template><template
                v-if="modelCode"
              > · 模型 {{ modelCode }}</template></span>
              <div class="spacer" />
              <button
                type="button"
                class="btn sm"
                @click="rerunReplay"
              >
                按原问题重跑
              </button>
            </div>

            <p
              v-if="feedback"
              class="feedback__status"
            >
              {{ feedbackSummary(feedback) }}
            </p>
            <p
              v-if="boardError"
              class="feedback__error"
              role="alert"
            >
              {{ boardError }}
            </p>

            <div
              v-if="feedbackOpen"
              class="feedback__panel"
            >
              <div class="feedback__reasons">
                <label
                  v-for="option in REASON_OPTIONS"
                  :key="option.value"
                  class="feedback__reason"
                >
                  <input
                    v-model="feedbackReason"
                    type="radio"
                    :value="option.value"
                  >
                  {{ option.label }}
                </label>
              </div>
              <textarea
                v-model="feedbackComment"
                class="feedback__comment"
                rows="2"
                maxlength="500"
                placeholder="补充说明（选填，500 字以内）"
              />
              <div class="feedback__actions">
                <button
                  type="button"
                  class="btn sm"
                  @click="feedbackOpen = false"
                >
                  取消
                </button>
                <button
                  type="button"
                  class="btn sm pri"
                  :disabled="feedbackBusy || !feedbackReason"
                  @click="submitDownvote"
                >
                  提交反馈
                </button>
              </div>
            </div>

            <p
              v-if="feedbackError"
              class="feedback__error"
              role="alert"
            >
              {{ feedbackError }}
            </p>
          </div>
        </div>
      </div>

      <form
        class="composer"
        @submit.prevent="submit()"
      >
        <div class="composer__box">
          <textarea
            ref="questionInput"
            v-model="question"
            class="composer__input"
            rows="2"
            placeholder="用一句话描述你想看的数据，例如：对比今年和去年双十一的 GMV 与退货金额"
            :disabled="busy"
            @keydown.enter.exact.prevent="submit()"
          />
          <div class="composer__bar">
            <span class="tag n">Doris 营销分析</span>
            <span class="tag n">insight-sql-v3</span>
            <span class="tag g"><i class="dot" />行级权限已生效</span>
            <div class="spacer" />
            <span class="xs muted composer__hint">Enter 发送 / Shift+Enter 换行</span>
            <button
              type="submit"
              class="btn pri"
              :disabled="busy || !question.trim()"
            >
              {{ busy ? "处理中…" : "发送" }}
            </button>
          </div>
        </div>
      </form>
    </div>

    <aside class="col col--r">
      <div class="row">
        <div class="b sm">
          召回上下文
        </div>
        <div class="spacer" />
        <span class="tag n">RAG</span>
      </div>

      <template v-if="recall">
        <p class="xs muted railhint">
          {{ recallSummary }}
        </p>

        <div
          v-for="card in recallCards"
          :key="`${card.type}-${card.name}`"
          class="ctx"
        >
          <div class="row">
            <b class="ctx__name">{{ card.name }}</b>
            <div class="spacer" />
            <span
              class="tag"
              :class="card.tone"
            >{{ card.type }}</span>
          </div>
          <div class="ctx__detail mono">
            {{ card.detail }}
          </div>
        </div>

        <template v-if="confidencePercent !== null">
          <div class="bar">
            <i
              :style="{ width: `${confidencePercent}%` }"
            />
          </div>
          <div class="ctx__rel xs muted">
            相关度 {{ (confidencePercent / 100).toFixed(2) }}
          </div>
        </template>
      </template>

      <p
        v-else
        class="xs muted railhint"
      >
        提问后这里会列出本次召回的 Schema、指标口径与样例；召回上下文只来自已发布语义层。
      </p>

      <div class="sep" />
      <div class="b sm">
        本次调用链
      </div>
      <div class="chain">
        <div
          v-for="item in chain"
          :key="item.key"
          class="chain__row mono"
        >
          {{ item.index }} · {{ item.name }}
          <span
            class="chain__val"
            :class="`chain__val--${item.tone}`"
          >{{ item.value }}</span>
        </div>
      </div>
    </aside>
  </section>
</template>

<style scoped>
/* 对话页按原型 .chat 三栏：212 会话列表 / 1fr 对话流 / 268 召回上下文 */
.chat {
  display: grid;
  grid-template-columns: 212px minmax(0, 1fr) 268px;
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.col {
  overflow: auto;
}

.col--l {
  padding: 10px;
  border-right: 1px solid var(--iq-color-border);
  background: #fbfcfe;
}

.col--r {
  padding: 12px;
  border-left: 1px solid var(--iq-color-border);
  background: #fbfcfe;
}

.new-chat {
  width: 100%;
  margin-bottom: 10px;
}

.colhead {
  margin: 0;
  padding: 4px 8px;
  color: var(--iq-color-text-faint);
  font-size: var(--iq-font-size-xs);
}

.colhint {
  margin: 0 8px 10px;
  line-height: 1.6;
}

/* 回放提示条：结果来自快照这件事必须在结果之前说清，不能让人当成实时数据 */
.replaybar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-bottom: 8px;
  padding: 8px 10px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #f8fafc;
  color: #475569;
  font-size: 12px;
  line-height: 1.6;
}

.replaybar--warn {
  border-color: #fde68a;
  background: #fffbeb;
  color: #92400e;
}

.replaybar__text {
  flex: 1;
  min-width: 180px;
}

.replaybar__warn {
  display: block;
  color: #b45309;
}

.chatlist {
  display: flex;
  flex-direction: column;
}

.chatlist__item {
  display: block;
  width: 100%;
  padding: 8px 9px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: #334155;
  font: inherit;
  font-size: 12px;
  line-height: 1.45;
  text-align: left;
  text-overflow: ellipsis;
  cursor: pointer;
  overflow: hidden;
  white-space: nowrap;
}

.chatlist__item:hover {
  background: #eef2f7;
}

.chatlist__item.on {
  background: #e8edf8;
  color: #1e293b;
  font-weight: 500;
}

.colempty {
  margin: 8px 8px 0;
  line-height: 1.6;
}

.scope {
  margin: 0;
  padding: 0 8px;
  line-height: 1.7;
}

.scope b {
  color: var(--iq-color-text);
  font-weight: 600;
}

.chatmain {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}

.stream {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 18px;
  min-height: 0;
  padding: 20px 26px 8px;
  overflow: auto;
}

/* ---------- 空状态 ---------- */
.greet {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 56px 16px 26px;
  text-align: center;
}

.greet__logo {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border-radius: 12px;
  background: var(--iq-gradient-brand);
  box-shadow: 0 6px 18px rgba(99, 102, 241, 0.28);
  color: #fff;
  font-size: var(--iq-font-size-sm);
  font-weight: 700;
}

.greet h2 {
  margin: 4px 0 0;
  font-size: var(--iq-font-size-xl);
  letter-spacing: -0.2px;
}

.greet__lead {
  margin: 0;
  max-width: 60ch;
  color: var(--iq-color-text-muted);
  font-size: 12.5px;
  line-height: 1.75;
}

.greet__chips {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 8px;
}

/* ---------- 消息 ---------- */
.msg {
  display: flex;
  gap: 12px;
}

.msg--u {
  justify-content: flex-end;
}

.who {
  display: grid;
  flex: 0 0 auto;
  place-items: center;
  width: 27px;
  height: 27px;
  border-radius: 8px;
  color: #fff;
  font-size: var(--iq-font-size-xs);
  font-weight: 600;
}

.who--u {
  order: 2;
  background: #0f172a;
}

.who--a {
  background: var(--iq-gradient-brand);
}

.bubble {
  flex: 1;
  min-width: 0;
}

.bubble--u {
  flex: 0 1 auto;
  max-width: 76%;
  padding: 10px 13px;
  border: 1px solid var(--iq-color-primary-border);
  border-radius: 10px;
  background: var(--iq-color-primary-soft);
  color: #1e293b;
  font-size: 13px;
  line-height: 1.65;
}

.blk {
  margin-top: 8px;
}

/* ---------- 步骤条 ---------- */
.steps {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 9px 12px;
  border-bottom: 1px solid var(--iq-color-border-soft);
  background: #fcfdff;
}

.step {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 2px 7px;
  border: 1px solid var(--iq-color-border);
  border-radius: 20px;
  background: #fff;
  color: var(--iq-color-neutral);
  font-size: 10.5px;
}

.step i {
  display: grid;
  place-items: center;
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: var(--iq-color-neutral-soft);
  color: var(--iq-color-text-faint);
  font-size: 9px;
  font-style: normal;
  font-weight: 700;
}

.step--done i {
  background: #dcfce7;
  color: var(--iq-color-success);
}

.step--active {
  border-color: #c7d2fe;
  color: var(--iq-color-primary-strong);
}

.step--active i {
  background: var(--iq-color-primary-border);
  color: var(--iq-color-primary-strong);
}

.step--error {
  border-color: var(--iq-color-danger-border);
  color: var(--iq-color-danger);
}

.step--error i {
  background: #fee2e2;
  color: var(--iq-color-danger);
}

.step__ms {
  color: var(--iq-color-text-faint);
  font-style: normal;
}

/* ---------- 澄清 / 申请 / 提示 ---------- */
.card.apply,
.card.clarify {
  padding: 12px 14px;
}

.apply__title,
.clarify__title {
  margin: 0 0 4px;
  font-size: var(--iq-font-size-sm);
  font-weight: 600;
}

.hint {
  margin: 4px 0 8px;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.65;
}

.clarify__options {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 8px 0;
}

.clarify__options .chip {
  cursor: pointer;
}

.clarify__free {
  display: flex;
  gap: 8px;
}

.clarify__input {
  flex: 1;
  height: 32px;
  padding: 0 10px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: #fff;
  color: var(--iq-color-text);
  font-size: 12.5px;
  outline: none;
}

.clarify__input:focus {
  border-color: #a5b4fc;
  box-shadow: var(--iq-focus-ring);
}

.apply__input {
  width: 100%;
  padding: 8px 10px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: #fff;
  color: var(--iq-color-text);
  font-size: 12.5px;
  line-height: 1.6;
  resize: vertical;
  outline: none;
}

.apply__actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 8px;
}

.apply__done {
  margin: 0;
  color: var(--iq-color-success);
  font-size: var(--iq-font-size-sm);
}

.notice {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--iq-color-warning-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-warning-soft);
}

.notice__text {
  flex: 1;
  margin: 0;
  color: var(--iq-color-text);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}

.apply-entry {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

/* ---------- SQL / 结果卡 ---------- */
.card.sq {
  margin-top: 8px;
  overflow: hidden;
  border-radius: 10px;
}

.sqhead {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 12px;
  border-bottom: 1px solid var(--iq-color-border-soft);
  background: var(--iq-color-surface-muted);
  color: var(--iq-color-text-muted);
  font-size: 11.5px;
}

pre.code {
  margin: 0;
  padding: 12px 14px;
  overflow: auto;
  background: var(--iq-code-bg);
  color: var(--iq-code-text);
  font-family: var(--iq-font-mono);
  font-size: 11.5px;
  line-height: 1.75;
  white-space: pre-wrap;
}

pre.code .k {
  color: #a5b4fc;
  font-weight: 600;
}

pre.code .k2 {
  color: #67e8f9;
}

pre.code .s {
  color: #fcd34d;
}

pre.code .c {
  color: #64748b;
  font-style: italic;
}

.tblbar {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
  padding: 7px 10px;
  border-left: 2px solid var(--iq-color-primary);
  border-radius: 0 6px 6px 0;
  background: #f8f9ff;
  color: var(--iq-color-primary-strong);
  font-size: 11.5px;
  line-height: 1.6;
}

.resultchart {
  padding: 4px 14px 10px;
  border-top: 1px solid var(--iq-color-border-soft);
}

/* 图表 / 表格 视图切换：等价于同一次查询的两种呈现，不触发重跑 */
.view-toggle {
  display: flex;
  align-items: center;
  gap: var(--iq-space-2);
  padding: 8px 12px;
  border-bottom: 1px solid var(--iq-color-border-soft);
}

.view-toggle__btn {
  border: 1px solid var(--iq-color-border-strong);
  border-radius: 999px;
  padding: 4px 14px;
  background: var(--iq-color-surface);
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
  cursor: pointer;
}

.view-toggle__btn--on {
  border-color: var(--iq-color-primary);
  background: var(--iq-color-primary);
  color: #fff;
}

.view-toggle__hint {
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.chart-fallback {
  margin: 0;
  padding: 8px 14px 0;
  color: var(--iq-color-text-faint);
  font-size: var(--iq-font-size-xs);
}

/* 0 行的解释要能看见，不能跟「图表降级」一样弱化成灰字 */
.empty-hint {
  padding: 10px 14px 12px;
  color: var(--iq-color-text-weak);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}

.result :deep(.iq-table-shell),
.card.sq :deep(.iq-table-shell) {
  border: 0;
  border-radius: 0;
}

.card.sq :deep(.iq-table-shell__footer) {
  border-top: 1px solid var(--iq-color-border-soft);
  background: #fff;
}

.pager {
  display: flex;
  align-items: center;
  gap: 10px;
  justify-content: flex-end;
  padding: 8px 12px;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.insightcard {
  padding: 12px 14px;
  background: #fbfcff;
}

.insightcard__title {
  margin-bottom: 6px;
}

.insight {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin: 0;
  padding: 0;
  color: #334155;
  font-size: var(--iq-font-size-sm);
  line-height: 1.75;
  list-style: none;
}

.insight li {
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.insight__dot {
  color: var(--iq-color-accent);
  font-weight: 700;
}

.chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 9px;
}

.chips .chip {
  cursor: pointer;
}

.resultfoot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 9px;
  color: var(--iq-color-text-faint);
}

.resultfoot .btn--on,
.btn--on {
  border-color: #c7d2fe;
  background: var(--iq-color-primary-soft);
  color: var(--iq-color-primary-strong);
}

/* ---------- 反馈 ---------- */
.feedback__status {
  margin: 8px 0 0;
  color: var(--iq-color-success);
  font-size: var(--iq-font-size-xs);
}

.feedback__panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 8px;
  padding: 10px 12px;
  border: 1px solid var(--iq-color-border);
  border-radius: 8px;
  background: var(--iq-color-surface-muted);
}

.feedback__reasons {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: var(--iq-font-size-sm);
}

.feedback__reason {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
}

.feedback__comment {
  width: 100%;
  padding: 8px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-sm);
  font: inherit;
  font-size: var(--iq-font-size-sm);
  resize: vertical;
}

.feedback__actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.feedback__error {
  margin: 8px 0 0;
  color: var(--iq-color-danger);
  font-size: var(--iq-font-size-xs);
}

/* ---------- 输入区 ---------- */
.composer {
  padding: 10px 16px 14px;
  border-top: 1px solid var(--iq-color-border);
  background: #fff;
}

.composer__box {
  padding: 8px 10px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: 10px;
  background: #fff;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
}

.composer__box:focus-within {
  border-color: #a5b4fc;
  box-shadow: 0 0 0 3px rgba(99, 102, 241, 0.1);
}

.composer__input {
  width: 100%;
  height: 44px;
  padding: 4px 2px;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--iq-color-text);
  font-size: 13px;
  line-height: 1.6;
  resize: none;
}

.composer__bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 6px;
}

.composer__hint {
  margin-right: 8px;
}

/* ---------- 右栏 ---------- */
.railhint {
  margin: 4px 0 10px;
  line-height: 1.6;
}

.ctx {
  margin-bottom: 8px;
  padding: 8px 10px;
  border: 1px solid var(--iq-color-border-soft);
  border-radius: 8px;
  background: #fff;
}

.ctx__name {
  color: var(--iq-color-text);
  font-size: 11.5px;
  font-weight: 600;
}

.ctx__detail {
  margin-top: 2px;
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
  line-height: 1.5;
}

.bar {
  height: 4px;
  margin-top: 6px;
  border-radius: 4px;
  background: #eef2f7;
  overflow: hidden;
}

.bar i {
  display: block;
  height: 100%;
  background: var(--iq-gradient-brand);
}

.ctx__rel {
  margin-top: 3px;
}

.chain {
  margin-top: 4px;
  color: var(--iq-color-text-muted);
  font-size: 11px;
  line-height: 2;
}

.chain__val {
  margin-left: 6px;
}

.chain__val--done {
  color: var(--iq-color-success);
}

.chain__val--active {
  color: var(--iq-color-primary-strong);
}

.chain__val--error {
  color: var(--iq-color-danger);
}

.chain__val--pending {
  color: var(--iq-color-text-faint);
}

@media (max-width: 1180px) {
  .chat {
    grid-template-columns: 212px minmax(0, 1fr);
  }

  .col--r {
    display: none;
  }
}

@media (max-width: 900px) {
  .chat {
    grid-template-columns: minmax(0, 1fr);
  }

  .col--l {
    display: none;
  }

  .stream {
    padding: 14px 14px 8px;
  }
}
</style>
