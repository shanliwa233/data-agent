<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  createDatasource,
  deleteDatasource,
  listDatasources,
  previewScope,
  syncDatasource,
  testDatasource,
} from "@insightql/api";
import type {
  ConnectionTestResult,
  DataScope,
  Datasource,
  DatasourceCreate,
  SyncDiff,
} from "@insightql/api";
import { QEmptyState, QErrorState, QStatusTag } from "@insightql/ui";

import DatasourceCreateDialog from "../components/DatasourceCreateDialog.vue";
import { useQuery } from "../composables/useQuery";
import { formatDateTime, formatRelative } from "../utils/format";

const list = useQuery(listDatasources);

const notice = ref("");
const failure = ref("");

const createOpen = ref(false);
const createBusy = ref(false);
const createError = ref("");

const busyId = ref<number | null>(null);
const testResults = ref<Record<number, ConnectionTestResult>>({});

const syncDiff = ref<SyncDiff | null>(null);

const scopeTarget = ref<Datasource | null>(null);
const scopeData = ref<DataScope | null>(null);
const scopeLoading = ref(false);

const rows = computed(() => list.data.value ?? []);

/** 认证中心用 `tables: ["*"]` 表示全表：不能当成"1 张表"展示。 */
const scopeTablesLabel = computed(() => {
  const tables = scopeData.value?.tables ?? [];
  if (tables.includes("*")) {
    return "全部表（*）";
  }
  return `${tables.length} 张${tables.length ? `：${tables.join("、")}` : ""}`;
});

const diffEmpty = computed(() => {
  const value = syncDiff.value;
  if (value === null) {
    return false;
  }
  return (
    (value.added_tables ?? []).length === 0 &&
    (value.removed_tables ?? []).length === 0 &&
    (value.changed_tables ?? []).length === 0
  );
});

function describeError(cause: unknown): string {
  return cause instanceof Error ? cause.message : "操作失败，请稍后重试";
}

async function refresh(): Promise<void> {
  failure.value = "";
  await list.refresh();
}

async function submitCreate(payload: DatasourceCreate): Promise<void> {
  createBusy.value = true;
  createError.value = "";
  try {
    const created = await createDatasource(payload);
    createOpen.value = false;
    notice.value = `已接入 ${created.name}（${created.code}），正在做首次连通性测试`;
    await list.refresh();
    await runTest(created);
  } catch (cause) {
    createError.value = describeError(cause);
  } finally {
    createBusy.value = false;
  }
}

async function runTest(target: Datasource): Promise<void> {
  busyId.value = target.id;
  failure.value = "";
  try {
    const result = await testDatasource(target.id);
    testResults.value = { ...testResults.value, [target.id]: result };
  } catch (cause) {
    failure.value = `${target.code} 连通性测试失败：${describeError(cause)}`;
  } finally {
    busyId.value = null;
  }
}

async function runSync(target: Datasource): Promise<void> {
  busyId.value = target.id;
  failure.value = "";
  notice.value = "";
  try {
    const diff = await syncDatasource(target.id);
    syncDiff.value = diff;
    await list.refresh();
  } catch (cause) {
    failure.value = `${target.code} 同步失败：${describeError(cause)}`;
  } finally {
    busyId.value = null;
  }
}

async function openScope(target: Datasource): Promise<void> {
  scopeTarget.value = target;
  scopeData.value = null;
  scopeLoading.value = true;
  failure.value = "";
  try {
    scopeData.value = await previewScope(target.id);
  } catch (cause) {
    failure.value = `${target.code} 的数据范围预览失败：${describeError(cause)}`;
    scopeTarget.value = null;
  } finally {
    scopeLoading.value = false;
  }
}

async function remove(target: Datasource): Promise<void> {
  const confirmed = window.confirm(
    `删除数据源 ${target.code} 会连同已同步的 ${target.id} 号元数据一起移除，问数请求将无法再引用它。确认删除？`,
  );
  if (!confirmed) {
    return;
  }
  busyId.value = target.id;
  failure.value = "";
  try {
    await deleteDatasource(target.id);
    notice.value = `已删除 ${target.code}`;
    await list.refresh();
  } catch (cause) {
    failure.value = `删除 ${target.code} 失败：${describeError(cause)}`;
  } finally {
    busyId.value = null;
  }
}

onMounted(refresh);
</script>

<template>
  <section class="stack">
    <header class="page-head">
      <div>
        <h1>数据源</h1>
        <p class="page-head__hint">
          接入只登记连接与 KMS 引用，口令不落到平台库；同步只更新元数据，不迁移任何业务数据。
        </p>
      </div>
      <div class="page-head__actions">
        <button
          type="button"
          class="btn btn--ghost"
          :disabled="list.loading.value"
          @click="refresh"
        >
          {{ list.loading.value ? "刷新中…" : "刷新" }}
        </button>
        <button
          type="button"
          class="btn"
          @click="createOpen = true"
        >
          接入数据源
        </button>
      </div>
    </header>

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

    <QErrorState
      v-if="list.error.value"
      title="数据源列表加载失败"
      :message="list.error.value"
      @retry="refresh"
    />

    <QEmptyState
      v-else-if="!rows.length && !list.loading.value"
      title="还没有接入数据源"
      description="接入一个只读账号，同步一次 Schema，问数才有可用的表与字段。"
    >
      <template #action>
        <button
          type="button"
          class="btn"
          @click="createOpen = true"
        >
          接入第一个数据源
        </button>
      </template>
    </QEmptyState>

    <div
      v-else
      class="table-wrap"
    >
      <table class="table">
        <thead>
          <tr>
            <th>数据源</th>
            <th>连接</th>
            <th>账号</th>
            <th>元数据</th>
            <th>最近同步</th>
            <th>状态</th>
            <th class="table__actions">
              操作
            </th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in rows"
            :key="item.id"
          >
            <td>
              <p class="cell-title">
                {{ item.name }}
              </p>
              <code class="cell-code">{{ item.code }}</code>
              <p class="cell-meta">
                {{ item.db_type }} · 上限 {{ item.max_rows }} 行 / {{ item.query_timeout_s }}s
              </p>
            </td>
            <td>
              <p class="mono">
                {{ item.host }}:{{ item.port }}
              </p>
              <p class="cell-meta">
                {{ item.db_name }}
              </p>
              <p class="cell-meta mono">
                {{ item.secret_ref }}
              </p>
            </td>
            <td>
              <QStatusTag
                :tone="item.account_mode === 'readonly' ? 'success' : 'info'"
                :label="item.account_mode === 'readonly' ? '只读账号' : 'SSO 代填'"
              />
            </td>
            <td>
              <RouterLink
                class="link-btn"
                :to="`/datasources/${item.id}/tables`"
              >
                查看表与字段
              </RouterLink>
              <p
                v-if="testResults[item.id]"
                class="cell-meta"
              >
                <QStatusTag
                  :tone="testResults[item.id]?.ok ? 'success' : 'danger'"
                  :label="testResults[item.id]?.ok ? `连通 ${testResults[item.id]?.latency_ms}ms` : '连接失败'"
                />
                {{ testResults[item.id]?.message }}
              </p>
            </td>
            <td>
              <p>{{ formatDateTime(item.last_sync_at) }}</p>
              <p class="cell-meta">
                {{ formatRelative(item.last_sync_at) }}
              </p>
            </td>
            <td>
              <QStatusTag
                :tone="item.status === 1 ? 'success' : 'neutral'"
                :label="item.status === 1 ? '启用' : '停用'"
                dot
              />
            </td>
            <td class="table__actions">
              <div class="actions">
                <button
                  type="button"
                  class="link-btn"
                  :disabled="busyId === item.id"
                  @click="runTest(item)"
                >
                  测试连接
                </button>
                <button
                  type="button"
                  class="link-btn"
                  :disabled="busyId === item.id"
                  @click="runSync(item)"
                >
                  {{ busyId === item.id ? "处理中…" : "立即同步" }}
                </button>
                <button
                  type="button"
                  class="link-btn"
                  @click="openScope(item)"
                >
                  数据范围
                </button>
                <button
                  type="button"
                  class="link-btn link-btn--danger"
                  :disabled="busyId === item.id"
                  @click="remove(item)"
                >
                  删除
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 同步 diff -->
    <section
      v-if="syncDiff"
      class="card"
    >
      <header class="card__head">
        <h2>同步结果 · {{ syncDiff.datasource_code }}</h2>
        <div class="card__head-right">
          <QStatusTag
            :tone="diffEmpty ? 'neutral' : 'info'"
            :label="diffEmpty ? '元数据无变化' : '有变更'"
          />
          <button
            type="button"
            class="icon"
            aria-label="关闭"
            @click="syncDiff = null"
          >
            ×
          </button>
        </div>
      </header>

      <p class="card__meta">
        同步于 {{ formatDateTime(syncDiff.synced_at) }} · 共 {{ syncDiff.total_tables }} 张表 /
        {{ syncDiff.total_columns }} 个字段
      </p>

      <p
        v-if="diffEmpty"
        class="hint"
      >
        源库结构与平台记录一致，本次没有新增、下线或改动的表。同步时间已更新。
      </p>

      <template v-else>
        <div
          v-if="(syncDiff.added_tables ?? []).length"
          class="diff-block"
        >
          <p class="diff-block__title">
            新增表（{{ syncDiff.added_tables?.length }}）
          </p>
          <ul class="diff-list">
            <li
              v-for="name in syncDiff.added_tables"
              :key="name"
            >
              <QStatusTag
                tone="success"
                label="+"
              />
              <code>{{ name }}</code>
            </li>
          </ul>
        </div>

        <div
          v-if="(syncDiff.removed_tables ?? []).length"
          class="diff-block"
        >
          <p class="diff-block__title">
            下线表（{{ syncDiff.removed_tables?.length }}）
          </p>
          <ul class="diff-list">
            <li
              v-for="name in syncDiff.removed_tables"
              :key="name"
            >
              <QStatusTag
                tone="danger"
                label="−"
              />
              <code>{{ name }}</code>
            </li>
          </ul>
        </div>

        <div
          v-if="(syncDiff.changed_tables ?? []).length"
          class="diff-block"
        >
          <p class="diff-block__title">
            变更表（{{ syncDiff.changed_tables?.length }}）
          </p>
          <ul class="diff-list diff-list--stack">
            <li
              v-for="change in syncDiff.changed_tables"
              :key="change.table_name"
            >
              <code class="diff-list__table">{{ change.table_name }}</code>
              <span
                v-if="(change.added_columns ?? []).length"
                class="diff-tag diff-tag--add"
              >新增列 {{ change.added_columns?.join("、") }}</span>
              <span
                v-if="(change.removed_columns ?? []).length"
                class="diff-tag diff-tag--del"
              >删除列 {{ change.removed_columns?.join("、") }}</span>
              <span
                v-if="(change.changed_columns ?? []).length"
                class="diff-tag diff-tag--mod"
              >类型/约束变更 {{ change.changed_columns?.join("、") }}</span>
              <span
                v-if="change.comment_changed"
                class="diff-tag diff-tag--mod"
              >注释变更</span>
            </li>
          </ul>
        </div>
      </template>
    </section>

    <!-- 数据范围预览 -->
    <section
      v-if="scopeTarget"
      class="card"
    >
      <header class="card__head">
        <h2>数据范围 · {{ scopeTarget.code }}</h2>
        <div class="card__head-right">
          <span class="card__meta">policy {{ scopeData?.policy_hash ?? "—" }}</span>
          <button
            type="button"
            class="icon"
            aria-label="关闭"
            @click="scopeTarget = null"
          >
            ×
          </button>
        </div>
      </header>
      <p class="hint">
        行级条件与禁止列由认证中心下发，平台只转发不自造；这里是「你当前账号会看到什么」的预览。
      </p>
      <p
        v-if="scopeLoading"
        class="hint"
      >
        正在获取数据范围…
      </p>
      <div
        v-else-if="scopeData"
        class="scope"
      >
        <div class="scope__row">
          <span class="scope__label">可见表</span>
          <span>{{ scopeTablesLabel }}</span>
        </div>
        <div class="scope__row">
          <span class="scope__label">禁止表</span>
          <span>{{ (scopeData.deny_tables ?? []).length ? scopeData.deny_tables.join("、") : "无" }}</span>
        </div>
        <div class="scope__row">
          <span class="scope__label">行级条件</span>
          <code>{{ scopeData.row_filter || "无（全量可见）" }}</code>
        </div>
        <div class="scope__row">
          <span class="scope__label">禁止列</span>
          <span>{{ scopeData.deny_columns.length ? scopeData.deny_columns.join("、") : "无" }}</span>
        </div>
        <div class="scope__row">
          <span class="scope__label">脱敏列</span>
          <span>
            {{
              Object.keys(scopeData.mask_columns).length
                ? Object.entries(scopeData.mask_columns).map(([col, rule]) => `${col}:${rule}`).join("、")
                : "无"
            }}
          </span>
        </div>
        <div class="scope__row">
          <span class="scope__label">缓存</span>
          <span>{{ scopeData.cached ? "命中缓存" : "实时计算" }} · 有效期 {{ scopeData.expires_in }}s</span>
        </div>
      </div>
    </section>

    <DatasourceCreateDialog
      :open="createOpen"
      :submitting="createBusy"
      :error="createError"
      @submit="submitCreate"
      @close="createOpen = false"
    />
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
  max-width: 68ch;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}

.page-head__actions {
  display: flex;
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

.table-wrap {
  overflow-x: auto;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-sm);
}

.table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--iq-font-size-sm);
}

.table th,
.table td {
  padding: var(--iq-space-3) var(--iq-space-4);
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

.table__actions {
  text-align: right;
}

.cell-title {
  margin: 0;
  font-weight: 600;
}

.cell-code {
  display: inline-block;
  margin-top: 2px;
  padding: 1px 6px;
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-neutral-soft);
  color: var(--iq-color-neutral);
  font-family: var(--iq-font-mono);
  font-size: 11px;
}

.cell-meta {
  margin: 4px 0 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.mono {
  margin: 0;
  font-family: var(--iq-font-mono);
  font-size: 12px;
}

.link,
.link-btn {
  color: var(--iq-color-primary);
  font-size: var(--iq-font-size-sm);
  text-decoration: none;
}

.link:hover,
.link-btn:hover {
  text-decoration: underline;
}

.actions {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 6px;
}

.link-btn {
  border: 0;
  padding: 0;
  background: none;
  cursor: pointer;
}

.link-btn:disabled {
  color: var(--iq-color-text-muted);
  cursor: not-allowed;
}

.link-btn--danger {
  color: var(--iq-color-danger);
}

.card {
  padding: var(--iq-space-4) var(--iq-space-5) var(--iq-space-5);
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
  margin-bottom: var(--iq-space-2);
}

.card__head h2 {
  margin: 0;
  font-size: var(--iq-font-size-md);
  font-weight: 600;
}

.card__head-right {
  display: flex;
  align-items: center;
  gap: var(--iq-space-2);
}

.card__meta {
  color: var(--iq-color-text-muted);
  font-family: var(--iq-font-mono);
  font-size: 11px;
}

.icon {
  border: 0;
  background: none;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-lg);
  line-height: 1;
  cursor: pointer;
}

.hint {
  margin: var(--iq-space-2) 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}

.diff-block {
  margin-top: var(--iq-space-3);
}

.diff-block__title {
  margin: 0 0 var(--iq-space-2);
  font-size: var(--iq-font-size-sm);
  font-weight: 600;
}

.diff-list {
  display: flex;
  flex-wrap: wrap;
  gap: var(--iq-space-3);
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: var(--iq-font-size-sm);
}

.diff-list--stack {
  flex-direction: column;
}

.diff-list--stack li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--iq-space-2);
}

.diff-list li {
  display: flex;
  align-items: center;
  gap: 6px;
}

.diff-list__table {
  font-family: var(--iq-font-mono);
  font-size: 12px;
}

.diff-tag {
  padding: 1px 8px;
  border-radius: var(--iq-radius-pill);
  font-size: 11px;
}

.diff-tag--add {
  background: var(--iq-color-success-soft);
  color: var(--iq-color-success);
}

.diff-tag--del {
  background: var(--iq-color-danger-soft);
  color: var(--iq-color-danger);
}

.diff-tag--mod {
  background: var(--iq-color-warning-soft);
  color: var(--iq-color-warning);
}

.scope {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-top: var(--iq-space-2);
}

.scope__row {
  display: grid;
  grid-template-columns: 96px 1fr;
  gap: var(--iq-space-3);
  padding: var(--iq-space-2) 0;
  border-bottom: 1px dashed var(--iq-color-border);
  font-size: var(--iq-font-size-sm);
}

.scope__row:last-child {
  border-bottom: 0;
}

.scope__label {
  color: var(--iq-color-text-muted);
}

.scope code {
  font-family: var(--iq-font-mono);
  font-size: 12px;
}

@media (max-width: 900px) {
  .page-head {
    flex-direction: column;
  }
}
</style>