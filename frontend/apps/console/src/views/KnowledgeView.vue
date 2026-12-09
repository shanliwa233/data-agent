<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";

import {
  ApiError,
  createSample,
  deleteTerm,
  listKnowledgeDatasources,
  listSamples,
  listTerms,
  rebuildRecallIndex,
  recallStatus,
  saveTerm,
  validateSample,
} from "@insightql/api";
import type {
  RecallIndex,
  SampleQa,
  SampleQaCreate,
  SampleValidation,
  SemanticDatasource,
  Term,
  TermCreate,
  TermTargetType,
} from "@insightql/api";
import { QEmptyState, QErrorState, QStatusTag } from "@insightql/ui";

import { formatDateTime } from "../utils/format";

const tab = ref<"terms" | "samples">("terms");

const datasources = ref<SemanticDatasource[]>([]);
const datasourceId = ref<number | null>(null);

const terms = ref<Term[]>([]);
const samples = ref<SampleQa[]>([]);
const keyword = ref("");
const tableFilter = ref("");

const loading = ref(false);
const busy = ref(false);
const failure = ref("");
const notice = ref("");

const recall = ref<RecallIndex | null>(null);
const recallBusy = ref(false);
const recallNotice = ref("");

const selectedDatasource = computed(
  () => datasources.value.find((item) => item.id === datasourceId.value) ?? null,
);

const termForm = ref<{
  word: string;
  synonyms: string;
  targetType: TermTargetType;
  targetRef: string;
}>({ word: "", synonyms: "", targetType: "metric", targetRef: "metric:" });

const sampleForm = ref<{ question: string; sql: string; tables: string; difficulty: number }>({
  question: "",
  sql: "",
  tables: "",
  difficulty: 2,
});
const validation = ref<SampleValidation | null>(null);
const validationErrors = computed(() => validation.value?.errors ?? []);
const validationTables = computed(() => validation.value?.tables ?? []);

const targetPlaceholder = computed(() => {
  if (termForm.value.targetType === "metric") {
    return "metric:gmv_paid";
  }
  if (termForm.value.targetType === "table") {
    return "table:dws_live_session_stat";
  }
  return "column:dim_user.region";
});

function describeError(cause: unknown): string {
  if (cause instanceof ApiError) {
    const errors = cause.details["errors"];
    if (Array.isArray(errors) && errors.length) {
      return errors.map((item) => String(item)).join("；");
    }
    return cause.message;
  }
  return cause instanceof Error ? cause.message : "操作失败，请稍后重试";
}

async function loadDatasources(): Promise<void> {
  try {
    datasources.value = await listKnowledgeDatasources();
    datasourceId.value = datasources.value[0]?.id ?? null;
    await loadRecall();
  } catch (cause) {
    failure.value = `数据源加载失败：${describeError(cause)}`;
  }
}

async function loadRecall(): Promise<void> {
  const code = selectedDatasource.value?.code;
  if (!code) {
    return;
  }
  try {
    recall.value = await recallStatus(code);
  } catch (cause) {
    recallNotice.value = `召回索引状态读取失败：${describeError(cause)}`;
  }
}

async function rebuildRecall(): Promise<void> {
  const code = selectedDatasource.value?.code;
  if (!code) {
    return;
  }
  recallBusy.value = true;
  recallNotice.value = "";
  try {
    recall.value = await rebuildRecallIndex(code);
    recallNotice.value = `索引已重建：${recall.value.tables} 表 / ${recall.value.columns} 列 / ${recall.value.examples} 样例，耗时 ${recall.value.duration_ms}ms`;
  } catch (cause) {
    recallNotice.value = `重建失败：${describeError(cause)}`;
  } finally {
    recallBusy.value = false;
  }
}

async function loadTerms(): Promise<void> {
  if (datasourceId.value === null) {
    return;
  }
  loading.value = true;
  failure.value = "";
  try {
    terms.value = await listTerms(datasourceId.value, keyword.value.trim() || undefined);
  } catch (cause) {
    failure.value = `术语加载失败：${describeError(cause)}`;
  } finally {
    loading.value = false;
  }
}

async function loadSamples(): Promise<void> {
  if (datasourceId.value === null) {
    return;
  }
  loading.value = true;
  failure.value = "";
  try {
    samples.value = await listSamples(
      datasourceId.value,
      tableFilter.value.trim() || undefined,
    );
  } catch (cause) {
    failure.value = `样例加载失败：${describeError(cause)}`;
  } finally {
    loading.value = false;
  }
}

async function reload(): Promise<void> {
  if (tab.value === "terms") {
    await loadTerms();
  } else {
    await loadSamples();
  }
}

function fillTerm(term: Term): void {
  termForm.value = {
    word: term.word,
    synonyms: term.synonyms.join("、"),
    targetType: term.target_type,
    targetRef: term.target_ref,
  };
}

function resetTerm(): void {
  termForm.value = { word: "", synonyms: "", targetType: "metric", targetRef: "metric:" };
}

async function submitTerm(): Promise<void> {
  if (datasourceId.value === null) {
    return;
  }
  if (!termForm.value.word.trim()) {
    failure.value = "标准词不能为空";
    return;
  }
  busy.value = true;
  failure.value = "";
  notice.value = "";
  const payload: TermCreate = {
    datasource_id: datasourceId.value,
    word: termForm.value.word.trim(),
    synonyms: termForm.value.synonyms
      .split(/[、,，\n]/)
      .map((item) => item.trim())
      .filter(Boolean),
    target_type: termForm.value.targetType,
    target_ref: termForm.value.targetRef.trim(),
    status: 1,
  };
  try {
    const saved = await saveTerm(payload);
    notice.value = `已保存「${saved.word}」→ ${saved.target_ref}`;
    resetTerm();
    await loadTerms();
  } catch (cause) {
    failure.value = `保存术语失败：${describeError(cause)}`;
  } finally {
    busy.value = false;
  }
}

async function removeTerm(term: Term): Promise<void> {
  if (datasourceId.value === null) {
    return;
  }
  if (!window.confirm(`删除术语「${term.word}」？同义词将不再参与归一。`)) {
    return;
  }
  busy.value = true;
  try {
    await deleteTerm(datasourceId.value, term.word);
    notice.value = `已删除「${term.word}」`;
    await loadTerms();
  } catch (cause) {
    failure.value = `删除术语失败：${describeError(cause)}`;
  } finally {
    busy.value = false;
  }
}

function samplePayload(): SampleQaCreate | null {
  if (datasourceId.value === null) {
    return null;
  }
  return {
    datasource_id: datasourceId.value,
    question: sampleForm.value.question.trim(),
    sql_text: sampleForm.value.sql.trim(),
    tables: sampleForm.value.tables
      .split(/[、,，\s]+/)
      .map((item) => item.trim())
      .filter(Boolean),
    difficulty: sampleForm.value.difficulty,
    source: "manual",
  };
}

async function checkSample(): Promise<void> {
  const payload = samplePayload();
  if (!payload) {
    return;
  }
  busy.value = true;
  failure.value = "";
  validation.value = null;
  try {
    validation.value = await validateSample(payload);
  } catch (cause) {
    failure.value = `校验失败：${describeError(cause)}`;
  } finally {
    busy.value = false;
  }
}

async function submitSample(): Promise<void> {
  const payload = samplePayload();
  if (!payload) {
    return;
  }
  busy.value = true;
  failure.value = "";
  notice.value = "";
  try {
    await createSample(payload);
    notice.value = "样例已入库，召回时按选表结果过滤";
    sampleForm.value = { question: "", sql: "", tables: "", difficulty: 2 };
    validation.value = null;
    await loadSamples();
  } catch (cause) {
    failure.value = `导入失败：${describeError(cause)}`;
  } finally {
    busy.value = false;
  }
}

watch(datasourceId, () => {
  void reload();
});

watch(tab, () => {
  validation.value = null;
  void reload();
});

onMounted(async () => {
  await loadDatasources();
});
</script>

<template>
  <section class="stack">
    <header class="page-head">
      <div>
        <h1>知识库</h1>
        <p class="page-head__hint">
          术语负责把「成交额」「带货额」归到同一个指标；样例是问句与标准 SQL 的配对，导入前必须先过校验，
          引用未声明表的 SQL 不会进库。
        </p>
      </div>
      <div class="page-head__actions">
        <select
          v-if="datasources.length"
          v-model.number="datasourceId"
          class="select"
        >
          <option
            v-for="item in datasources"
            :key="item.id"
            :value="item.id"
          >
            {{ item.name }} · {{ item.code }}
          </option>
        </select>
        <button
          type="button"
          class="btn btn--ghost"
          :disabled="loading"
          @click="reload"
        >
          {{ loading ? "刷新中…" : "刷新" }}
        </button>
      </div>
    </header>

    <div class="tabs">
      <button
        type="button"
        class="tab"
        :class="{ 'tab--active': tab === 'terms' }"
        @click="tab = 'terms'"
      >
        术语与同义词
      </button>
      <button
        type="button"
        class="tab"
        :class="{ 'tab--active': tab === 'samples' }"
        @click="tab = 'samples'"
      >
        Few-shot 样例
      </button>
    </div>

    <section class="recall-bar">
      <div>
        <strong>召回索引</strong>
        <span
          v-if="recall"
          class="recall-meta"
        >
          {{ recall.tables }} 表 / {{ recall.columns }} 列 / {{ recall.examples }} 样例 /
          {{ recall.values }} 值 · {{ recall.embedder }} · {{ recall.vector_store }} ·
          {{ formatDateTime(recall.built_at) }} · {{ recall.duration_ms }}ms
        </span>
        <span
          v-else
          class="recall-meta"
        >尚未建库，首次提问会按需构建</span>
      </div>
      <div class="recall-actions">
        <button
          type="button"
          class="btn btn--ghost"
          :disabled="recallBusy"
          @click="loadRecall"
        >
          刷新状态
        </button>
        <button
          type="button"
          class="btn"
          :disabled="recallBusy"
          @click="rebuildRecall"
        >
          {{ recallBusy ? "重建中…" : "全量重建" }}
        </button>
      </div>
    </section>
    <p
      v-if="recallNotice"
      class="recall-notice"
    >
      {{ recallNotice }}
    </p>

    <p
      v-if="notice"
      class="banner banner--ok"
      role="status"
    >
      {{ notice }}
    </p>
    <p
      v-if="failure"
      class="banner banner--error"
      role="alert"
    >
      {{ failure }}
    </p>

    <template v-if="tab === 'terms'">
      <div class="split">
        <div class="table-wrap">
          <div class="table-head">
            <input
              v-model="keyword"
              class="input"
              placeholder="按标准词、同义词或指向检索"
              @keyup.enter="loadTerms"
            >
            <button
              type="button"
              class="btn btn--ghost"
              :disabled="loading"
              @click="loadTerms"
            >
              检索
            </button>
          </div>

          <QErrorState
            v-if="failure && !terms.length"
            title="术语加载失败"
            :message="failure"
            @retry="loadTerms"
          />
          <QEmptyState
            v-else-if="!terms.length && !loading"
            title="还没有术语"
            description="先从最高频的 20 个口语词开始：标准词 + 同义词 + 指向指标/字段/表。"
          />
          <table
            v-else
            class="table"
          >
            <thead>
              <tr>
                <th>标准词</th>
                <th>同义词</th>
                <th>指向</th>
                <th>状态</th>
                <th />
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="item in terms"
                :key="item.id"
              >
                <td>
                  <strong>{{ item.word }}</strong>
                </td>
                <td>
                  <span class="chips">
                    <span
                      v-for="synonym in item.synonyms"
                      :key="synonym"
                      class="chip"
                    >{{ synonym }}</span>
                    <span
                      v-if="!item.synonyms.length"
                      class="muted"
                    >—</span>
                  </span>
                </td>
                <td><code>{{ item.target_ref }}</code></td>
                <td>
                  <QStatusTag
                    :tone="item.status === 1 ? 'success' : 'neutral'"
                    :label="item.status === 1 ? '生效' : '停用'"
                  />
                </td>
                <td class="cell-actions">
                  <button
                    type="button"
                    class="link-btn"
                    @click="fillTerm(item)"
                  >
                    编辑
                  </button>
                  <button
                    type="button"
                    class="link-btn link-btn--danger"
                    :disabled="busy"
                    @click="removeTerm(item)"
                  >
                    删除
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <form
          class="card form"
          @submit.prevent="submitTerm"
        >
          <h2>{{ termForm.word ? "编辑术语" : "新增术语" }}</h2>
          <label class="field">
            <span>标准词</span>
            <input
              v-model="termForm.word"
              class="input"
              placeholder="支付GMV"
            >
          </label>
          <label class="field">
            <span>同义词（顿号或逗号分隔）</span>
            <input
              v-model="termForm.synonyms"
              class="input"
              placeholder="成交额、带货额、GMV"
            >
          </label>
          <label class="field">
            <span>指向类型</span>
            <select
              v-model="termForm.targetType"
              class="input"
            >
              <option value="metric">指标</option>
              <option value="column">字段</option>
              <option value="table">表</option>
            </select>
          </label>
          <label class="field">
            <span>指向引用</span>
            <input
              v-model="termForm.targetRef"
              class="input"
              :placeholder="targetPlaceholder"
            >
          </label>
          <p class="hint">
            保存时会去重、去空白，并校验指向对象确实在当前生效的 MDL 里；指向指标才能影响模型路由。
          </p>
          <div class="form__actions">
            <button
              type="button"
              class="btn btn--ghost"
              :disabled="busy"
              @click="resetTerm"
            >
              清空
            </button>
            <button
              type="submit"
              class="btn"
              :disabled="busy"
            >
              {{ busy ? "保存中…" : "保存术语" }}
            </button>
          </div>
        </form>
      </div>
    </template>

    <template v-else>
      <div class="split">
        <div class="table-wrap">
          <div class="table-head">
            <input
              v-model="tableFilter"
              class="input"
              placeholder="按涉及表过滤，如 dws_live_session_stat"
              @keyup.enter="loadSamples"
            >
            <button
              type="button"
              class="btn btn--ghost"
              :disabled="loading"
              @click="loadSamples"
            >
              过滤
            </button>
          </div>

          <QEmptyState
            v-if="!samples.length && !loading"
            title="还没有样例"
            description="从 3 条单表问题开始，再补多表与带口径的样例；导入前会先跑 SQL 校验。"
          />
          <table
            v-else
            class="table"
          >
            <thead>
              <tr>
                <th>问题</th>
                <th>涉及表</th>
                <th>难度</th>
                <th>来源</th>
                <th>导入时间</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="item in samples"
                :key="item.id"
              >
                <td>
                  <p class="cell-title">
                    {{ item.question }}
                  </p>
                  <code class="cell-sql">{{ item.sql_text }}</code>
                </td>
                <td>
                  <span class="chips">
                    <span
                      v-for="table in item.tables"
                      :key="table"
                      class="chip"
                    >{{ table }}</span>
                  </span>
                </td>
                <td>{{ ["", "单表", "多表", "多表+口径"][item.difficulty] ?? item.difficulty }}</td>
                <td>{{ item.source === "feedback" ? "纠错沉淀" : "人工录入" }}</td>
                <td>{{ formatDateTime(item.created_at) }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <form
          class="card form"
          @submit.prevent="submitSample"
        >
          <h2>导入样例</h2>
          <label class="field">
            <span>问题</span>
            <input
              v-model="sampleForm.question"
              class="input"
              placeholder="上周华东大区各主播的支付 GMV"
            >
          </label>
          <label class="field">
            <span>标准 SQL</span>
            <textarea
              v-model="sampleForm.sql"
              class="input input--area"
              rows="6"
              spellcheck="false"
              placeholder="select anchor_name, sum(gmv) ..."
            />
          </label>
          <label class="field">
            <span>涉及表（空格或逗号分隔）</span>
            <input
              v-model="sampleForm.tables"
              class="input"
              placeholder="ads_anchor_rank_day dim_anchor"
            >
          </label>
          <label class="field">
            <span>难度</span>
            <select
              v-model.number="sampleForm.difficulty"
              class="input"
            >
              <option :value="1">1 单表</option>
              <option :value="2">2 多表</option>
              <option :value="3">3 多表加口径与时间窗</option>
            </select>
          </label>

          <div
            v-if="validation"
            class="validation"
            :class="validation.ok ? 'validation--ok' : 'validation--bad'"
          >
            <p class="validation__title">
              {{ validation.ok ? "校验通过，可以导入" : "校验未通过" }}
            </p>
            <ul v-if="validationErrors.length">
              <li
                v-for="error in validationErrors"
                :key="error"
              >
                {{ error }}
              </li>
            </ul>
            <p
              v-if="validationTables.length"
              class="hint"
            >
              解析到已声明表：{{ validationTables.join("、") }}
            </p>
          </div>

          <div class="form__actions">
            <button
              type="button"
              class="btn btn--ghost"
              :disabled="busy"
              @click="checkSample"
            >
              仅校验
            </button>
            <button
              type="submit"
              class="btn"
              :disabled="busy"
            >
              {{ busy ? "处理中…" : "校验并导入" }}
            </button>
          </div>
        </form>
      </div>
    </template>
  </section>
</template>

<style scoped>
.stack {
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-4);
}

.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--iq-space-4);
}

.page-head h1 {
  margin: 0;
  font-size: var(--iq-font-size-xl);
}

.page-head__hint {
  margin: var(--iq-space-1) 0 0;
  max-width: 72ch;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}

.page-head__actions {
  display: flex;
  align-items: center;
  gap: var(--iq-space-2);
}

.select {
  padding: 7px 10px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-surface);
  font-size: var(--iq-font-size-sm);
}

.tabs {
  display: flex;
  gap: var(--iq-space-2);
  padding: 4px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-surface);
  width: fit-content;
}

.recall-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--iq-space-3);
  padding: 10px 14px;
  border: 1px dashed var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-surface);
  font-size: var(--iq-font-size-sm);
}

.recall-meta {
  margin-left: 10px;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.recall-actions {
  display: flex;
  gap: var(--iq-space-2);
}

.recall-notice {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.tab {
  border: 0;
  border-radius: var(--iq-radius-sm);
  padding: 6px 14px;
  background: none;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  cursor: pointer;
}

.tab--active {
  background: var(--iq-color-primary-soft);
  color: var(--iq-color-primary);
  font-weight: 600;
}

.banner {
  margin: 0;
  padding: 8px 12px;
  border-radius: var(--iq-radius-sm);
  font-size: var(--iq-font-size-sm);
}

.banner--ok {
  background: var(--iq-color-success-soft);
  color: var(--iq-color-success);
}

.banner--error {
  background: var(--iq-color-danger-soft);
  color: var(--iq-color-danger);
}

.split {
  display: grid;
  grid-template-columns: minmax(0, 1.6fr) minmax(300px, 0.9fr);
  gap: var(--iq-space-4);
  align-items: start;
}

.table-wrap {
  overflow: hidden;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-sm);
}

.table-head {
  display: flex;
  gap: var(--iq-space-2);
  padding: var(--iq-space-3);
  border-bottom: 1px solid var(--iq-color-border);
}

.table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--iq-font-size-sm);
}

.table th,
.table td {
  padding: var(--iq-space-3);
  border-bottom: 1px solid var(--iq-color-border);
  text-align: left;
  vertical-align: top;
}

.table th {
  background: var(--iq-color-surface-muted);
  color: var(--iq-color-text-muted);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.03em;
  text-transform: uppercase;
}

.table tbody tr:last-child td {
  border-bottom: 0;
}

.cell-title {
  margin: 0 0 4px;
  font-weight: 600;
}

.cell-sql {
  display: block;
  max-width: 46ch;
  overflow: hidden;
  color: var(--iq-color-text-muted);
  font-family: var(--iq-font-mono);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cell-actions {
  display: flex;
  flex-direction: column;
  gap: 6px;
  align-items: flex-end;
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.chip {
  padding: 1px 8px;
  border-radius: var(--iq-radius-pill);
  background: var(--iq-color-neutral-soft);
  color: var(--iq-color-neutral);
  font-size: 11px;
}

.muted {
  color: var(--iq-color-text-muted);
}

code {
  font-family: var(--iq-font-mono);
  font-size: 12px;
}

.card {
  padding: var(--iq-space-4);
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-sm);
}

.form {
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-3);
}

.form h2 {
  margin: 0;
  font-size: var(--iq-font-size-md);
}

.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: var(--iq-font-size-xs);
  color: var(--iq-color-text-muted);
}

.input {
  width: 100%;
  padding: 8px 10px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-surface);
  color: var(--iq-color-text);
  font-size: var(--iq-font-size-sm);
  font-family: inherit;
}

.input--area {
  font-family: var(--iq-font-mono);
  font-size: 12px;
  line-height: 1.6;
  resize: vertical;
}

.hint {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
  line-height: 1.6;
}

.form__actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--iq-space-2);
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

.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.btn--ghost {
  background: var(--iq-color-surface);
  border-color: var(--iq-color-border-strong);
  color: var(--iq-color-text);
}

.link-btn {
  border: 0;
  padding: 0;
  background: none;
  color: var(--iq-color-primary);
  font-size: var(--iq-font-size-sm);
  cursor: pointer;
}

.link-btn--danger {
  color: var(--iq-color-danger);
}

.validation {
  padding: var(--iq-space-3);
  border-radius: var(--iq-radius-sm);
  font-size: var(--iq-font-size-xs);
}

.validation--ok {
  background: var(--iq-color-success-soft);
  color: var(--iq-color-success);
}

.validation--bad {
  background: var(--iq-color-danger-soft);
  color: var(--iq-color-danger);
}

.validation__title {
  margin: 0 0 4px;
  font-weight: 600;
}

.validation ul {
  margin: 0;
  padding-left: 18px;
}

@media (max-width: 1100px) {
  .split {
    grid-template-columns: 1fr;
  }

  .page-head {
    flex-direction: column;
  }
}
</style>