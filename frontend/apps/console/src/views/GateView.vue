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
    <header>
      <h1>发布门禁与灰度</h1>
      <p class="muted">
        灰度按 <code>sub</code> 哈希稳定分桶，同一用户始终落在同一侧；回滚只允许回到历史版本，
        不接受临时改正文。每次调整与回滚都写审计。
      </p>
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

    <div class="toolbar">
      <label>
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
      <div class="facts">
        <span>线上 <code>{{ current ? `v${current.version}` : "无" }}</code></span>
        <span>灰度 <code>{{ canaryVersion ? `v${canaryVersion.version} @ ${canaryVersion.canary_percent}%` : "未开启" }}</code></span>
      </div>
    </div>

    <div class="panels">
      <section class="panel">
        <h2>版本</h2>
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
                class="muted"
              >
                {{ version.canary_percent }}%
              </span>
              <span class="muted">{{ formatDateTime(version.created_at) }}</span>
            </div>
            <p class="gate-line">
              {{ gateVerdict(version) }}
              <span
                v-for="check in gateChecks(version)"
                :key="check.code"
                class="check"
                :class="{ failed: !check.passed }"
              >
                {{ check.passed ? "✓" : "✗" }}{{ check.code }}
              </span>
            </p>
          </li>
        </ul>
      </section>

      <section class="panel">
        <h2>灰度比例</h2>
        <p class="muted">
          目标版本：{{ selectedVersion ? `v${selectedVersion.version}` : "未选择" }}；
          线上版本不变，只把命中桶位的请求导到目标版本。
        </p>
        <div class="steps">
          <button
            v-for="step in [0, 5, 20, 50, 100]"
            :key="step"
            :class="{ active: percent === step }"
            :disabled="busy || !selectedVersion"
            @click="percent = step"
          >
            {{ step === 0 ? "关闭" : `${step}%` }}
          </button>
        </div>
        <button
          class="primary"
          :disabled="busy || !selectedVersion"
          @click="applyCanary"
        >
          应用 {{ percent }}%
        </button>

        <h2 class="rollback-title">
          回滚
        </h2>
        <p class="muted">
          回滚到版本号最大的历史版本，并把当前线上版本归档。二次确认后执行。
        </p>
        <button
          v-if="!confirmingRollback"
          class="danger"
          :disabled="busy || !current"
          @click="confirmingRollback = true"
        >
          回滚到上一版本
        </button>
        <div
          v-else
          class="confirm"
        >
          <label>
            <span>原因（写入审计）</span>
            <input
              v-model="rollbackReason"
              maxlength="200"
              placeholder="例如：灰度 EX 低于基线 1pt"
            >
          </label>
          <div class="confirm-actions">
            <button @click="confirmingRollback = false">
              取消
            </button>
            <button
              class="danger"
              :disabled="busy"
              @click="doRollback"
            >
              确认回滚
            </button>
          </div>
        </div>
      </section>

      <section class="panel">
        <h2>分桶自检</h2>
        <p class="muted">
          输入任意 <code>sub</code> 看它落在哪一侧，用于解释「为什么这个用户看到新版本」。
        </p>
        <div class="bucket-form">
          <label>
            <span>sub</span>
            <input
              v-model="bucketSub"
              placeholder="sub_10231"
            >
          </label>
          <label>
            <span>比例</span>
            <select v-model.number="bucketPercent">
              <option :value="5">5%</option>
              <option :value="20">20%</option>
              <option :value="50">50%</option>
              <option :value="100">100%</option>
            </select>
          </label>
          <button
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
      </section>
    </div>
  </section>
</template>

<style scoped>
.gate {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
h1 {
  margin: 0 0 6px;
  font-size: 20px;
}
h2 {
  margin: 0;
  font-size: 15px;
}
.muted {
  color: var(--muted);
  font-size: 12px;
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
.toolbar {
  display: flex;
  gap: 16px;
  align-items: center;
  flex-wrap: wrap;
}
.toolbar label,
.bucket-form label,
.confirm label {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
}
.facts {
  display: flex;
  gap: 12px;
  font-size: 12px;
  color: #475569;
}
.panels {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
  gap: 16px;
  align-items: start;
}
.panel {
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.versions {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.versions li {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 10px;
  cursor: pointer;
}
.versions li.selected {
  border-color: var(--accent);
  background: #eff6ff;
}
.version-head {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.version-head span:last-child {
  margin-left: auto;
}
.gate-line {
  margin: 6px 0 0;
  font-size: 12px;
  color: #475569;
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.check.failed {
  color: #b91c1c;
}
.steps {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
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
button.danger {
  border-color: #fca5a5;
  color: #b91c1c;
}
button.active {
  border-color: var(--accent);
  color: var(--accent);
}
button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.rollback-title {
  margin-top: 8px;
  padding-top: 12px;
  border-top: 1px dashed var(--line);
}
.confirm {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px;
  border-radius: 8px;
  background: #fef2f2;
}
.confirm-actions {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
}
input,
select {
  font: inherit;
  font-size: 13px;
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 6px 8px;
}
.bucket-form {
  display: flex;
  gap: 10px;
  align-items: flex-end;
  flex-wrap: wrap;
}
.bucket-result {
  margin: 0;
  padding: 10px;
  border-radius: 8px;
  background: #f8fafc;
  font-size: 13px;
}
</style>
