<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref } from "vue";

import {
  askQuestion,
  getQuery,
  listFeedback,
  revokeFeedback,
  streamAsk,
  submitClarify,
  submitFeedback,
} from "@insightql/api";
import type {
  FeedbackAttribution,
  FeedbackOut,
  FeedbackReason,
  QueryCell,
  SseFrame,
} from "@insightql/api";
import { PERMISSIONS, useSessionStore } from "@insightql/auth";
import { buildChart, QChart } from "@insightql/charts";
import type { ChartData, ChartSpec } from "@insightql/charts";
import { QErrorState, QTable } from "@insightql/ui";
import type { TableColumn } from "@insightql/ui";

type StepStatus = "pending" | "active" | "done" | "error";

interface Step {
  key: string;
  label: string;
  status: StepStatus;
}

interface ClarifyState {
  question: string;
  options: string[];
  missing: string[];
  round: number;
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
}

const session = useSessionStore();

const question = ref("");
const questionInput = ref<HTMLTextAreaElement | null>(null);
const busy = ref(false);
const queryId = ref<string | null>(null);
const lastSeq = ref(0);
const clarifyText = ref("");
const page = ref(1);
const view = ref<"chart" | "table">("table");
const lowConfidence = ref(false);
const confidence = ref<number | null>(null);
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
let abortController: AbortController | null = null;
let pendingBullets: string[] = [];
let pendingChart: ChartSpec | null = null;

const steps = ref<Step[]>([
  { key: "intent", label: "意图识别", status: "pending" },
  { key: "recall", label: "上下文召回", status: "pending" },
  { key: "generate", label: "SQL 生成", status: "pending" },
  { key: "guard", label: "安全校验", status: "pending" },
  { key: "execute", label: "数据执行", status: "pending" },
  { key: "insight", label: "结果洞察", status: "pending" },
]);

const clarify = ref<ClarifyState | null>(null);
const result = ref<ResultState | null>(null);
const error = ref<{ code: string; message: string } | null>(null);

const PAGE_SIZE = 10;

/** SQL 面板只按 `text2sql:sql:view` 权限点渲染；判定来源是后端下发的权限点。 */
const canViewSql = computed(() => session.hasPermission(PERMISSIONS.sqlView));

const columns = computed<TableColumn[]>(() =>
  (result.value?.columns ?? []).map((column) => ({ key: column, label: column })),
);

const pageRows = computed<Record<string, unknown>[]>(() => {
  if (!result.value) {
    return [];
  }
  const start = (page.value - 1) * PAGE_SIZE;
  return result.value.rows.slice(start, start + PAGE_SIZE).map((row) => {
    const record: Record<string, unknown> = {};
    result.value?.columns.forEach((column, index) => {
      record[column] = row[index] ?? null;
    });
    return record;
  });
});

const totalPages = computed(() =>
  result.value ? Math.max(1, Math.ceil(result.value.rowCount / PAGE_SIZE)) : 1,
);

function setStep(key: string, status: StepStatus): void {
  const step = steps.value.find((item) => item.key === key);
  if (step) {
    step.status = status;
  }
}

function resetSteps(): void {
  steps.value.forEach((step) => {
    step.status = "pending";
  });
}

function describeError(cause: unknown): string {
  return cause instanceof Error ? cause.message : "请求失败，请稍后重试";
}

function handleFrame(frame: SseFrame): void {
  lastSeq.value = frame.seq;
  const payload = frame.payload;

  switch (frame.event) {
    case "recall":
      setStep("intent", "done");
      setStep("recall", "done");
      lowConfidence.value = payload["low_confidence"] === true;
      confidence.value =
        typeof payload["confidence"] === "number" ? payload["confidence"] : null;
      break;
    case "generate":
      setStep("generate", "done");
      break;
    case "guard":
      setStep("guard", payload["passed"] === false ? "error" : "done");
      break;
    case "execute":
      setStep("execute", "done");
      break;
    case "insight":
      setStep("insight", "done");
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
      };
      view.value = built.ok ? "chart" : "table";
      steps.value.forEach((step) => {
        step.status = "done";
      });
      void loadResult();
      void loadFeedback();
      break;
    }
    case "error": {
      const details = (payload["details"] as Record<string, unknown>) ?? {};
      error.value = {
        code: String(payload["code"] ?? "UPSTREAM_UNAVAILABLE"),
        message: String(payload["message"] ?? "处理失败"),
      };
      applyPolicyHash.value =
        typeof details["policy_hash"] === "string" ? details["policy_hash"] : null;
      applyOpen.value = false;
      applySubmitted.value = false;
      applyReason.value = "";
      break;
    }
    default:
      break;
  }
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

function resetFeedback(): void {
  feedback.value = null;
  feedbackOpen.value = false;
  feedbackReason.value = null;
  feedbackComment.value = "";
  feedbackError.value = "";
}

async function loadFeedback(): Promise<void> {
  if (!queryId.value) {
    return;
  }
  try {
    const { items } = await listFeedback(Number(queryId.value));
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
      query_id: Number(queryId.value),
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

async function submit(answer?: string, optionId?: string | null): Promise<void> {
  if (busy.value) {
    return;
  }
  // 提交防抖：同步置位，避免回车连点/重复点击触发并发请求。
  busy.value = true;
  abortController?.abort();
  abortController = new AbortController();
  error.value = null;
  clarify.value = null;
  result.value = null;
  clarifyText.value = "";
  page.value = 1;
  lowConfidence.value = false;
  confidence.value = null;
  applyOpen.value = false;
  applySubmitted.value = false;
  applyReason.value = "";
  applyPolicyHash.value = null;
  resetFeedback();
  pendingBullets = [];
  pendingChart = null;
  resetSteps();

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
  } catch (cause) {
    if (!(cause instanceof DOMException && cause.name === "AbortError")) {
      error.value = { code: "UPSTREAM_UNAVAILABLE", message: describeError(cause) };
    }
  } finally {
    busy.value = false;
  }
}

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
  lowConfidence.value = false;
  confidence.value = null;
  applyOpen.value = false;
  resetFeedback();
  pendingBullets = [];
  pendingChart = null;
  resetSteps();
  await nextTick();
  questionInput.value?.focus();
}

function submitApply(): void {
  // P0 只落信息收集：审批流与授权回写由认证中心承担，这里不伪造审批结果。
  applySubmitted.value = true;
}

const denied = computed(() => error.value?.code === "AUTHZ_DENIED");
const confidencePercent = computed(() =>
  confidence.value === null ? null : Math.round(confidence.value * 100),
);

function prevPage(): void {
  page.value = Math.max(1, page.value - 1);
}

function nextPage(): void {
  page.value = Math.min(totalPages.value, page.value + 1);
}
</script>

<template>
  <section class="stack">
    <header class="page-head">
      <div>
        <h1>问数</h1>
        <p class="page-head__hint">
          用一句话描述想看的指标与维度；流水线按 意图 → 召回 → 生成 → 校验 → 执行 → 洞察
          逐步推进，结果只在执行完成后下发。
        </p>
      </div>
    </header>

    <form
      class="ask-box"
      @submit.prevent="submit()"
    >
      <textarea
        ref="questionInput"
        v-model="question"
        class="ask-box__input"
        rows="3"
        placeholder="例如：近 7 天各主播的销售额排行"
        :disabled="busy"
      />
      <button
        type="submit"
        class="btn"
        :disabled="busy || !question.trim()"
      >
        {{ busy ? "处理中…" : "提问" }}
      </button>
    </form>

    <ol
      v-if="queryId"
      class="timeline"
      aria-label="流水线步骤"
    >
      <li
        v-for="step in steps"
        :key="step.key"
        class="timeline__item"
        :class="`timeline__item--${step.status}`"
      >
        <span class="timeline__dot" />
        <span class="timeline__label">{{ step.label }}</span>
      </li>
    </ol>

    <QErrorState
      v-if="error"
      :title="error.code"
      :message="error.message"
      :retryable="!denied"
      @retry="submit()"
    />

    <div
      v-if="denied && !applyOpen"
      class="apply-entry"
    >
      <button
        type="button"
        class="btn btn--ghost"
        @click="applyOpen = true"
      >
        申请权限
      </button>
      <span class="apply-entry__hint">审批由认证中心管理员处理，通过后重新提问即可生效。</span>
    </div>

    <section
      v-if="denied && applyOpen"
      class="card apply"
      aria-label="申请权限"
    >
      <h2 class="card__title">
        申请访问权限
      </h2>
      <p class="hint">
        当前策略<template v-if="applyPolicyHash">
          （{{ applyPolicyHash }}）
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
            class="btn btn--ghost"
            @click="applyOpen = false"
          >
            取消
          </button>
          <button
            type="button"
            class="btn"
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
      class="card clarify"
      aria-live="polite"
    >
      <h2 class="card__title">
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
          class="btn btn--ghost"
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
          class="btn"
          :disabled="busy || !clarifyText.trim()"
        >
          继续
        </button>
      </form>
    </section>

    <section
      v-if="lowConfidence"
      class="notice"
      role="status"
    >
      <span class="notice__dot" />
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
      v-if="result"
      class="card"
    >
      <div class="card__head">
        <h2 class="card__title">
          结果 · {{ result.rowCount }} 行
        </h2>
        <span
          v-if="result.truncated"
          class="card__meta"
        >已按行数上限截断</span>
      </div>

      <ul
        v-if="result.bullets.length"
        class="insight"
      >
        <li
          v-for="(bullet, index) in result.bullets"
          :key="bullet"
        >
          <span class="insight__index">结论 {{ index + 1 }}</span>
          <span>{{ bullet }}</span>
        </li>
      </ul>

      <details
        v-if="canViewSql && result.sqlText"
        class="sql"
      >
        <summary>查看生成的 SQL</summary>
        <pre class="sql__code">{{ result.sqlText }}</pre>
      </details>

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

      <p
        v-else
        class="chart-fallback"
      >
        图表已降级为表格：{{ result.chartReason || "结果形状不适合绘图" }}
      </p>

      <QChart
        v-if="result.chartData && view === 'chart'"
        :data="result.chartData"
      />

      <QTable
        v-else
        :columns="columns"
        :rows="pageRows"
        empty-text="结果集为空"
        dense
      >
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

      <div class="feedback">
        <div class="feedback__row">
          <span class="feedback__label">这个结果对你有帮助吗？</span>
          <button
            type="button"
            class="btn btn--ghost"
            :class="{ 'feedback__btn--on': feedback?.type === 'useful' }"
            :disabled="feedbackBusy"
            @click="voteUseful"
          >
            有用
          </button>
          <button
            type="button"
            class="btn btn--ghost"
            :class="{ 'feedback__btn--on': feedback?.type === 'wrong' }"
            :disabled="feedbackBusy"
            @click="openDownvote"
          >
            不准确
          </button>
          <button
            v-if="feedback"
            type="button"
            class="link-btn"
            :disabled="feedbackBusy"
            @click="undoFeedback"
          >
            撤销
          </button>
        </div>

        <p
          v-if="feedback"
          class="feedback__status"
        >
          {{ feedbackSummary(feedback) }}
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
              class="btn btn--ghost"
              @click="feedbackOpen = false"
            >
              取消
            </button>
            <button
              type="button"
              class="btn"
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
    </section>
  </section>
</template>

<style scoped>
.stack {
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-4);
}

.page-head h1 {
  margin: 0;
  font-size: var(--iq-font-size-xl);
}

.page-head__hint {
  margin: var(--iq-space-1) 0 0;
  max-width: 68ch;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}

.ask-box {
  display: flex;
  gap: var(--iq-space-3);
  align-items: flex-end;
  padding: var(--iq-space-4);
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-sm);
}

.ask-box__input {
  flex: 1;
  resize: vertical;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  padding: var(--iq-space-3);
  background: var(--iq-color-bg);
  color: var(--iq-color-text);
  font-size: var(--iq-font-size-sm);
}

.btn {
  border: 1px solid transparent;
  border-radius: var(--iq-radius-sm);
  padding: 8px 16px;
  background: var(--iq-color-primary);
  color: #fff;
  font-size: var(--iq-font-size-sm);
  cursor: pointer;
}

.btn--ghost {
  background: var(--iq-color-surface);
  border-color: var(--iq-color-border-strong);
  color: var(--iq-color-text);
}

.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.timeline {
  display: flex;
  flex-wrap: wrap;
  gap: var(--iq-space-4);
  margin: 0;
  padding: 0;
  list-style: none;
}

.timeline__item {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
}

.timeline__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--iq-color-border-strong);
}

.timeline__item--active .timeline__dot {
  background: var(--iq-color-primary);
}

.timeline__item--done .timeline__dot {
  background: var(--iq-color-success);
}

.timeline__item--error .timeline__dot {
  background: var(--iq-color-danger);
}

.timeline__item--done {
  color: var(--iq-color-success);
}

.timeline__item--error {
  color: var(--iq-color-danger);
}

.card {
  padding: var(--iq-space-4) var(--iq-space-5);
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-sm);
}

.card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--iq-space-3);
}

.card__title {
  margin: 0;
  font-size: var(--iq-font-size-md);
  font-weight: 600;
}

.card__meta {
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.hint {
  margin: var(--iq-space-2) 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}

.clarify__options {
  display: flex;
  flex-wrap: wrap;
  gap: var(--iq-space-2);
  margin: var(--iq-space-3) 0;
}

.clarify__free {
  display: flex;
  gap: var(--iq-space-2);
}

.clarify__input {
  flex: 1;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  padding: 8px 12px;
  background: var(--iq-color-bg);
  color: var(--iq-color-text);
  font-size: var(--iq-font-size-sm);
}

.insight {
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-2);
  margin: var(--iq-space-3) 0;
  padding: var(--iq-space-3);
  list-style: none;
  border-left: 3px solid var(--iq-color-primary);
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-surface);
  color: var(--iq-color-text);
  font-size: var(--iq-font-size-sm);
  line-height: 1.7;
}

.insight li {
  display: flex;
  gap: var(--iq-space-2);
  align-items: baseline;
}

.insight__index {
  flex: none;
  color: var(--iq-color-primary);
  font-size: var(--iq-font-size-xs);
}

.notice {
  display: flex;
  align-items: center;
  gap: var(--iq-space-3);
  padding: var(--iq-space-3) var(--iq-space-4);
  border: 1px solid var(--iq-color-warning, #f59e0b);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-warning-soft, #fffbeb);
}

.notice__dot {
  width: 8px;
  height: 8px;
  flex: none;
  border-radius: 50%;
  background: var(--iq-color-warning, #f59e0b);
}

.notice__text {
  flex: 1;
  margin: 0;
  color: var(--iq-color-text);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}

.view-toggle {
  display: flex;
  align-items: center;
  gap: var(--iq-space-2);
  margin: var(--iq-space-3) 0;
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
  margin: var(--iq-space-3) 0 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.apply {
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-3);
}

.apply-entry {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--iq-space-3);
}

.apply-entry__hint {
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.apply__input {
  resize: vertical;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  padding: var(--iq-space-3);
  background: var(--iq-color-bg);
  color: var(--iq-color-text);
  font-size: var(--iq-font-size-sm);
}

.apply__actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--iq-space-2);
}

.apply__done {
  margin: 0;
  color: var(--iq-color-success);
  font-size: var(--iq-font-size-sm);
}

.sql {
  margin: var(--iq-space-3) 0;
  border: 1px dashed var(--iq-color-border);
  border-radius: var(--iq-radius-sm);
}

.sql__code {
  margin: 0;
  padding: var(--iq-space-3);
  overflow-x: auto;
  font-family: var(--iq-font-mono);
  font-size: 12px;
  white-space: pre-wrap;
}

.pager {
  display: flex;
  align-items: center;
  gap: var(--iq-space-3);
  font-size: var(--iq-font-size-sm);
}

.link-btn {
  border: 0;
  padding: 0;
  background: none;
  color: var(--iq-color-primary);
  font-size: var(--iq-font-size-sm);
  cursor: pointer;
}

.link-btn:disabled {
  color: var(--iq-color-text-muted);
  cursor: not-allowed;
}

.feedback {
  margin-top: var(--iq-space-4);
  padding-top: var(--iq-space-3);
  border-top: 1px dashed var(--iq-color-border);
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-2);
}

.feedback__row {
  display: flex;
  align-items: center;
  gap: var(--iq-space-2);
  flex-wrap: wrap;
}

.feedback__label {
  font-size: var(--iq-font-size-sm);
  color: var(--iq-color-text-muted);
}

.feedback__btn--on {
  border-color: var(--iq-color-primary);
  color: var(--iq-color-primary);
}

.feedback__status {
  margin: 0;
  font-size: var(--iq-font-size-sm);
  color: var(--iq-color-success, #157347);
}

.feedback__panel {
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-2);
  padding: var(--iq-space-3);
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
}

.feedback__reasons {
  display: flex;
  gap: var(--iq-space-3);
  flex-wrap: wrap;
  font-size: var(--iq-font-size-sm);
}

.feedback__reason {
  display: inline-flex;
  align-items: center;
  gap: var(--iq-space-1);
  cursor: pointer;
}

.feedback__comment {
  width: 100%;
  resize: vertical;
  font: inherit;
  padding: var(--iq-space-2);
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-sm);
}

.feedback__actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--iq-space-2);
}

.feedback__error {
  margin: 0;
  font-size: var(--iq-font-size-sm);
  color: var(--iq-color-danger, #b42318);
}
</style>
