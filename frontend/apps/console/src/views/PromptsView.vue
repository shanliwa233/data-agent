<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  ApiError,
  createPromptVersion,
  listPromptTemplates,
  listPromptVersions,
  previewPrompt,
  publishPromptVersion,
} from "@insightql/api";
import type { PromptPublishIn, PromptTemplate, PromptVersion } from "@insightql/api";
import { QEmptyState, QErrorState, QStatusTag } from "@insightql/ui";

import { formatDateTime } from "../utils/format";

const templates = ref<PromptTemplate[]>([]);
const selectedCode = ref<string>("");
const versions = ref<PromptVersion[]>([]);

const loading = ref(false);
const busy = ref(false);
const failure = ref("");
const notice = ref("");

const draft = ref("");
const previewText = ref("");
const previewVariables = ref({
  question: "近 7 天各主播带货额是多少",
  dialect: "mysql",
  schema: "dws_live_session_stat（直播场次汇总）: anchor_id, gmv_paid",
  metrics: "gmv_paid（支付GMV）: sum(gmv_paid)",
  row_filter: "region IN ('华东')",
  deny_columns: "cost_price",
  examples: "问：昨天支付GMV是多少\nSQL：SELECT sum(gmv_paid) FROM dws_live_session_stat",
  history: "（首轮，无历史）",
});

const gate = ref<PromptPublishIn>({
  ex: 0.86,
  permission_regression: true,
  permission_total: 75,
  permission_blocked: 75,
  injection: true,
  injection_total: 15,
  injection_escaped: 0,
  cost_delta: 0.05,
  canary_percent: 0,
});

const selectedTemplate = computed(
  () => templates.value.find((item) => item.code === selectedCode.value) ?? null,
);
const latestPublished = computed(
  () => versions.value.find((item) => item.status === "published") ?? null,
);

/** 发布前二次确认：目标版本 + 相对生效版本的行级差异与门禁结果。 */
const confirmTarget = ref<PromptVersion | null>(null);
const confirmDiff = computed(() => {
  const target = confirmTarget.value;
  if (!target) return { added: 0, removed: 0, base: 0 };
  const base = latestPublished.value;
  return { ...lineDiff(base?.content ?? "", target.content), base: base?.version ?? 0 };
});

function lineDiff(before: string, after: string): { added: number; removed: number } {
  const a = before.split("\n");
  const b = after.split("\n");
  // LCS 只用于统计行数，不生成 patch；模板不足 2KB，O(n*m) 可接受。
  const dp = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = 1; i <= a.length; i += 1) {
    for (let j = 1; j <= b.length; j += 1) {
      const prevRow = dp[i - 1]!;
      const row = dp[i]!;
      row[j] = a[i - 1] === b[j - 1]
        ? prevRow[j - 1]! + 1
        : Math.max(prevRow[j]!, row[j - 1]!);
    }
  }
  const common = dp[a.length]![b.length]!;
  return { added: b.length - common, removed: a.length - common };
};

const templateVariables = [
  "question",
  "dialect",
  "schema",
  "metrics",
  "row_filter",
  "deny_columns",
  "examples",
  "history",
];

function describeError(cause: unknown): string {
  if (cause instanceof ApiError) {
    return cause.message;
  }
  return cause instanceof Error ? cause.message : "操作失败，请稍后重试";
}

function tone(status: string): "success" | "warning" | "neutral" | "danger" {
  if (status === "published") return "success";
  if (status === "canary") return "warning";
  if (status === "archived") return "neutral";
  return "neutral";
}

async function loadTemplates(): Promise<void> {
  loading.value = true;
  failure.value = "";
  try {
    templates.value = await listPromptTemplates();
    const first = templates.value[0];
    if (!selectedCode.value && first) {
      await selectTemplate(first.code);
    }
  } catch (cause) {
    failure.value = `模板加载失败：${describeError(cause)}`;
  } finally {
    loading.value = false;
  }
}

async function selectTemplate(code: string): Promise<void> {
  selectedCode.value = code;
  previewText.value = "";
  await loadVersions(code);
  draft.value = latestPublished.value?.content ?? "";
}

async function loadVersions(code: string): Promise<void> {
  try {
    versions.value = await listPromptVersions(code);
  } catch (cause) {
    failure.value = `版本加载失败：${describeError(cause)}`;
  }
}

async function saveDraft(): Promise<void> {
  if (!selectedCode.value || draft.value.trim().length < 10) {
    failure.value = "草稿正文至少 10 个字符";
    return;
  }
  busy.value = true;
  failure.value = "";
  notice.value = "";
  try {
    const created = await createPromptVersion(selectedCode.value, { content: draft.value });
    notice.value = `已保存草稿 v${created.version}，可先预览再发布`;
    await loadVersions(selectedCode.value);
    await loadTemplates();
  } catch (cause) {
    failure.value = describeError(cause);
  } finally {
    busy.value = false;
  }
}

async function renderPreview(): Promise<void> {
  if (!selectedCode.value) return;
  busy.value = true;
  failure.value = "";
  try {
    const result = await previewPrompt({
      code: selectedCode.value,
      content: draft.value,
      variables: previewVariables.value,
    });
    previewText.value = result.text;
  } catch (cause) {
    failure.value = `预览失败：${describeError(cause)}`;
  } finally {
    busy.value = false;
  }
}

function requestPublish(version: PromptVersion): void {
  confirmTarget.value = version;
  notice.value = "";
  failure.value = "";
}

function cancelPublish(): void {
  confirmTarget.value = null;
}

async function confirmPublish(): Promise<void> {
  if (!confirmTarget.value) return;
  await publish(confirmTarget.value);
  confirmTarget.value = null;
}

async function publish(version: PromptVersion): Promise<void> {
  busy.value = true;
  failure.value = "";
  notice.value = "";
  try {
    const result = await publishPromptVersion(version.id, gate.value);
    notice.value =
      result.status === "canary"
        ? `v${result.version} 已登记为 ${result.canary_percent}% 灰度（线上版本未替换）`
        : `v${result.version} 已发布，线上立即生效`;
    await loadVersions(selectedCode.value);
    await loadTemplates();
  } catch (cause) {
    failure.value = describeError(cause);
  } finally {
    busy.value = false;
  }
}

function useVersion(version: PromptVersion): void {
  draft.value = version.content;
  notice.value = `已把 v${version.version} 载入编辑器，修改会生成新版本`;
}

interface GateResult {
  ex?: number;
  permission_regression?: boolean;
  injection?: boolean;
  cost_delta?: number;
}

function gateText(version: PromptVersion): string {
  const raw = version.gate_result as GateResult | null;
  if (!raw) return "无门禁记录";
  const ex = typeof raw.ex === "number" ? raw.ex : 0;
  const cost = typeof raw.cost_delta === "number" ? raw.cost_delta : 0;
  return [
    `EX ${(ex * 100).toFixed(1)}%`,
    `权限回归 ${raw.permission_regression ? "通过" : "未过"}`,
    `注入 ${raw.injection ? "通过" : "未过"}`,
    `成本 +${(cost * 100).toFixed(0)}%`,
  ].join(" · ");
}

onMounted(loadTemplates);
</script>

<template>
  <section class="page">
    <header class="hero">
      <div>
        <h1>提示词</h1>
        <p class="muted">
          一个阶段一个模板，内容不可变：改动即新版本。发布必须带门禁结果，灰度只登记不替换线上。
        </p>
      </div>
      <div class="var-hint">
        <span class="muted">可用变量</span>
        <code
          v-for="name in templateVariables"
          :key="name"
        >{{ name }}</code>
      </div>
    </header>

    <p
      v-if="failure"
      class="alert"
      role="alert"
    >
      {{ failure }}
    </p>
    <p
      v-if="notice"
      class="notice"
    >
      {{ notice }}
    </p>

    <div class="layout">
      <aside class="panel list">
        <div class="panel-head">
          <h2>模板</h2>
          <span class="muted">{{ templates.length }} 个</span>
        </div>
        <QErrorState
          v-if="failure && !templates.length"
          :message="failure"
        />
        <QEmptyState
          v-else-if="!templates.length && !loading"
          title="暂无模板"
        />
        <button
          v-for="item in templates"
          :key="item.code"
          type="button"
          class="template-item"
          :class="{ active: item.code === selectedCode }"
          @click="selectTemplate(item.code)"
        >
          <span class="template-name">{{ item.name }}</span>
          <code>{{ item.code }}</code>
          <span class="template-meta">
            <QStatusTag
              v-if="item.published_version"
              tone="success"
            >
              v{{ item.published_version }} 生效
            </QStatusTag>
            <QStatusTag
              v-else
              tone="warning"
            >未发布</QStatusTag>
            <span
              v-if="item.draft_count"
              class="muted"
            >{{ item.draft_count }} 草稿</span>
          </span>
        </button>
      </aside>

      <div class="panel editor">
        <div class="panel-head">
          <div>
            <h2>{{ selectedTemplate?.name ?? "选择模板" }}</h2>
            <p class="muted">
              {{ selectedTemplate?.description }}
            </p>
          </div>
          <QStatusTag
            v-if="selectedTemplate?.canary_percent"
            tone="warning"
          >
            灰度 {{ selectedTemplate.canary_percent }}%
          </QStatusTag>
        </div>

        <label class="field">
          <span>模板正文（Jinja2，StrictUndefined）</span>
          <textarea
            v-model="draft"
            rows="12"
            spellcheck="false"
          />
        </label>

        <div class="actions">
          <button
            type="button"
            class="primary"
            :disabled="busy || !draft"
            @click="saveDraft"
          >
            保存草稿
          </button>
          <button
            type="button"
            :disabled="busy || !draft"
            @click="renderPreview"
          >
            渲染预览
          </button>
        </div>

        <pre
          v-if="previewText"
          class="preview"
        >{{ previewText }}</pre>

        <section class="gate">
          <h3>发布门禁</h3>
          <div class="gate-grid">
            <label class="field">
              <span>私有集 EX（≥ 0.85）</span>
              <input
                v-model.number="gate.ex"
                type="number"
                min="0"
                max="1"
                step="0.01"
              >
            </label>
            <label class="field">
              <span>成本增幅（≤ 0.20）</span>
              <input
                v-model.number="gate.cost_delta"
                type="number"
                min="-1"
                max="10"
                step="0.01"
              >
            </label>
            <label class="field">
              <span>灰度比例（0 表示全量）</span>
              <input
                v-model.number="gate.canary_percent"
                type="number"
                min="0"
                max="100"
                step="5"
              >
            </label>
            <label class="check">
              <input
                v-model="gate.permission_regression"
                type="checkbox"
              >
              权限回归全绿
            </label>
            <label class="check">
              <input
                v-model="gate.injection"
                type="checkbox"
              >
              注入用例 0 越界
            </label>
          </div>
        </section>

        <section
          v-if="confirmTarget"
          class="confirm"
          aria-live="polite"
        >
          <h3>确认发布 v{{ confirmTarget.version }}</h3>
          <p class="confirm__metrics">
            门禁：{{ gateText(confirmTarget) }}
          </p>
          <p class="confirm__diff">
            相对 v{{ confirmDiff.base }}：<strong>+{{ confirmDiff.added }}</strong>
            行 / <strong>-{{ confirmDiff.removed }}</strong> 行；
            灰度 {{ gate.canary_percent }}%（0 表示全量替换线上）
          </p>
          <p class="muted">
            发布后立即影响线上问数与审计；确认前可取消。
          </p>
          <div class="confirm__actions">
            <button
              type="button"
              :disabled="busy"
              @click="cancelPublish"
            >
              取消
            </button>
            <button
              type="button"
              class="primary"
              :disabled="busy"
              @click="confirmPublish"
            >
              确认发布
            </button>
          </div>
        </section>

        <div class="panel-head versions-head">
          <h3>版本</h3>
          <span class="muted">{{ versions.length }} 个</span>
        </div>
        <QEmptyState
          v-if="!versions.length"
          title="还没有版本"
        />
        <ol
          v-else
          class="versions"
        >
          <li
            v-for="version in versions"
            :key="version.id"
          >
            <div class="version-head">
              <strong>v{{ version.version }}</strong>
              <QStatusTag :tone="tone(version.status)">
                {{ version.status }}
              </QStatusTag>
              <span
                v-if="version.canary_percent"
                class="muted"
              >
                灰度 {{ version.canary_percent }}%
              </span>
              <span class="muted">{{ formatDateTime(version.created_at) }}</span>
            </div>
            <p
              v-if="version.gate_result"
              class="gate-result"
            >
              {{ gateText(version) }}
            </p>
            <div class="version-actions">
              <button
                type="button"
                @click="useVersion(version)"
              >
                载入
              </button>
              <button
                v-if="version.status === 'draft' || version.status === 'canary'"
                type="button"
                class="primary"
                :disabled="busy"
                @click="requestPublish(version)"
              >
                发布 / 灰度
              </button>
            </div>
          </li>
        </ol>
      </div>
    </div>
  </section>
</template>

<style scoped>
.confirm {
  border: 1px solid var(--iq-color-warning, #d97706);
  border-radius: 8px;
  padding: 12px 16px;
  background: var(--iq-color-warning-soft, #fffbeb);
}
.confirm h3 {
  margin: 0 0 8px;
}
.confirm__metrics,
.confirm__diff {
  margin: 0 0 6px;
  font-size: 13px;
}
.confirm__actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 8px;
}
.page {
  padding: 24px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.hero {
  display: flex;
  justify-content: space-between;
  gap: 24px;
  align-items: flex-start;
}
h1 {
  margin: 0 0 6px;
  font-size: 22px;
}
h2,
h3 {
  margin: 0;
  font-size: 15px;
}
.muted {
  color: var(--muted);
  font-size: 13px;
}
.var-hint {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  max-width: 420px;
}
.var-hint code {
  background: #eef2ff;
  color: #3730a3;
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 12px;
}
.layout {
  display: grid;
  grid-template-columns: 280px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.panel {
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 16px;
}
.list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.panel-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: baseline;
  margin-bottom: 12px;
}
.template-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  text-align: left;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 8px;
  padding: 10px;
  cursor: pointer;
}
.template-item:hover {
  background: #f8fafc;
}
.template-item.active {
  border-color: var(--accent);
  background: #eff6ff;
}
.template-name {
  font-weight: 600;
}
.template-meta {
  display: flex;
  gap: 8px;
  align-items: center;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
  margin-bottom: 12px;
}
textarea,
input {
  font: inherit;
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 8px 10px;
  background: #fff;
}
textarea {
  width: 100%;
  resize: vertical;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12.5px;
  line-height: 1.6;
}
.actions {
  display: flex;
  gap: 8px;
}
button {
  font: inherit;
  font-size: 13px;
  border: 1px solid var(--line);
  background: #fff;
  border-radius: 8px;
  padding: 6px 12px;
  cursor: pointer;
}
button.primary {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}
button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.preview {
  margin-top: 12px;
  padding: 12px;
  background: #0f172a;
  color: #e2e8f0;
  border-radius: 8px;
  max-height: 220px;
  overflow: auto;
  font-size: 12px;
  white-space: pre-wrap;
}
.gate {
  margin-top: 16px;
  border-top: 1px dashed var(--line);
  padding-top: 12px;
}
.gate-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px 12px;
  margin-top: 10px;
}
.check {
  display: flex;
  gap: 6px;
  align-items: center;
  font-size: 13px;
}
.alert {
  margin: 0;
  padding: 10px 12px;
  border-radius: 8px;
  background: #fef2f2;
  color: var(--danger);
}
.notice {
  margin: 0;
  padding: 10px 12px;
  border-radius: 8px;
  background: #ecfdf5;
  color: #047857;
}
.versions-head {
  margin-top: 16px;
}
.versions {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.versions li {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 10px 12px;
}
.version-head {
  display: flex;
  gap: 10px;
  align-items: center;
}
.gate-result {
  margin: 6px 0;
  font-size: 12.5px;
  color: #334155;
}
.version-actions {
  display: flex;
  gap: 8px;
}
</style>