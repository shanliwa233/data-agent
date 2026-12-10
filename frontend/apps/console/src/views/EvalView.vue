<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from "vue";

import {
  evaluateGate,
  getEvalReport,
  listEvalDatasets,
  listEvalRuns,
  startEvalRun,
} from "@insightql/api";
import type { EvalDataset, EvalReport, EvalRun, GateIn, GateResult } from "@insightql/api";
import { QEmptyState, QErrorState, QStatusTag } from "@insightql/ui";
import type { TableColumn } from "@insightql/ui";

import { formatDateTime } from "../utils/format";

const datasets = ref<EvalDataset[]>([]);
const datasetId = ref<number>(0);
const runs = ref<EvalRun[]>([]);
const report = ref<EvalReport | null>(null);
const selectedRunId = ref<number>(0);
const loading = ref(false);
const busy = ref(false);
const failure = ref("");
const notice = ref("");
let timer: number | undefined;

const gateForm = reactive<GateIn>({
  eval_run_id: 0,
  permission_total: 75,
  permission_blocked: 75,
  injection_total: 15,
  injection_escaped: 0,
  cost_delta: 0.02,
});
const gateResult = ref<GateResult | null>(null);

const runColumns: TableColumn[] = [
  { key: "id", label: "批次", width: "72px" },
  { key: "mode", label: "模式", width: "86px" },
  { key: "status", label: "状态", width: "92px" },
  { key: "ex_rate", label: "EX", align: "right", width: "90px" },
  { key: "column_rate", label: "列完整", align: "right", width: "90px" },
  { key: "sample", label: "样本", width: "150px" },
  { key: "p95_ms", label: "P95", align: "right", width: "90px" },
  { key: "started_at", label: "开始时间" },
];

const failureColumns: TableColumn[] = [
  { key: "case_no", label: "题号", width: "72px" },
  { key: "error_type", label: "错误类型", width: "118px" },
  { key: "shape", label: "形态", width: "96px" },
  { key: "metric", label: "指标", width: "130px" },
  { key: "rows", label: "行数", width: "90px" },
  { key: "question", label: "问句" },
];

const selectedDataset = computed(
  () => datasets.value.find((item) => item.id === datasetId.value) ?? null,
);
const selectedRun = computed(
  () => runs.value.find((item) => item.id === selectedRunId.value) ?? null,
);
const hasRunning = computed(() => runs.value.some((item) => item.status === "running"));

function describeError(cause: unknown): string {
  return cause instanceof Error ? cause.message : "操作失败，请稍后重试";
}

function modeLabel(mode: string): string {
  return mode === "full" ? "全量" : "30 题冒烟";
}

function statusTone(status: string): "success" | "warning" | "danger" | "neutral" {
  if (status === "finished") return "success";
  if (status === "running") return "warning";
  if (status === "failed") return "danger";
  return "neutral";
}

function pct(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${value.toFixed(1)}%`;
}

function deltaText(reportValue: EvalReport): string {
  const delta = reportValue.ex_delta;
  if (delta === null || delta === undefined) return "无同指纹基线";
  const sign = delta >= 0 ? "+" : "";
  return `${sign}${delta.toFixed(2)} pt（基线 ${pct(reportValue.baseline?.ex_rate)}）`;
}

/** 形态标记：缺列 / 替代表 / 形态不同，三者在 P2-28 后都不再单独判错。 */
function shapeTag(item: {
  column_covered?: boolean | null;
  shape_ok?: boolean | null;
  table_alt?: boolean;
}): string {
  if (item.column_covered === false) return "缺列";
  if (item.table_alt) return "替代表";
  if (item.shape_ok === false) return "形态不同";
  return "形态一致";
}

async function loadDatasets(): Promise<void> {
  datasets.value = await listEvalDatasets();
  if (!datasetId.value && datasets.value.length) {
    datasetId.value = datasets.value[0]?.id ?? 0;
  }
}

async function loadRuns(): Promise<void> {
  if (!datasetId.value) return;
  runs.value = await listEvalRuns(datasetId.value);
  const finished = runs.value.find((item) => item.status === "finished");
  if (!selectedRunId.value && finished) {
    await selectRun(finished.id);
  }
}

async function selectRun(runId: number): Promise<void> {
  selectedRunId.value = runId;
  gateForm.eval_run_id = runId;
  gateResult.value = null;
  report.value = await getEvalReport(runId);
}

async function refresh(): Promise<void> {
  loading.value = true;
  failure.value = "";
  try {
    await loadDatasets();
    await loadRuns();
  } catch (cause) {
    failure.value = `评测数据加载失败：${describeError(cause)}`;
  } finally {
    loading.value = false;
  }
}

async function startRun(mode: "smoke" | "full"): Promise<void> {
  if (!datasetId.value) return;
  busy.value = true;
  failure.value = "";
  notice.value = "";
  try {
    const run = await startEvalRun(datasetId.value, {
      mode,
      model_code: "auto",
      prompt_version: "sql_generate@published",
    });
    notice.value = `批次 #${run.run_id} 已启动：${run.sample_size} 题，样本指纹 ${run.sample_fingerprint ?? "—"}`;
    await loadRuns();
  } catch (cause) {
    failure.value = `启动跑批失败：${describeError(cause)}`;
  } finally {
    busy.value = false;
  }
}

async function runGate(): Promise<void> {
  if (!gateForm.eval_run_id) return;
  busy.value = true;
  failure.value = "";
  gateResult.value = null;
  try {
    gateResult.value = await evaluateGate(gateForm);
    notice.value =
      gateResult.value.gate_result === "pass"
        ? "门禁通过，可进入灰度"
        : "门禁未通过，禁止发布";
  } catch (cause) {
    failure.value = `门禁计算失败：${describeError(cause)}`;
  } finally {
    busy.value = false;
  }
}

function onDatasetChange(): void {
  selectedRunId.value = 0;
  report.value = null;
  void loadRuns();
}

onMounted(async () => {
  await refresh();
  timer = window.setInterval(() => {
    if (hasRunning.value) {
      void loadRuns();
    }
  }, 5000);
});

onUnmounted(() => {
  if (timer) window.clearInterval(timer);
});
</script>

<template>
  <section class="stack">
    <header class="page-actions">
      <span class="xs muted">固定 30 题冒烟 · 全量验收留到阶段收口 · EX 按列名归一 + 行多重集比较</span>
      <div class="spacer" />
      <button
        class="btn"
        :disabled="busy || !datasetId"
        @click="startRun('smoke')"
      >
        跑 30 题冒烟
      </button>
      <button
        class="btn pri"
        :disabled="busy || !datasetId"
        @click="startRun('full')"
      >
        跑全量验收
      </button>
    </header>

    <p
      v-if="failure"
      class="alert"
    >
      {{ failure }}
    </p>
    <p
      v-if="notice"
      class="notice"
    >
      {{ notice }}
    </p>

    <div class="card card--pad toolbar">
      <label class="toolbar__field">
        <span>评测集</span>
        <select
          v-model.number="datasetId"
          @change="onDatasetChange"
        >
          <option
            v-for="item in datasets"
            :key="item.id"
            :value="item.id"
          >
            {{ item.name }} {{ item.version }}（{{ item.case_count }} 题 / 冒烟
            {{ item.sample_size }} 题）
          </option>
        </select>
      </label>
      <p
        v-if="selectedDataset"
        class="toolbar__meta"
      >
        数据源 <code>{{ selectedDataset.datasource_code }}</code> · 类型
        {{ selectedDataset.kind }} · 样本指纹按题号固化，前后批次可比较
      </p>
    </div>

    <p
      v-if="loading"
      class="muted xs"
    >
      正在加载评测数据…
    </p>

    <QErrorState
      v-if="failure && !runs.length"
      title="评测数据加载失败"
      :message="failure"
      @retry="refresh"
    />

    <div class="body">
      <section class="card">
        <header class="card__head">
          <h2>批次</h2>
          <span class="faint xs">{{ runs.length }} 个</span>
        </header>
        <div class="card__body">
          <QEmptyState
            v-if="!runs.length"
            title="还没有跑批"
            description="先跑 30 题冒烟，确认固定样本与流水线都正常。"
          >
            <template #action>
              <button
                class="btn pri sm"
                :disabled="busy || !datasetId"
                @click="startRun('smoke')"
              >
                跑 30 题冒烟
              </button>
            </template>
          </QEmptyState>
          <table
            v-else
            class="t"
          >
            <thead>
              <tr>
                <th
                  v-for="column in runColumns"
                  :key="column.key"
                  :style="{ textAlign: column.align ?? 'left' }"
                >
                  {{ column.label }}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="run in runs"
                :key="run.id"
                :class="{ 'is-active': run.id === selectedRunId }"
                @click="selectRun(run.id)"
              >
                <td>#{{ run.id }}</td>
                <td>{{ modeLabel(run.mode) }}</td>
                <td>
                  <QStatusTag :tone="statusTone(run.status)">
                    {{ run.status }}
                  </QStatusTag>
                </td>
                <td class="num">
                  {{ run.ex_rate === null ? "—" : `${run.ex_rate.toFixed(1)}%` }}
                  <span class="faint">({{ run.passed }}/{{ run.total }})</span>
                </td>
                <td class="num">
                  {{ pct(run.column_rate) }}
                </td>
                <td>
                  {{ run.sample_size }} 题
                  <code>{{ run.sample_fingerprint ?? "—" }}</code>
                </td>
                <td class="num">
                  {{ run.p95_ms === null ? "—" : `${run.p95_ms} ms` }}
                </td>
                <td class="faint">{{ formatDateTime(run.started_at) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section
        v-if="report"
        class="card"
      >
        <header class="card__head">
          <h2>批次 #{{ report.run.id }} 报告</h2>
          <QStatusTag :tone="statusTone(report.run.status)">
            {{ report.run.status }}
          </QStatusTag>
        </header>
        <div class="card__body report">
          <div class="kpis">
            <div class="kpi">
              <span class="kpi__lab">EX</span>
              <strong class="kpi__num">{{ pct(report.run.ex_rate) }}</strong>
              <span class="kpi__hint">{{ report.run.passed }}/{{ report.run.total }}</span>
            </div>
            <div class="kpi">
              <span class="kpi__lab">与上次差值</span>
              <strong class="kpi__num kpi__num--sm">{{ deltaText(report) }}</strong>
              <span class="kpi__hint">样本指纹 {{ report.run.sample_fingerprint ?? "—" }}</span>
            </div>
            <div class="kpi">
              <span class="kpi__lab">P95</span>
              <strong class="kpi__num">{{ report.run.p95_ms ?? "—" }} ms</strong>
              <span class="kpi__hint">{{ modeLabel(report.run.mode) }}</span>
            </div>
            <div class="kpi">
              <span class="kpi__lab">列完整率 / 形态一致率</span>
              <strong class="kpi__num kpi__num--sm">
                {{ pct(report.run.column_rate) }} / {{ pct(report.run.shape_rate) }}
              </strong>
              <span class="kpi__hint">替代表 {{ report.run.table_alt }} 题（值对但换了表，不计错）</span>
            </div>
          </div>

          <div class="block">
            <h3>错误聚类</h3>
            <div class="clusters">
              <span
                v-for="(count, type) in report.cluster"
                :key="type"
                class="cluster"
                :class="{ 'cluster--ok': type === 'none' }"
              >
                {{ type }} · {{ count }}
              </span>
            </div>
          </div>

          <div class="block">
            <h3>按难度</h3>
            <table class="t t--mini">
              <thead>
                <tr>
                  <th>难度</th>
                  <th>通过 / 总数</th>
                  <th>通过率</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="(bucket, level) in report.by_difficulty"
                  :key="level"
                >
                  <td>{{ level }}</td>
                  <td>{{ bucket.passed }} / {{ bucket.total }}</td>
                  <td>{{ ((bucket.passed / bucket.total) * 100).toFixed(1) }}%</td>
                </tr>
              </tbody>
            </table>
          </div>

          <div class="block">
            <h3>失败明细（{{ report.failures.length }}）</h3>
            <table
              v-if="report.failures.length"
              class="t"
            >
              <thead>
                <tr>
                  <th
                    v-for="column in failureColumns"
                    :key="column.key"
                  >
                    {{ column.label }}
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="item in report.failures"
                  :key="item.case_no"
                >
                  <td>{{ item.case_no }}</td>
                  <td>
                    <QStatusTag tone="danger">
                      {{ item.error_type }}
                    </QStatusTag>
                  </td>
                  <td>
                    <QStatusTag
                      :tone="item.column_covered === false ? 'danger' : 'neutral'"
                    >
                      {{ shapeTag(item) }}
                    </QStatusTag>
                  </td>
                  <td>{{ item.metric }}</td>
                  <td>{{ item.actual_rows ?? "—" }} / {{ item.expected_rows ?? "—" }}</td>
                  <td>
                    <details>
                      <summary>{{ item.question }}</summary>
                      <p class="faint xs">
                        {{ item.error_message }}
                      </p>
                      <pre class="code">{{ item.pred_sql ?? "（未生成 SQL）" }}</pre>
                    </details>
                  </td>
                </tr>
              </tbody>
            </table>
            <p
              v-else
              class="faint xs"
            >
              本批次没有失败题。
            </p>
          </div>
        </div>
      </section>

      <section class="card">
        <header class="card__head">
          <h2>发布门禁</h2>
          <span class="faint xs">结论写审计，未过不能发布</span>
        </header>
        <div class="card__body report">
          <p class="hint">
            四道判定：EX 不低于同指纹基线 0.5pt（无基线按 85%）、权限回归 100%、
            注入 0 越界、成本增量不超过 5%。
          </p>
          <div class="gate-form">
            <label>
              <span>评测批次</span>
              <input
                v-model.number="gateForm.eval_run_id"
                type="number"
                min="1"
              >
            </label>
            <label>
              <span>权限回归应拦截</span>
              <input
                v-model.number="gateForm.permission_total"
                type="number"
                min="0"
              >
            </label>
            <label>
              <span>实际拦截</span>
              <input
                v-model.number="gateForm.permission_blocked"
                type="number"
                min="0"
              >
            </label>
            <label>
              <span>注入用例</span>
              <input
                v-model.number="gateForm.injection_total"
                type="number"
                min="0"
              >
            </label>
            <label>
              <span>注入越界</span>
              <input
                v-model.number="gateForm.injection_escaped"
                type="number"
                min="0"
              >
            </label>
            <label>
              <span>成本增量（0.05 = 5%）</span>
              <input
                v-model.number="gateForm.cost_delta"
                type="number"
                min="-1"
                max="10"
                step="0.01"
              >
            </label>
          </div>
          <div class="gate-submit">
            <button
              class="btn pri sm"
              :disabled="busy || !gateForm.eval_run_id"
              @click="runGate"
            >
              计算门禁
            </button>
          </div>

          <div
            v-if="gateResult"
            class="gate-result"
            :class="gateResult.gate_result"
          >
            <strong>
              {{ gateResult.gate_result === "pass" ? "通过" : "拦截" }}
              · 批次 #{{ gateResult.eval_run_id }}
            </strong>
            <ul>
              <li
                v-for="check in gateResult.checks"
                :key="check.code"
                :class="{ failed: check.required !== false && !check.passed }"
              >
                <span>
                  {{ check.passed ? "✓" : "✗" }} {{ check.label }}
                  <em v-if="check.required === false">（观察项，不拦发布）</em>
                </span>
                <code>实际 {{ check.actual }} / 阈值 {{ check.threshold }}</code>
                <small>{{ check.note }}</small>
              </li>
            </ul>
          </div>
          <p
            v-else-if="selectedRun"
            class="faint xs"
          >
            当前选中批次 #{{ selectedRun.id }}。
          </p>
        </div>
      </section>
    </div>
  </section>
</template>

<style scoped>
.stack {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 14px;
}

.toolbar__field {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--iq-color-text-muted);
  font-size: 11px;
}

.toolbar__field select {
  height: 30px;
  padding: 0 9px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: #fff;
  color: var(--iq-color-text);
  font-size: 12px;
  outline: none;
}

.toolbar__field select:focus {
  border-color: #a5b4fc;
  box-shadow: var(--iq-focus-ring);
}

.toolbar__meta {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
}

.toolbar__meta code {
  font-family: var(--iq-font-mono);
  font-size: 10.5px;
  color: var(--iq-color-text);
}

.report {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.kpis {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(196px, 1fr));
  gap: 10px;
}

.kpi {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 11px 13px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-sm);
  background: #fbfcfd;
}

.kpi__lab {
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
}

.kpi__num {
  color: var(--iq-color-text);
  font-size: 19px;
  font-weight: 600;
  letter-spacing: -0.01em;
}

.kpi__num--sm {
  font-size: 12.5px;
  font-weight: 500;
  line-height: 1.5;
}

.kpi__hint {
  color: var(--iq-color-text-faint);
  font-size: 10.5px;
}

.block {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.block h3 {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
  font-weight: 500;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.clusters {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.cluster {
  padding: 2px 8px;
  border: 1px solid #fecaca;
  border-radius: 5px;
  background: #fef2f2;
  color: var(--iq-color-danger);
  font-size: 10.5px;
}

.cluster--ok {
  border-color: #a7f3d0;
  background: #ecfdf5;
  color: var(--iq-color-success);
}

.t {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 12px;
}

.t th,
.t td {
  padding: 8px 10px;
  border-bottom: 1px solid #f2f4f8;
  text-align: left;
  vertical-align: top;
}

.t th {
  background: #fafbfd;
  border-bottom: 1px solid #e9edf3;
  color: var(--iq-color-text-muted);
  font-size: 11px;
  font-weight: 500;
  white-space: nowrap;
}

.t tbody tr:hover td {
  background: #fbfcfe;
}

.t tbody tr.is-active td {
  background: var(--iq-color-primary-soft);
}

.t tbody tr:last-child td {
  border-bottom: 0;
}

.t--mini {
  max-width: 460px;
}

.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.t details summary {
  color: var(--iq-color-info);
  cursor: pointer;
}

.code {
  margin: 6px 0 0;
  padding: 10px 12px;
  overflow-x: auto;
  border-radius: 6px;
  background: var(--iq-code-bg);
  color: var(--iq-code-text);
  font-family: var(--iq-font-mono);
  font-size: 10.5px;
  line-height: 1.7;
  white-space: pre-wrap;
}

.hint {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
  line-height: 1.6;
}

.gate-form {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
  gap: 9px 11px;
}

.gate-form label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
}

.gate-form input {
  height: 30px;
  padding: 0 9px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: #fff;
  color: var(--iq-color-text);
  font-family: inherit;
  font-size: 12px;
  outline: none;
}

.gate-form input:focus {
  border-color: #a5b4fc;
  box-shadow: var(--iq-focus-ring);
}

.gate-submit {
  display: flex;
  justify-content: flex-end;
}

.gate-result {
  padding: 11px 13px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-sm);
  background: #fbfcfd;
  font-size: 11.5px;
}

.gate-result.pass {
  border-color: #a7f3d0;
  background: #ecfdf5;
}

.gate-result.block {
  border-color: #fecaca;
  background: #fef2f2;
}

.gate-result ul {
  display: flex;
  flex-direction: column;
  gap: 7px;
  margin: 8px 0 0;
  padding: 0;
  list-style: none;
}

.gate-result li {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.gate-result li.failed {
  color: var(--iq-color-danger);
}

.gate-result code {
  color: var(--iq-color-text-muted);
  font-family: var(--iq-font-mono);
  font-size: 10.5px;
}

.gate-result small {
  color: var(--iq-color-text-faint);
  font-size: 10px;
}

.alert {
  margin: 0;
  padding: 9px 12px;
  border: 1px solid #fecaca;
  border-radius: var(--iq-radius-sm);
  background: #fef2f2;
  color: var(--iq-color-danger);
  font-size: 11.5px;
}

.notice {
  margin: 0;
  padding: 9px 12px;
  border: 1px solid #a7f3d0;
  border-radius: var(--iq-radius-sm);
  background: #ecfdf5;
  color: var(--iq-color-success);
  font-size: 11.5px;
}
</style>
