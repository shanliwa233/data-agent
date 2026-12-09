<script setup lang="ts">
import { computed, onUnmounted, ref } from "vue";

import { askQuestion, getQuery, streamAsk, submitClarify } from "@insightql/api";
import type { QueryCell, SseFrame } from "@insightql/api";
import { PERMISSIONS, useSessionStore } from "@insightql/auth";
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
}

const session = useSessionStore();

const question = ref("");
const busy = ref(false);
const queryId = ref<string | null>(null);
const lastSeq = ref(0);
const clarifyText = ref("");
const page = ref(1);
let abortController: AbortController | null = null;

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
      if (result.value) {
        result.value.bullets = (payload["bullets"] as string[]) ?? [];
      }
      break;
    case "clarify":
      clarify.value = {
        question: String(payload["question"] ?? "请补充问题"),
        options: (payload["options"] as string[]) ?? [],
        missing: (payload["missing"] as string[]) ?? [],
        round: Number(payload["round"] ?? 1),
      };
      break;
    case "done":
      result.value = {
        columns: (payload["columns"] as string[]) ?? [],
        rows: (payload["rows"] as QueryCell[][]) ?? [],
        rowCount: Number(payload["row_count"] ?? 0),
        truncated: Boolean(payload["truncated"]),
        sqlText: null,
        bullets: result.value?.bullets ?? [],
      };
      steps.value.forEach((step) => {
        step.status = "done";
      });
      void loadResult();
      break;
    case "error":
      error.value = {
        code: String(payload["code"] ?? "UPSTREAM_UNAVAILABLE"),
        message: String(payload["message"] ?? "处理失败"),
      };
      break;
    default:
      break;
  }
}

async function loadResult(): Promise<void> {
  if (!queryId.value) {
    return;
  }
  try {
    const query = await getQuery(queryId.value);
    if (result.value) {
      result.value.sqlText = query.sql_text;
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
      @retry="submit()"
    />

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
        class="bullets"
      >
        <li
          v-for="bullet in result.bullets"
          :key="bullet"
        >
          {{ bullet }}
        </li>
      </ul>

      <details
        v-if="canViewSql && result.sqlText"
        class="sql"
      >
        <summary>查看生成的 SQL</summary>
        <pre class="sql__code">{{ result.sqlText }}</pre>
      </details>

      <QTable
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

.bullets {
  margin: var(--iq-space-3) 0;
  padding-left: var(--iq-space-4);
  color: var(--iq-color-text);
  font-size: var(--iq-font-size-sm);
  line-height: 1.8;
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
</style>
