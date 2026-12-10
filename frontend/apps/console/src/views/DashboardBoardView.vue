<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  createSubscription,
  deleteDashboard,
  deleteSubscription,
  describeFailureText,
  listDashboards,
  listSubscriptions,
  runDashboard,
  sendSubscriptionNow,
  updateSubscription,
} from "@insightql/api";
import type {
  DashboardItem,
  DashboardRun,
  DashboardSubscription,
} from "@insightql/api";
import { QEmptyState, QErrorState, QStatusTag } from "@insightql/ui";

import { formatDateTime } from "../utils/format";

const CHANNELS = [
  { value: "feishu", label: "飞书群" },
  { value: "wecom", label: "企业微信群" },
  { value: "email", label: "邮件" },
] as const;

const VISIBILITY_LABELS: Record<string, string> = {
  private: "仅自己",
  org: "组织可见",
  public: "全员可见",
};

const items = ref<DashboardItem[]>([]);
const selected = ref<DashboardItem | null>(null);
const run = ref<DashboardRun | null>(null);
const subscriptions = ref<DashboardSubscription[]>([]);
const loading = ref(false);
const running = ref(false);
const busy = ref(false);
const failure = ref("");
const notice = ref("");
const filter = ref("");

const form = ref({
  channel: "feishu" as (typeof CHANNELS)[number]["value"],
  target: "dry://demo-group",
  cron: "0 9 * * *",
  enabled: true,
});

const visible = computed(() => {
  const word = filter.value.trim();
  if (!word) return items.value;
  return items.value.filter(
    (item) =>
      item.name.includes(word) || (item.question ?? "").includes(word),
  );
});

const tableColumns = computed(() =>
  (run.value?.columns ?? []).map((key) => ({ key, label: key })),
);

const tableRows = computed<Array<Record<string, unknown>>>(() => {
  if (!run.value) return [];
  return run.value.rows.map((row) => {
    const record: Record<string, unknown> = {};
    run.value?.columns.forEach((key, index) => {
      record[key] = row[index] ?? null;
    });
    return record;
  });
});

async function loadList(): Promise<void> {
  loading.value = true;
  failure.value = "";
  try {
    items.value = await listDashboards();
    if (!selected.value && items.value.length) {
      await select(items.value[0]!);
    }
  } catch (cause) {
    failure.value = messageOf(cause, "看板列表加载失败");
  } finally {
    loading.value = false;
  }
}

async function select(item: DashboardItem): Promise<void> {
  selected.value = item;
  run.value = null;
  notice.value = "";
  await Promise.all([loadSubscriptions(item.id), execute(item.id)]);
}

async function loadSubscriptions(id: number): Promise<void> {
  try {
    subscriptions.value = await listSubscriptions(id);
  } catch {
    subscriptions.value = [];
  }
}

async function execute(id: number): Promise<void> {
  running.value = true;
  failure.value = "";
  try {
    run.value = await runDashboard(id);
  } catch (cause) {
    failure.value = messageOf(cause, "重跑失败，请检查数据范围或看板 SQL");
  } finally {
    running.value = false;
  }
}

async function remove(item: DashboardItem): Promise<void> {
  busy.value = true;
  try {
    await deleteDashboard(item.id);
    notice.value = "看板已删除";
    selected.value = null;
    items.value = items.value.filter((row) => row.id !== item.id);
  } catch (cause) {
    failure.value = messageOf(cause, "删除失败");
  } finally {
    busy.value = false;
  }
}

async function addSubscription(): Promise<void> {
  if (!selected.value) return;
  busy.value = true;
  failure.value = "";
  try {
    const created = await createSubscription(selected.value.id, {
      channel: form.value.channel,
      target: form.value.target.trim(),
      cron: form.value.cron.trim(),
      enabled: form.value.enabled,
    });
    subscriptions.value = [...subscriptions.value, created];
    notice.value = "订阅已创建，下个触发点按北京时间计算";
  } catch (cause) {
    failure.value = messageOf(cause, "订阅创建失败，请检查 cron 与目标地址");
  } finally {
    busy.value = false;
  }
}

async function toggle(sub: DashboardSubscription): Promise<void> {
  try {
    const updated = await updateSubscription(sub.id, { enabled: !sub.enabled });
    subscriptions.value = subscriptions.value.map((row) =>
      row.id === updated.id ? updated : row,
    );
  } catch (cause) {
    failure.value = messageOf(cause, "启停失败");
  }
}

async function removeSub(sub: DashboardSubscription): Promise<void> {
  try {
    await deleteSubscription(sub.id);
    subscriptions.value = subscriptions.value.filter((row) => row.id !== sub.id);
  } catch (cause) {
    failure.value = messageOf(cause, "删除订阅失败");
  }
}

async function sendNow(sub: DashboardSubscription): Promise<void> {
  busy.value = true;
  notice.value = "";
  try {
    const result = await sendSubscriptionNow(sub.id);
    notice.value = result.dry_run
      ? `已试跑（dry-run）：${result.detail ?? "仅记录未真实发送"}`
      : result.ok
        ? `已发送，${result.row_count ?? 0} 行`
        : `发送失败：${result.detail ?? "通道返回异常"}`;
    await loadSubscriptions(sub.dashboard_id);
  } catch (cause) {
    failure.value = messageOf(cause, "发送失败");
  } finally {
    busy.value = false;
  }
}

function messageOf(cause: unknown, fallback: string): string {
  // 统一文案层：网络失败、权限拒绝、业务错各有对应说法，避免把英文原文甩给用户。
  // `fallback` 留作页面语境（例如「重跑失败」）——拼在统一说明前面，仍不泄漏内部细节。
  return `${fallback}：${describeFailureText(cause)}`;
}

function statusTone(status: string | null | undefined): "success" | "danger" | "warning" | "info" {
  if (status === "success") return "success";
  if (status === "dead") return "danger";
  if (status === "failed") return "warning";
  return "info";
}

onMounted(() => {
  void loadList();
});
</script>

<template>
  <section class="boards">
    <header class="page-actions">
      <span class="xs muted">看板固化问题与 SQL，每次打开按当前登录人的数据范围重跑</span>
      <div class="spacer" />
      <QStatusTag
        v-if="items.length"
        :tone="loading ? 'info' : 'success'"
        :label="loading ? '加载中' : `${items.length} 张看板`"
      />
    </header>

    <QErrorState
      v-if="failure"
      title="操作未完成"
      :message="failure"
      @retry="loadList"
    />

    <div class="boards__grid">
      <aside class="boards__list">
        <input
          v-model="filter"
          class="boards__search"
          type="search"
          placeholder="按名称或原问题筛选"
          aria-label="筛选看板"
        >
        <QEmptyState
          v-if="!visible.length && !loading"
          title="还没有看板"
          description="在历史记录里把一条查询保存为看板，这里就会出现。"
        />
        <button
          v-for="item in visible"
          :key="item.id"
          type="button"
          class="boards__card"
          :class="{ 'boards__card--active': selected?.id === item.id }"
          @click="select(item)"
        >
          <span class="boards__card-name">{{ item.name }}</span>
          <span class="boards__card-question">{{ item.question ?? "手工固化看板" }}</span>
          <span class="boards__card-meta">
            {{ VISIBILITY_LABELS[item.visibility] ?? item.visibility }} ·
            {{ formatDateTime(item.updated_at) }}
          </span>
        </button>
      </aside>

      <div class="boards__detail">
        <QEmptyState
          v-if="!selected"
          title="选择左侧看板"
          description="选中后可重跑、查看结果并配置推送订阅。"
        />
        <template v-else>
          <div class="boards__detail-head">
            <div>
              <h2>{{ selected.name }}</h2>
              <p>{{ selected.question ?? "手工固化看板" }}</p>
            </div>
            <div class="boards__actions">
              <button
                type="button"
                class="btn sm"
                :disabled="running"
                @click="execute(selected.id)"
              >
                {{ running ? "重跑中…" : "重跑" }}
              </button>
              <button
                type="button"
                class="btn sm danger"
                :disabled="busy"
                @click="remove(selected)"
              >
                删除
              </button>
            </div>
          </div>

          <p
            v-if="notice"
            class="boards__notice"
          >
            {{ notice }}
          </p>

          <div
            v-if="run"
            class="boards__meta"
          >
            <span>{{ run.row_count }} 行</span>
            <span>{{ run.duration_ms }} ms</span>
            <span>权限指纹 {{ run.policy_hash }}</span>
            <span v-if="run.truncated">已截断（上限 5,000 行）</span>
          </div>

          <div
            v-if="run"
            class="boards__table"
          >
            <table>
              <thead>
                <tr>
                  <th
                    v-for="column in tableColumns"
                    :key="column.key"
                  >
                    {{ column.label }}
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="(row, index) in tableRows"
                  :key="index"
                >
                  <td
                    v-for="column in tableColumns"
                    :key="column.key"
                  >
                    {{ row[column.key] ?? "—" }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <details class="boards__sql">
            <summary>查看固化 SQL</summary>
            <pre>{{ selected.sql_text }}</pre>
          </details>

          <section class="boards__subs">
            <h3>推送订阅</h3>
            <QEmptyState
              v-if="!subscriptions.length"
              title="暂无订阅"
              description="配置一个每日/每周推送，群机器人与邮件都支持。"
            />
            <ul
              v-else
              class="boards__sub-list"
            >
              <li
                v-for="sub in subscriptions"
                :key="sub.id"
              >
                <div class="boards__sub-main">
                  <strong>{{ CHANNELS.find((c) => c.value === sub.channel)?.label ?? sub.channel }}</strong>
                  <span class="boards__sub-target">{{ sub.target }}</span>
                  <code>{{ sub.cron }}</code>
                  <QStatusTag
                    :tone="statusTone(sub.last_status)"
                    :label="sub.enabled ? (sub.last_status ?? '待首次触发') : '已停用'"
                  />
                </div>
                <div class="boards__sub-meta">
                  下次 {{ sub.next_run_at ? formatDateTime(sub.next_run_at) : "—" }} ·
                  失败 {{ sub.fail_count }} 次
                  <span v-if="sub.last_error"> · {{ sub.last_error }}</span>
                </div>
                <div class="boards__sub-actions">
                  <button
                    type="button"
                    class="btn sm"
                    :disabled="busy"
                    @click="sendNow(sub)"
                  >
                    立即试跑
                  </button>
                  <button
                    type="button"
                    class="btn sm"
                    @click="toggle(sub)"
                  >
                    {{ sub.enabled ? "停用" : "启用" }}
                  </button>
                  <button
                    type="button"
                    class="btn sm danger"
                    @click="removeSub(sub)"
                  >
                    删除
                  </button>
                </div>
              </li>
            </ul>

            <form
              class="boards__form"
              @submit.prevent="addSubscription"
            >
              <label>
                渠道
                <select v-model="form.channel">
                  <option
                    v-for="channel in CHANNELS"
                    :key="channel.value"
                    :value="channel.value"
                  >
                    {{ channel.label }}
                  </option>
                </select>
              </label>
              <label>
                目标
                <input
                  v-model="form.target"
                  placeholder="webhook 地址 / 邮箱；dry:// 前缀走演练"
                >
              </label>
              <label>
                cron（北京时间）
                <input
                  v-model="form.cron"
                  placeholder="0 9 * * *"
                >
              </label>
              <button
                type="submit"
                class="btn pri"
                :disabled="busy"
              >
                新增订阅
              </button>
            </form>
          </section>
        </template>
      </div>
    </div>
  </section>
</template>

<style scoped>
.boards {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.boards__grid {
  display: grid;
  grid-template-columns: 296px minmax(0, 1fr);
  gap: 14px;
  align-items: start;
}

.boards__list {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.boards__search {
  height: 30px;
  padding: 0 10px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: #fff;
  color: var(--iq-color-text);
  font-size: 12.5px;
  outline: none;
}

.boards__search:focus {
  border-color: #a5b4fc;
  box-shadow: var(--iq-focus-ring);
}

.boards__card {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 10px 12px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  text-align: left;
  cursor: pointer;
  transition: border-color 0.12s, background 0.12s;
}

.boards__card:hover {
  border-color: #c7d2fe;
}

.boards__card--active {
  border-color: #c7d2fe;
  background: var(--iq-color-primary-soft);
}

.boards__card-name {
  color: var(--iq-color-text);
  font-size: 12.5px;
  font-weight: 600;
}

.boards__card-question {
  color: var(--iq-color-text-muted);
  font-size: 11.5px;
  line-height: 1.5;
}

.boards__card-meta {
  color: var(--iq-color-text-faint);
  font-size: 10.5px;
}

.boards__detail {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
  padding: 14px 16px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
}

.boards__detail-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.boards__detail-head h2 {
  margin: 0 0 3px;
  font-size: 13px;
  font-weight: 600;
}

.boards__detail-head p {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: 11.5px;
  line-height: 1.6;
}

.boards__actions {
  display: flex;
  flex: none;
  gap: 6px;
}

.boards__notice {
  margin: 0;
  padding: 8px 10px;
  border: 1px solid var(--iq-color-primary-border);
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-primary-soft);
  color: var(--iq-color-primary-strong);
  font-size: 11.5px;
}

.boards__meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
}

.boards__table {
  max-height: 360px;
  overflow: auto;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-sm);
}

.boards__table table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 12px;
}

.boards__table thead th {
  position: sticky;
  top: 0;
  padding: 7px 12px;
  background: #fafbfd;
  border-bottom: 1px solid #e9edf3;
  color: var(--iq-color-text-muted);
  font-size: 11px;
  font-weight: 500;
  letter-spacing: 0.02em;
  text-align: left;
  white-space: nowrap;
}

.boards__table td {
  padding: 7px 12px;
  border-bottom: 1px solid #f2f4f8;
  color: var(--iq-color-text);
  white-space: nowrap;
}

.boards__table tbody tr:hover td {
  background: #fbfcfe;
}

.boards__sql {
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-sm);
  overflow: hidden;
}

.boards__sql summary {
  padding: 8px 12px;
  color: var(--iq-color-text-muted);
  font-size: 11.5px;
  cursor: pointer;
}

.boards__sql pre {
  margin: 0;
  padding: 12px 14px;
  overflow-x: auto;
  background: var(--iq-code-bg);
  color: var(--iq-code-text);
  font-family: var(--iq-font-mono);
  font-size: 11.5px;
  line-height: 1.75;
  white-space: pre-wrap;
}

.boards__subs {
  padding-top: 12px;
  border-top: 1px solid var(--iq-color-border-soft);
}

.boards__subs h3 {
  margin: 0 0 8px;
  font-size: 12.5px;
  font-weight: 600;
}

.boards__sub-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0 0 12px;
  padding: 0;
  list-style: none;
}

.boards__sub-list li {
  padding: 10px 12px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-sm);
}

.boards__sub-main {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}

.boards__sub-target {
  color: var(--iq-color-text-muted);
  font-size: 11.5px;
}

.boards__sub-meta {
  margin-top: 4px;
  color: var(--iq-color-text-faint);
  font-size: 10.5px;
}

.boards__sub-actions {
  display: flex;
  gap: 6px;
  margin-top: 8px;
}

.boards__form {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr)) auto;
  gap: 10px;
  align-items: end;
}

.boards__form label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  color: var(--iq-color-text-muted);
  font-size: 11px;
}

.boards__form input,
.boards__form select {
  height: 30px;
  padding: 0 9px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: #fff;
  color: var(--iq-color-text);
  font-size: 12px;
  outline: none;
}

.boards__form input:focus,
.boards__form select:focus {
  border-color: #a5b4fc;
  box-shadow: var(--iq-focus-ring);
}

@media (max-width: 1100px) {
  .boards__grid {
    grid-template-columns: 1fr;
  }

  .boards__form {
    grid-template-columns: 1fr;
  }
}
</style>
