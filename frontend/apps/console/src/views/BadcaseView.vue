<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  assignBadcase,
  badcaseStats,
  getBadcase,
  listBadcases,
  transitionBadcase,
} from "@insightql/api";
import type { Badcase, BadcaseDetail, BadcaseStats, BadcaseStatus } from "@insightql/api";
import { QEmptyState, QErrorState, QStatusTag } from "@insightql/ui";

import { formatDateTime } from "../utils/format";

const STATUS_LABELS: Record<BadcaseStatus, string> = {
  d0: "D0 待分派",
  d1: "D1 修复中",
  d2: "D2 回归中",
  d3: "D3 灰度观察",
  closed: "已关闭",
};

const NEXT_LABEL: Record<string, string> = {
  d0: "进入 D1 修复",
  d1: "送 D2 回归",
  d2: "进入 D3 灰度",
  d3: "观察通过，关闭",
};

const items = ref<Badcase[]>([]);
const stats = ref<BadcaseStats | null>(null);
const detail = ref<BadcaseDetail | null>(null);
const selectedId = ref<number | null>(null);
const statusFilter = ref<BadcaseStatus | "">("");
const overdueOnly = ref(false);
const unassignedOnly = ref(false);
const keyword = ref("");
const ownerInput = ref("");
const noteInput = ref("");
const loading = ref(false);
const busy = ref(false);
const failure = ref("");
const notice = ref("");

const visible = computed(() => {
  const word = keyword.value.trim();
  return items.value.filter((item) => {
    if (statusFilter.value && item.status !== statusFilter.value) return false;
    if (overdueOnly.value && !item.overdue) return false;
    if (unassignedOnly.value && item.owner_sub) return false;
    if (word && !item.question.includes(word)) return false;
    return true;
  });
});

const nextStatus = computed<BadcaseStatus | null>(() => {
  const current = detail.value?.status;
  if (!current || current === "closed") return null;
  const flow: BadcaseStatus[] = ["d0", "d1", "d2", "d3", "closed"];
  return flow[flow.indexOf(current) + 1] ?? null;
});

function describeError(cause: unknown): string {
  return cause instanceof Error ? cause.message : "操作失败，请稍后重试";
}

function statusTone(status: string): "danger" | "warning" | "neutral" | "success" {
  if (status === "d0") return "danger";
  if (status === "d1" || status === "d3") return "warning";
  if (status === "closed") return "success";
  return "neutral";
}

function ownerLabel(owner: string | null | undefined): string {
  return owner ?? "未分派";
}

function historyText(entry: NonNullable<BadcaseDetail["history"]>[number]): string {
  if (entry.action === "assign") {
    return entry.to_owner ? `分派 → ${entry.to_owner}` : "分派";
  }
  if (entry.action === "create") return "入池";
  if (!entry.to_status) return "推进";
  return `推进 → ${STATUS_LABELS[entry.to_status as BadcaseStatus] ?? entry.to_status}`;
}

async function refresh(): Promise<void> {
  loading.value = true;
  failure.value = "";
  try {
    const [list, summary] = await Promise.all([listBadcases(), badcaseStats()]);
    items.value = list.items;
    stats.value = summary;
    if (selectedId.value) {
      await select(selectedId.value);
    }
  } catch (cause) {
    failure.value = `待办池加载失败：${describeError(cause)}`;
  } finally {
    loading.value = false;
  }
}

async function select(id: number): Promise<void> {
  selectedId.value = id;
  detail.value = await getBadcase(id);
  ownerInput.value = detail.value.owner_sub ?? "";
  noteInput.value = "";
}

async function assign(): Promise<void> {
  if (!detail.value) return;
  const owner = ownerInput.value.trim();
  if (!owner) {
    failure.value = "分派需要填写责任人 sub";
    return;
  }
  busy.value = true;
  failure.value = "";
  try {
    await assignBadcase(detail.value.id, owner, noteInput.value.trim() || undefined);
    notice.value = `已分派给 ${owner}`;
    await refresh();
  } catch (cause) {
    failure.value = `分派失败：${describeError(cause)}`;
  } finally {
    busy.value = false;
  }
}

async function advance(): Promise<void> {
  if (!detail.value || !nextStatus.value) return;
  busy.value = true;
  failure.value = "";
  try {
    await transitionBadcase(
      detail.value.id,
      nextStatus.value,
      noteInput.value.trim() || undefined,
    );
    notice.value = `已推进到 ${STATUS_LABELS[nextStatus.value]}`;
    await refresh();
  } catch (cause) {
    failure.value = `阶段推进失败：${describeError(cause)}`;
  } finally {
    busy.value = false;
  }
}

function toggleStatus(status: BadcaseStatus): void {
  statusFilter.value = statusFilter.value === status ? "" : status;
}

onMounted(refresh);
</script>

<template>
  <section class="badcase">
    <header>
      <h1>Badcase 待办池</h1>
      <p class="muted">
        点踩/纠错即入池，按 <code>D0 分派 → D1 补语义或 Prompt → D2 进回归 → D3 灰度观察 → 关闭</code>
        逐阶段推进；SLA 3 天，超期与未分派在顶部直接可见。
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

    <div
      v-if="stats"
      class="stats"
    >
      <button
        v-for="(label, status) in STATUS_LABELS"
        :key="status"
        type="button"
        class="chip"
        :class="{ active: statusFilter === status }"
        @click="toggleStatus(status as BadcaseStatus)"
      >
        {{ label }}
        <strong>{{ stats.by_status[status] ?? 0 }}</strong>
      </button>
      <button
        type="button"
        class="chip danger"
        :class="{ active: overdueOnly }"
        @click="overdueOnly = !overdueOnly"
      >
        超期
        <strong>{{ stats.overdue }}</strong>
      </button>
      <button
        type="button"
        class="chip"
        :class="{ active: unassignedOnly }"
        @click="unassignedOnly = !unassignedOnly"
      >
        未分派
        <strong>{{ stats.unassigned }}</strong>
      </button>
      <span
        v-if="stats.avg_close_days !== null"
        class="muted avg"
      >
        近 30 天平均闭环 {{ stats.avg_close_days }} 天
      </span>
    </div>

    <div class="toolbar">
      <label>
        <span>搜问句</span>
        <input
          v-model="keyword"
          type="search"
          placeholder="按问句片段过滤"
        >
      </label>
      <button
        type="button"
        class="ghost"
        :disabled="loading"
        @click="refresh"
      >
        {{ loading ? "刷新中…" : "刷新" }}
      </button>
      <span class="muted">共 {{ visible.length }} 条</span>
    </div>

    <div class="panels">
      <section class="panel list">
        <QErrorState
          v-if="failure && !items.length"
          title="待办池不可用"
          :message="failure"
          @retry="refresh"
        />
        <QEmptyState
          v-else-if="!visible.length"
          title="没有符合条件的待办"
          description="点踩一个回答，或换一组筛选条件。"
        />
        <ul
          v-else
          class="rows"
        >
          <li
            v-for="item in visible"
            :key="item.id"
            :class="{ selected: item.id === selectedId, overdue: item.overdue }"
            @click="select(item.id)"
          >
            <div class="row-head">
              <span class="id">#{{ item.id }}</span>
              <QStatusTag :tone="statusTone(item.status)">
                {{ STATUS_LABELS[item.status] }}
              </QStatusTag>
              <span
                v-if="item.overdue"
                class="overdue-tag"
              >超期</span>
              <span class="grow" />
              <span class="muted">{{ item.attributed_to ?? "未归因" }}</span>
            </div>
            <p class="question">
              {{ item.question }}
            </p>
            <div class="meta muted">
              <span>责任人 {{ ownerLabel(item.owner_sub) }}</span>
              <span>截止 {{ formatDateTime(item.due_at) }}</span>
              <span>{{ item.source === "feedback" ? "用户反馈" : item.source }}</span>
            </div>
          </li>
        </ul>
      </section>

      <aside class="panel detail">
        <QEmptyState
          v-if="!detail"
          title="选择左侧一条待办"
          description="详情会带出当时的 SQL、链路与状态轨迹。"
        />
        <template v-else>
          <div class="detail-head">
            <div>
              <h2>#{{ detail.id }}</h2>
              <p class="muted">
                {{ detail.question }}
              </p>
            </div>
            <QStatusTag :tone="statusTone(detail.status)">
              {{ STATUS_LABELS[detail.status] }}
            </QStatusTag>
          </div>

          <dl class="facts">
            <div>
              <dt>归因</dt>
              <dd>{{ detail.attributed_to ?? "—" }} / {{ detail.attribution_rule ?? "—" }}</dd>
            </div>
            <div>
              <dt>链路</dt>
              <dd><code>{{ detail.trace_id ?? "—" }}</code></dd>
            </div>
            <div>
              <dt>耗时</dt>
              <dd>{{ detail.duration_ms ? `${detail.duration_ms} ms` : "—" }}</dd>
            </div>
            <div>
              <dt>截止</dt>
              <dd :class="{ danger: detail.overdue }">
                {{ formatDateTime(detail.due_at) }}{{ detail.overdue ? "（已超期）" : "" }}
              </dd>
            </div>
          </dl>

          <details class="sql">
            <summary>当时的 SQL</summary>
            <pre>{{ detail.sql_text ?? "无 SQL" }}</pre>
          </details>

          <div class="actions">
            <label>
              <span>责任人 sub</span>
              <input
                v-model="ownerInput"
                type="text"
                placeholder="如 sub_10231"
              >
            </label>
            <button
              type="button"
              :disabled="busy"
              @click="assign"
            >
              分派
            </button>
            <button
              v-if="nextStatus"
              type="button"
              class="primary"
              :disabled="busy"
              @click="advance"
            >
              {{ NEXT_LABEL[detail.status] }}
            </button>
          </div>

          <label class="note">
            <span>备注（写进状态轨迹）</span>
            <textarea
              v-model="noteInput"
              rows="2"
              placeholder="补了哪个术语、哪条口径或哪版 Prompt"
            />
          </label>

          <h3>状态轨迹</h3>
          <ol class="history">
            <li
              v-for="(entry, index) in detail.history"
              :key="index"
            >
              <span class="at muted">{{ formatDateTime(entry.at) }}</span>
              <span>{{ historyText(entry) }}</span>
              <span class="muted">by {{ entry.by }}</span>
              <span
                v-if="entry.note"
                class="muted note-text"
              >「{{ entry.note }}」</span>
            </li>
          </ol>
        </template>
      </aside>
    </div>
  </section>
</template>

<style scoped>
.badcase {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

h1 {
  margin: 0 0 4px;
  font-size: 20px;
}

.muted {
  color: var(--iq-text-muted, #6b7280);
}

.alert {
  margin: 0;
  padding: 8px 12px;
  border-radius: 8px;
  background: #fef2f2;
  color: #b91c1c;
}

.notice {
  margin: 0;
  padding: 8px 12px;
  border-radius: 8px;
  background: #ecfdf5;
  color: #047857;
}

.stats {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.chip {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  padding: 6px 10px;
  border: 1px solid #e5e7eb;
  border-radius: 999px;
  background: #fff;
  cursor: pointer;
  font-size: 12px;
}

.chip.active {
  border-color: #2563eb;
  background: #eff6ff;
  color: #1d4ed8;
}

.chip.danger strong {
  color: #b91c1c;
}

.avg {
  font-size: 12px;
}

.toolbar {
  display: flex;
  gap: 12px;
  align-items: center;
}

.toolbar label {
  display: flex;
  gap: 6px;
  align-items: center;
  font-size: 12px;
}

.toolbar input {
  width: 220px;
  padding: 6px 8px;
  border: 1px solid #d1d5db;
  border-radius: 6px;
}

.panels {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr);
  gap: 12px;
  align-items: start;
}

.panel {
  padding: 12px;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  background: #fff;
}

.rows {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
  max-height: 640px;
  overflow: auto;
}

.rows li {
  padding: 10px;
  border: 1px solid #eef0f3;
  border-radius: 8px;
  cursor: pointer;
}

.rows li.selected {
  border-color: #2563eb;
  background: #f8faff;
}

.rows li.overdue {
  border-left: 3px solid #dc2626;
}

.row-head {
  display: flex;
  gap: 8px;
  align-items: center;
  font-size: 12px;
}

.id {
  font-weight: 600;
}

.grow {
  flex: 1;
}

.overdue-tag {
  padding: 0 6px;
  border-radius: 999px;
  background: #fee2e2;
  color: #b91c1c;
  font-size: 11px;
}

.question {
  margin: 6px 0;
  font-size: 13px;
  line-height: 1.5;
}

.meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
}

.detail-head {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  justify-content: space-between;
}

.detail-head h2 {
  margin: 0;
  font-size: 16px;
}

.detail-head p {
  margin: 4px 0 0;
  font-size: 13px;
}

.facts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  margin: 12px 0;
}

.facts dt {
  font-size: 11px;
  color: #6b7280;
}

.facts dd {
  margin: 2px 0 0;
  font-size: 12px;
  word-break: break-all;
}

.facts .danger {
  color: #b91c1c;
}

.sql summary {
  cursor: pointer;
  font-size: 12px;
}

.sql pre {
  max-height: 180px;
  overflow: auto;
  padding: 8px;
  border-radius: 6px;
  background: #f8fafc;
  font-size: 11px;
  white-space: pre-wrap;
}

.actions {
  display: flex;
  gap: 8px;
  align-items: flex-end;
  margin: 12px 0 8px;
}

.actions label,
.note {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 11px;
  color: #6b7280;
}

.actions input {
  padding: 6px 8px;
  border: 1px solid #d1d5db;
  border-radius: 6px;
}

.note textarea {
  padding: 6px 8px;
  border: 1px solid #d1d5db;
  border-radius: 6px;
  resize: vertical;
}

button {
  padding: 6px 10px;
  border: 1px solid #d1d5db;
  border-radius: 6px;
  background: #fff;
  cursor: pointer;
  font-size: 12px;
}

button.primary {
  border-color: #2563eb;
  background: #2563eb;
  color: #fff;
}

button.ghost {
  background: #f9fafb;
}

button:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.history {
  margin: 6px 0 0;
  padding-left: 18px;
  font-size: 12px;
  line-height: 1.7;
}

.history .at {
  margin-right: 6px;
}

.note-text {
  margin-left: 6px;
}
</style>
