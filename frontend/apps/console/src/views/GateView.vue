<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  listPromptTemplates,
  listPromptVersions,
  listReleases,
  myGrayBucket,
  rollbackRelease,
  setCanary,
} from "@insightql/api";
import type {
  GrayBucket,
  PromptTemplate,
  PromptVersion,
  ReleaseVersion,
} from "@insightql/api";
import { QEmptyState, QStatusTag } from "@insightql/ui";

import { formatDateTime } from "../utils/format";

const templates = ref<PromptTemplate[]>([]);
const code = ref("sql_generate");
const versions = ref<PromptVersion[]>([]);
const releases = ref<ReleaseVersion[]>([]);
const selectedVersionId = ref<number>(0);
const percent = ref(5);
const failure = ref("");
const notice = ref("");
const busy = ref(false);

const rollbackReason = ref("");
const confirmingRollback = ref(false);

const bucketSub = ref("");
const bucketPercent = ref(20);
const bucket = ref<GrayBucket | null>(null);

const current = computed(
  () => versions.value.find((item) => item.status === "published") ?? null,
);
const canaryVersion = computed(
  () => versions.value.find((item) => item.status === "canary" && item.canary_percent > 0) ?? null,
);
const selectedVersion = computed(
  () => versions.value.find((item) => item.id === selectedVersionId.value) ?? null,
);

function describeError(cause: unknown): string {
  return cause instanceof Error ? cause.message : "操作失败，请稍后重试";
}

function tone(status: string): "success" | "warning" | "neutral" | "danger" {
  if (status === "published") return "success";
  if (status === "canary") return "warning";
  if (status === "archived") return "neutral";
  return "neutral";
}

interface P2GateCheck {
  code: string;
  label: string;
  passed: boolean;
  actual: unknown;
  threshold: unknown;
  note?: string;
}

function gateChecks(version: PromptVersion | ReleaseVersion): P2GateCheck[] {
  const raw = version.gate_result as Record<string, unknown> | null;
  if (!raw || !Array.isArray(raw["checks"])) return [];
  return raw["checks"] as P2GateCheck[];
}

function gateVerdict(version: PromptVersion | ReleaseVersion): string {
  const raw = version.gate_result as Record<string, unknown> | null;
  if (!raw) return "无门禁记录";
  if (typeof raw["gate_result"] === "string") {
    return raw["gate_result"] === "pass" ? "门禁通过" : "门禁拦截";
  }
  return "旧口径门禁（W6）";
}

async function loadTemplates(): Promise<void> {
  templates.value = await listPromptTemplates();
  if (templates.value.length && !templates.value.some((item) => item.code === code.value)) {
    code.value = templates.value[0]?.code ?? code.value;
  }
}

async function loadVersions(): Promise<void> {
  versions.value = await listPromptVersions(code.value);
  releases.value = await listReleases(code.value);
  if (!selectedVersionId.value && current.value) {
    selectedVersionId.value = current.value.id;
  }
  percent.value = canaryVersion.value?.canary_percent ?? 5;
}

async function switchTemplate(): Promise<void> {
  selectedVersionId.value = 0;
  bucket.value = null;
  await loadVersions();
}

async function applyCanary(): Promise<void> {
  if (!selectedVersion.value) return;
  busy.value = true;
  failure.value = "";
  notice.value = "";
  try {
    const updated = await setCanary(code.value, {
      version_id: selectedVersion.value.id,
      percent: percent.value,
    });
    notice.value =
      percent.value === 0
        ? `v${updated.version} 已退出灰度`
        : `v${updated.version} 已登记 ${updated.canary_percent}% 灰度；线上版本 ${current.value ? `v${current.value.version}` : "—"} 不变`;
    await loadVersions();
  } catch (cause) {
    failure.value = `灰度调整失败：${describeError(cause)}`;
  } finally {
    busy.value = false;
  }
}

async function doRollback(): Promise<void> {
  if (rollbackReason.value.trim().length < 2) {
    failure.value = "回滚原因至少 2 个字";
    return;
  }
  busy.value = true;
  failure.value = "";
  notice.value = "";
  try {
    const restored = await rollbackRelease(code.value, { reason: rollbackReason.value });
    notice.value = `已回滚到 v${restored.version}，审计事件 prompt.rollback 已落库`;
    confirmingRollback.value = false;
    rollbackReason.value = "";
    await loadVersions();
  } catch (cause) {
    failure.value = `回滚失败：${describeError(cause)}`;
  } finally {
    busy.value = false;
  }
}

async function checkBucket(): Promise<void> {
  if (!bucketSub.value.trim()) return;
  try {
    bucket.value = await myGrayBucket(code.value, bucketSub.value.trim(), bucketPercent.value);
  } catch (cause) {
    failure.value = `分桶查询失败：${describeError(cause)}`;
  }
}

onMounted(async () => {
  try {
    await loadTemplates();
    await loadVersions();
  } catch (cause) {
    failure.value = `灰度数据加载失败：${describeError(cause)}`;
  }
});
</script>

<template>
  <section class="gate">
    <header class="page-actions">
      <span class="xs muted">灰度按 sub 哈希稳定分桶 · 回滚只回历史版本，每次调整与回滚都写审计</span>
      <div class="spacer" />
      <label class="inline-field">
        <span>模板</span>
        <select
          v-model="code"
          @change="switchTemplate"
        >
          <option
            v-for="item in templates"
            :key="item.code"
            :value="item.code"
          >
            {{ item.name }}（{{ item.code }}）
          </option>
        </select>
      </label>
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

    <div class="line-facts">
      <span class="chip">线上 <code>{{ current ? `v${current.version}` : "无" }}</code></span>
      <span class="chip">灰度 <code>{{ canaryVersion ? `v${canaryVersion.version} @ ${canaryVersion.canary_percent}%` : "未开启" }}</code></span>
    </div>

    <div class="panels">
      <section class="panel">
        <header class="panel__head">
          <h2>版本</h2>
          <span class="faint xs">{{ versions.length }} 个</span>
        </header>
        <div class="panel__body">
          <QEmptyState
            v-if="!versions.length"
            title="没有版本记录"
          />
          <ul
            v-else
            class="versions"
          >
            <li
              v-for="version in versions"
              :key="version.id"
              :class="{ selected: version.id === selectedVersionId }"
              @click="selectedVersionId = version.id"
            >
              <div class="version-head">
                <strong>v{{ version.version }}</strong>
                <QStatusTag :tone="tone(version.status)">
                  {{ version.status }}
                </QStatusTag>
                <span
                  v-if="version.canary_percent"
                  class="faint xs"
                >{{ version.canary_percent }}%</span>
                <span class="spacer" />
                <span class="faint xs">{{ formatDateTime(version.created_at) }}</span>
              </div>
              <p class="gate-line">
                {{ gateVerdict(version) }}
                <span
                  v-for="check in gateChecks(version)"
                  :key="check.code"
                  class="gate-check"
                  :class="{ 'gate-check--failed': !check.passed }"
                >
                  {{ check.passed ? "✓" : "✗" }}{{ check.code }}
                </span>
              </p>
            </li>
          </ul>
        </div>
      </section>

      <section class="panel">
        <header class="panel__head">
          <h2>灰度比例</h2>
          <span class="faint xs">线上版本不变，只导命中桶位</span>
        </header>
        <div class="panel__body">
          <p class="hint">
            目标版本：{{ selectedVersion ? `v${selectedVersion.version}` : "未选择" }}
          </p>
          <div class="steps">
            <button
              v-for="step in [0, 5, 20, 50, 100]"
              :key="step"
              class="step"
              :class="{ 'step--on': percent === step }"
              :disabled="busy || !selectedVersion"
              @click="percent = step"
            >
              {{ step === 0 ? "关闭" : `${step}%` }}
            </button>
          </div>
          <div class="row-actions">
            <button
              class="btn pri sm"
              :disabled="busy || !selectedVersion"
              @click="applyCanary"
            >
              应用 {{ percent }}%
            </button>
          </div>

          <div class="divider" />

          <h3>回滚</h3>
          <p class="hint">
            回滚到版本号最大的历史版本，并把当前线上版本归档。二次确认后执行。
          </p>
          <button
            v-if="!confirmingRollback"
            class="btn danger sm"
            :disabled="busy || !current"
            @click="confirmingRollback = true"
          >
            回滚到上一版本
          </button>
          <div
            v-else
            class="confirm"
          >
            <label class="inline-field inline-field--block">
              <span>原因（写入审计）</span>
              <input
                v-model="rollbackReason"
                maxlength="200"
                placeholder="例如：灰度 EX 低于基线 1pt"
              >
            </label>
            <div class="row-actions">
              <button
                class="btn sm"
                @click="confirmingRollback = false"
              >
                取消
              </button>
              <button
                class="btn danger sm"
                :disabled="busy"
                @click="doRollback"
              >
                确认回滚
              </button>
            </div>
          </div>
        </div>
      </section>

      <section class="panel">
        <header class="panel__head">
          <h2>分桶自检</h2>
          <span class="faint xs">解释「为什么这个用户看到新版本」</span>
        </header>
        <div class="panel__body">
          <div class="bucket-form">
            <label class="inline-field inline-field--block">
              <span>sub</span>
              <input
                v-model="bucketSub"
                placeholder="sub_10231"
              >
            </label>
            <label class="inline-field inline-field--block">
              <span>比例</span>
              <select v-model.number="bucketPercent">
                <option :value="5">5%</option>
                <option :value="20">20%</option>
                <option :value="50">50%</option>
                <option :value="100">100%</option>
              </select>
            </label>
            <button
              class="btn sm"
              :disabled="!bucketSub"
              @click="checkBucket"
            >
              查询
            </button>
          </div>
          <p
            v-if="bucket"
            class="bucket-result"
          >
            <code>{{ bucket.sub }}</code> 桶位 {{ bucket.bucket }} / 100，
            {{ bucket.hit ? "命中" : "未命中" }} {{ bucket.percent }}% 灰度
          </p>
        </div>
      </section>
    </div>
  </section>
</template>

<style scoped>
.gate {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.inline-field {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--iq-color-text-muted);
  font-size: 11px;
}

.inline-field--block {
  flex-direction: column;
  align-items: stretch;
  gap: 4px;
}

.inline-field select,
.inline-field input {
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

.inline-field select:focus,
.inline-field input:focus {
  border-color: #a5b4fc;
  box-shadow: var(--iq-focus-ring);
}

.line-facts {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}

.chip code {
  font-family: var(--iq-font-mono);
  font-size: 10.5px;
  color: var(--iq-color-text);
}

.panels {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
  gap: 14px;
  align-items: start;
}

.panel {
  overflow: hidden;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
}

.panel__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--iq-color-border-soft);
}

.panel__head h2 {
  margin: 0;
  font-size: 12.5px;
  font-weight: 600;
}

.panel__body {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
}

.panel__body h3 {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: 10px;
  font-weight: 500;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.versions {
  display: flex;
  flex-direction: column;
  gap: 7px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.versions li {
  padding: 9px 11px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-sm);
  cursor: pointer;
}

.versions li:hover {
  border-color: #c7d2fe;
}

.versions li.selected {
  border-color: #c7d2fe;
  background: var(--iq-color-primary-soft);
}

.version-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 7px;
  font-size: 12px;
}

.gate-line {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin: 5px 0 0;
  color: var(--iq-color-text-faint);
  font-size: 10.5px;
}

.gate-check {
  color: var(--iq-color-success);
}

.gate-check--failed {
  color: var(--iq-color-danger);
}

.hint {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: 11px;
  line-height: 1.6;
}

.steps {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.step {
  height: 28px;
  padding: 0 11px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: 6px;
  background: #fff;
  color: var(--iq-color-text-muted);
  font-size: 11.5px;
  cursor: pointer;
}

.step:hover:not(:disabled) {
  border-color: #a5b4fc;
  color: var(--iq-color-text);
}

.step--on {
  border-color: #c7d2fe;
  background: var(--iq-color-primary-soft);
  color: var(--iq-color-primary-strong);
  font-weight: 600;
}

.row-actions {
  display: flex;
  justify-content: flex-end;
  gap: 7px;
}

.divider {
  height: 1px;
  margin: 3px 0;
  background: var(--iq-color-border-soft);
}

.confirm {
  display: flex;
  flex-direction: column;
  gap: 9px;
  padding: 10px 12px;
  border: 1px solid #fecaca;
  border-radius: var(--iq-radius-sm);
  background: #fef2f2;
}

.bucket-form {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 9px;
}

.bucket-result {
  margin: 0;
  padding: 9px 11px;
  border: 1px solid var(--iq-color-border-soft);
  border-radius: var(--iq-radius-sm);
  background: #fbfcfd;
  font-size: 11.5px;
}

.bucket-result code {
  font-family: var(--iq-font-mono);
  font-size: 10.5px;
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
