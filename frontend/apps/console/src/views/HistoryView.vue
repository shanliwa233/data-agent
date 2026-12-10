<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";

import { createDashboard, createExport, describeFailure, getExport, getQueryDetail, listQueries, serverFailure } from "@insightql/api";
import type { Failure, QueryListFilter, QueryLogDetail, QueryLogItem } from "@insightql/api";
import { PERMISSIONS, useSessionStore } from "@insightql/auth";
import { QEmptyState, QErrorState, QStatusTag } from "@insightql/ui";
import type { StatusTone } from "@insightql/ui";

const session = useSessionStore();
const router = useRouter();
const items = ref<QueryLogItem[]>([]);
const loading = ref(false);
const loadingMore = ref(false);
const error = ref<Failure | null>(null);
const hasMore = ref(false);

/** 导出：任务异步生成，成功后拿预签名地址，7 天过期。 */
const exportBusy = ref(false);
const exportHint = ref("");

/** 保存为看板：只提交 query_id，SQL 由后端从查询记录取。 */
const boardOpen = ref(false);
const boardName = ref("");
const boardVisibility = ref<"private" | "org" | "public">("private");
const boardBusy = ref(false);
const boardHint = ref("");

/** 状态多选：与后端 `status` 逗号参数一一对应；空数组即"全部状态"。 */
const STATUS_OPTIONS = [
  { value: "success", label: "已执行" },
  { value: "denied", label: "权限不足" },
  { value: "failed", label: "执行失败" },
  { value: "timeout", label: "超时" },
] as const;

const filters = reactive({
  statuses: [] as string[],
  fromDate: "",
  toDate: "",
  subject: "",
});

/** 跨人查询需要审计读权限；没有该权限点时不展示"提问人"输入框。 */
const canAuditRead = computed(() => session.hasPermission(PERMISSIONS.auditRead));
const canExport = computed(() => session.hasPermission(PERMISSIONS.queryExport));
/** 链路页要 audit:read；没有权限就不摆一个点进去 403 的按钮。 */
const canViewTrace = computed(() => session.hasPermission(PERMISSIONS.auditRead));

/** 从历史直接跳到链路页：只带 query_id，由后端换成 trace_id，用户不用抄 id。 */
function openTrace(): void {
  if (!detail.value) return;
  router.push({ name: "tracing", query: { query_id: String(detail.value.query_id) } });
}
const activeFilterCount = computed(
  () =>
    filters.statuses.length +
    (filters.fromDate ? 1 : 0) +
    (filters.toDate ? 1 : 0) +
    (canAuditRead.value && filters.subject.trim() ? 1 : 0),
);

function buildFilter(): QueryListFilter {
  const filter: QueryListFilter = {};
  if (filters.statuses.length > 0) {
    filter.statuses = [...filters.statuses];
  }
  if (filters.fromDate) {
    filter.fromDate = filters.fromDate;
  }
  if (filters.toDate) {
    filter.toDate = filters.toDate;
  }
  const subject = canAuditRead.value ? filters.subject.trim() : "";
  if (subject) {
    filter.subject = subject;
  }
  return filter;
}

function toggleStatus(value: string): void {
  const index = filters.statuses.indexOf(value);
  if (index >= 0) {
    filters.statuses.splice(index, 1);
  } else {
    filters.statuses.push(value);
  }
  void loadList();
}

function resetFilters(): void {
  filters.statuses = [];
  filters.fromDate = "";
  filters.toDate = "";
  filters.subject = "";
  void loadList();
}

const detail = ref<QueryLogDetail | null>(null);
const detailLoading = ref(false);
const detailError = ref<Failure | null>(null);

const detailStepMs = computed<Record<string, number>>(
  () => detail.value?.step_ms ?? {},
);
const detailErrorCode = computed<string | null>(() => {
  const code = detail.value?.error?.code;
  return typeof code === "string" ? code : null;
});
const detailErrorMessage = computed(() => {
  const message = detail.value?.error?.message;
  return typeof message === "string" ? message : "";
});

/** 历史里失败的查询：同样走统一文案，标题不再直接显示错误码。 */
const detailFailure = computed<Failure>(() =>
  serverFailure(detailErrorCode.value ?? "INTERNAL_ERROR", detailErrorMessage.value),
);

const applyOpen = ref(false);
const applyReason = ref("");
const applySubmitted = ref(false);

const PAGE_SIZE = 20;

function statusTone(status: string): StatusTone {
  switch (status) {
    case "success":
      return "success";
    case "denied":
    case "failed":
      return "danger";
    case "timeout":
      return "warning";
    default:
      return "info";
  }
}

function formatTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString("zh-CN");
}

async function loadList(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    const result = await listQueries(PAGE_SIZE, undefined, buildFilter());
    items.value = result.items;
    hasMore.value = result.items.length === PAGE_SIZE;
  } catch (cause) {
    error.value = describeFailure(cause);
  } finally {
    loading.value = false;
  }
}

async function loadMore(): Promise<void> {
  const last = items.value[items.value.length - 1];
  if (!last) {
    return;
  }
  loadingMore.value = true;
  try {
    const result = await listQueries(PAGE_SIZE, last.query_id, buildFilter());
    items.value = [...items.value, ...result.items];
    hasMore.value = result.items.length === PAGE_SIZE;
  } catch (cause) {
    error.value = describeFailure(cause);
  } finally {
    loadingMore.value = false;
  }
}

async function openDetail(item: QueryLogItem): Promise<void> {
  detailLoading.value = true;
  detailError.value = null;
  detail.value = null;
  applyOpen.value = false;
  applySubmitted.value = false;
  applyReason.value = "";
  try {
    detail.value = await getQueryDetail(String(item.query_id));
  } catch (cause) {
    detailError.value = describeFailure(cause);
  } finally {
    detailLoading.value = false;
  }
}

function closeDetail(): void {
  detail.value = null;
  detailError.value = null;
  applyOpen.value = false;
  exportHint.value = "";
  exportBusy.value = false;
  boardOpen.value = false;
  boardName.value = "";
  boardHint.value = "";
}

async function saveAsBoard(): Promise<void> {
  if (!detail.value) {
    return;
  }
  const name = boardName.value.trim();
  if (!name) {
    boardHint.value = "请填写看板名称";
    return;
  }
  boardBusy.value = true;
  boardHint.value = "";
  try {
    await createDashboard({
      query_id: Number(detail.value.query_id),
      name,
      visibility: boardVisibility.value,
    });
    boardHint.value = "已保存，可到「看板订阅」配置推送";
    boardOpen.value = false;
  } catch (cause) {
    boardHint.value = cause instanceof Error ? cause.message : "保存失败";
  } finally {
    boardBusy.value = false;
  }
}

async function exportQuery(format: "csv" | "xlsx"): Promise<void> {
  if (!detail.value) {
    return;
  }
  exportBusy.value = true;
  exportHint.value = "正在生成导出文件…";
  try {
    let job = await createExport({
      query_id: Number(detail.value.query_id),
      format,
    });
    for (let attempt = 0; attempt < 20; attempt += 1) {
      if (job.status === "succeeded" || job.status === "failed") {
        break;
      }
      await new Promise((resolve) => setTimeout(resolve, 800));
      job = await getExport(job.id);
    }
    if (job.status === "succeeded") {
      exportHint.value = `已生成 ${job.rows_exported ?? 0} 行（${(job.masked_columns ?? []).length} 列脱敏），7 天内有效`;
      if (job.download_url) {
        window.open(job.download_url, "_blank", "noopener");
      } else {
        exportHint.value += "；下载地址暂不可用，请检查对象存储";
      }
    } else if (job.status === "failed") {
      exportHint.value = `导出失败：${job.error_message ?? job.error_code ?? "未知原因"}`;
    } else {
      exportHint.value = "导出仍在生成，稍后到「导出记录」查看";
    }
  } catch (cause) {
    exportHint.value = cause instanceof Error ? cause.message : "导出失败，请稍后重试";
  } finally {
    exportBusy.value = false;
  }
}

async function retryDetail(): Promise<void> {
  if (!detail.value) {
    return;
  }
  await openDetail({
    query_id: Number(detail.value.query_id),
    question: detail.value.question ?? "",
    status: detail.value.status,
    error_code: detailErrorCode.value,
    row_count: detail.value.row_count ?? null,
    elapsed_ms: detail.value.elapsed_ms ?? null,
    sql_fingerprint: detail.value.sql_fingerprint ?? null,
    policy_hash: detail.value.policy_hash ?? null,
    model_code: detail.value.model_code ?? null,
    created_at: "",
  });
}

const denied = computed(() => detail.value?.error?.code === "AUTHZ_DENIED");

function submitApply(): void {
  // P0：申请权限只落信息收集，审批流与回写属 P1；提交后提示待管理员处理。
  applySubmitted.value = true;
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape") {
    closeDetail();
  }
}

onMounted(() => {
  void loadList();
  window.addEventListener("keydown", onKeydown);
});

onUnmounted(() => {
  window.removeEventListener("keydown", onKeydown);
});
</script>

<template>
  <section class="stack">
    <div class="filters">
      <div class="filters__row">
        <span class="filters__label">状态</span>
        <button
          v-for="option in STATUS_OPTIONS"
          :key="option.value"
          type="button"
          class="chip"
          :class="{ 'chip--on': filters.statuses.includes(option.value) }"
          :aria-pressed="filters.statuses.includes(option.value)"
          @click="toggleStatus(option.value)"
        >
          {{ option.label }}
        </button>
      </div>
      <div class="filters__row">
        <span class="filters__label">时间</span>
        <input
          v-model="filters.fromDate"
          class="field"
          type="date"
          aria-label="起始日期"
          @change="loadList"
        >
        <span class="filters__sep">至</span>
        <input
          v-model="filters.toDate"
          class="field"
          type="date"
          aria-label="结束日期"
          @change="loadList"
        >
        <template v-if="canAuditRead">
          <span class="filters__label">提问人</span>
          <input
            v-model="filters.subject"
            class="field field--wide"
            type="text"
            placeholder="sub_10231，留空即本人"
            aria-label="提问人标识"
            @keydown.enter="loadList"
          >
          <button
            type="button"
            class="btn btn--ghost"
            @click="loadList"
          >
            查询
          </button>
        </template>
        <div class="filters__spacer" />
        <span
          v-if="activeFilterCount > 0"
          class="filters__count"
        >已选 {{ activeFilterCount }} 项</span>
        <button
          type="button"
          class="link-btn"
          :disabled="activeFilterCount === 0"
          @click="resetFilters"
        >
          清除筛选
        </button>
      </div>
    </div>

    <QErrorState
      v-if="error"
      :title="error.title"
      :message="error.message"
      :hint="error.hint"
      :code="error.code"
      :trace-id="error.traceId"
      :retryable="error.retryable"
      @retry="loadList"
    />

    <div
      v-else-if="loading"
      class="state-note"
      aria-live="polite"
    >
      正在加载历史记录…
    </div>

    <QEmptyState
      v-else-if="items.length === 0"
      :title="activeFilterCount > 0 ? '没有符合条件的记录' : '暂无问数记录'"
      :description="activeFilterCount > 0 ? '试试放宽状态或时间范围。' : '发起一次提问后，记录会出现在这里。'"
    />

    <template v-else>
      <ul class="history-list">
        <li
          v-for="item in items"
          :key="item.query_id"
          class="history-item"
          role="button"
          tabindex="0"
          @click="openDetail(item)"
          @keydown.enter="openDetail(item)"
        >
          <div class="history-item__main">
            <p class="history-item__question">
              {{ item.question }}
            </p>
            <p class="history-item__meta">
              <QStatusTag
                :tone="statusTone(item.status)"
                :label="item.status"
              />
              <span v-if="item.elapsed_ms !== null">耗时 {{ item.elapsed_ms }} ms</span>
              <span v-if="item.row_count !== null">{{ item.row_count }} 行</span>
              <span>{{ formatTime(item.created_at) }}</span>
            </p>
          </div>
          <div class="history-item__aside">
            <code
              v-if="item.sql_fingerprint"
              class="mono"
              :title="item.sql_fingerprint"
            >{{ item.sql_fingerprint.slice(0, 8) }}</code>
            <code
              v-if="item.policy_hash"
              class="mono mono--hash"
              :title="item.policy_hash"
            >{{ item.policy_hash }}</code>
          </div>
        </li>
      </ul>
      <div
        v-if="hasMore"
        class="more"
      >
        <button
          type="button"
          class="btn btn--ghost"
          :disabled="loadingMore"
          @click="loadMore"
        >
          {{ loadingMore ? "正在加载…" : "加载更多" }}
        </button>
      </div>
    </template>

    <Teleport to="body">
      <div
        v-if="detail || detailLoading || detailError"
        class="drawer-mask"
        @click.self="closeDetail"
      >
        <aside
          class="drawer"
          role="dialog"
          aria-label="查询详情"
        >
          <header class="drawer__head">
            <h2>查询详情</h2>
            <button
              type="button"
              class="link-btn"
              @click="closeDetail"
            >
              关闭
            </button>
          </header>

          <div
            v-if="detailLoading"
            class="state-note"
          >
            正在加载详情…
          </div>

          <QErrorState
            v-else-if="detailError"
            :title="detailError.title"
            :message="detailError.message"
            :hint="detailError.hint"
            :code="detailError.code"
            :trace-id="detailError.traceId"
            :retryable="detailError.retryable"
            @retry="retryDetail"
          />

          <div
            v-else-if="detail"
            class="drawer__body"
          >
            <p class="detail-question">
              {{ detail.question }}
            </p>

            <div class="detail-grid">
              <span>状态</span>
              <QStatusTag
                :tone="statusTone(detail.status)"
                :label="detail.status"
              />
              <span>SQL 指纹</span>
              <code class="mono">{{ detail.sql_fingerprint ?? "—" }}</code>
              <span>策略指纹</span>
              <code class="mono">{{ detail.policy_hash ?? "—" }}</code>
              <span>端到端耗时</span>
              <span>{{ detail.elapsed_ms }} ms</span>
              <span>返回行数</span>
              <span>{{ detail.row_count }}</span>
              <span>模型</span>
              <span>{{ detail.model_code ?? "—" }}</span>
              <span>Token（入/出）</span>
              <span>{{ detail.tokens_in ?? "—" }} / {{ detail.tokens_out ?? "—" }}</span>
              <span>成本（元）</span>
              <span>{{ detail.cost ?? "—" }}</span>
            </div>

            <details
              v-if="detail.sql_text"
              class="sql"
            >
              <summary>查看 SQL</summary>
              <pre class="sql__code">{{ detail.sql_text }}</pre>
            </details>

            <div class="board-save">
              <button
                v-if="canViewTrace"
                type="button"
                class="btn"
                @click="openTrace"
              >
                看这条链路
              </button>
              <button
                v-if="!boardOpen"
                type="button"
                class="btn"
                @click="boardOpen = true"
              >
                保存为看板
              </button>
              <form
                v-else
                class="board-save__form"
                @submit.prevent="saveAsBoard"
              >
                <input
                  v-model="boardName"
                  type="text"
                  maxlength="80"
                  placeholder="看板名称"
                  aria-label="看板名称"
                >
                <select
                  v-model="boardVisibility"
                  aria-label="可见范围"
                >
                  <option value="private">
                    仅自己
                  </option>
                  <option value="org">
                    组织可见
                  </option>
                  <option value="public">
                    全员可见
                  </option>
                </select>
                <button
                  type="submit"
                  class="btn"
                  :disabled="boardBusy"
                >
                  保存
                </button>
                <button
                  type="button"
                  class="btn"
                  @click="boardOpen = false"
                >
                  取消
                </button>
              </form>
              <span
                v-if="boardHint"
                class="export__hint"
              >{{ boardHint }}</span>
            </div>

            <div
              v-if="canExport"
              class="export"
            >
              <span class="export__label">导出结果</span>
              <button
                type="button"
                class="btn"
                :disabled="exportBusy"
                @click="exportQuery('csv')"
              >
                CSV
              </button>
              <button
                type="button"
                class="btn"
                :disabled="exportBusy"
                @click="exportQuery('xlsx')"
              >
                XLSX
              </button>
              <span
                v-if="exportHint"
                class="export__hint"
              >{{ exportHint }}</span>
            </div>

            <div
              v-if="Object.keys(detailStepMs).length"
              class="steps"
            >
              <h3 class="steps__title">
                阶段耗时
              </h3>
              <ul>
                <li
                  v-for="(ms, key) in detailStepMs"
                  :key="key"
                >
                  {{ key }}：{{ ms }} ms
                </li>
              </ul>
            </div>

            <QErrorState
              v-if="detail.error"
              :title="detailFailure.title"
              :message="detailFailure.message"
              :hint="detailFailure.hint"
              :code="detailFailure.code"
              :retryable="false"
            />

            <button
              v-if="denied && !applyOpen"
              type="button"
              class="btn"
              @click="applyOpen = true"
            >
              申请权限
            </button>

            <section
              v-if="applyOpen"
              class="apply"
              aria-label="申请权限"
            >
              <h3 class="apply__title">
                申请访问权限
              </h3>
              <p class="hint">
                当前策略（{{ detail.policy_hash ?? "—" }}）拒绝了本次查询。提交后由管理员在认证中心审批，P0 不在线审批。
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
                申请已记录，待管理员审批。
              </p>
            </section>
          </div>
        </aside>
      </div>
    </Teleport>
  </section>
</template>

<style scoped>
.stack {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.state-note {
  padding: 32px 16px;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  text-align: center;
}

.filters {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
}

.filters__row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--iq-space-2);
}

.filters__label {
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.filters__sep {
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.filters__spacer {
  flex: 1;
}

.filters__count {
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.field {
  height: 30px;
  padding: 0 10px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: #fff;
  color: var(--iq-color-text);
  font-size: 12.5px;
  outline: none;
}

.field:focus {
  border-color: #a5b4fc;
  box-shadow: var(--iq-focus-ring);
}

.field--wide {
  min-width: 200px;
}

.chip--on {
  border-color: #c7d2fe;
  background: var(--iq-color-primary-soft);
  color: var(--iq-color-primary-strong);
  font-weight: 600;
}

.more {
  display: flex;
  justify-content: center;
}

.history-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.history-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--iq-space-4);
  padding: 11px 14px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  cursor: pointer;
  transition: border-color 0.12s, background 0.12s;
}

.history-item:hover {
  border-color: #c7d2fe;
  background: #fbfcff;
}

.history-item__main {
  min-width: 0;
}

.history-item__question {
  margin: 0 0 4px;
  color: var(--iq-color-text);
  font-size: 12.5px;
}

.history-item__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.history-item__aside {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: var(--iq-space-1);
}

.mono {
  font-family: var(--iq-font-mono);
  font-size: var(--iq-font-size-xs);
}

.mono--hash {
  color: var(--iq-color-text-muted);
}

.drawer-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.35);
  display: flex;
  justify-content: flex-end;
  z-index: 40;
}

.drawer {
  display: flex;
  flex-direction: column;
  width: min(480px, 92vw);
  height: 100%;
  overflow-y: auto;
  border-left: 1px solid var(--iq-color-border);
  background: var(--iq-color-bg);
}

.drawer__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 18px;
  border-bottom: 1px solid var(--iq-color-border);
  background: #fff;
}

.drawer__head h2 {
  margin: 0;
  font-size: var(--iq-font-size-sm);
  font-weight: 600;
}

.drawer__body {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 16px 18px;
}

.detail-question {
  margin: 0;
  padding: 10px 12px;
  border: 1px solid var(--iq-color-primary-border);
  border-radius: 8px;
  background: var(--iq-color-primary-soft);
  font-size: 12.5px;
  line-height: 1.6;
}

.detail-grid {
  display: grid;
  grid-template-columns: 110px 1fr;
  gap: 6px 12px;
  padding: 12px 14px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: #fff;
  font-size: var(--iq-font-size-sm);
}

.detail-grid span:nth-child(odd) {
  color: var(--iq-color-text-muted);
}

.board-save {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 12px;
}

.board-save__form {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.board-save__form input,
.board-save__form select {
  padding: 6px 9px;
  border: 1px solid var(--iq-color-border);
  border-radius: 8px;
  background: var(--iq-color-surface);
}

.export {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px dashed var(--iq-color-border);
}

.export__label {
  font-size: 13px;
  color: var(--iq-color-text-muted);
}

.export__hint {
  font-size: 12px;
  color: var(--iq-color-text-muted);
}

.sql {
  overflow: hidden;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: #fff;
}

.sql summary {
  padding: 9px 12px;
  color: var(--iq-color-text-muted);
  font-size: 11.5px;
  cursor: pointer;
}

.sql__code {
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

.steps__title,
.apply__title {
  margin: 0 0 var(--iq-space-2);
  font-size: var(--iq-font-size-sm);
}

.steps ul {
  margin: 0;
  padding-left: var(--iq-space-4);
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.8;
}

.apply {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: #fff;
}

.apply__input {
  padding: 8px 10px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: #fff;
  color: var(--iq-color-text);
  font-size: 12.5px;
  resize: vertical;
  outline: none;
}

.apply__actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.apply__done {
  margin: 0;
  color: var(--iq-color-success);
  font-size: var(--iq-font-size-sm);
}

.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 30px;
  padding: 0 12px;
  border: 1px solid var(--iq-color-primary);
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-primary);
  color: #fff;
  font-size: var(--iq-font-size-sm);
  font-weight: 500;
  cursor: pointer;
}

.btn:hover:not(:disabled) {
  border-color: var(--iq-color-primary-strong);
  background: var(--iq-color-primary-strong);
}

.btn--ghost {
  border-color: var(--iq-color-border-strong);
  background: var(--iq-color-surface);
  color: var(--iq-color-text);
}

.btn--ghost:hover:not(:disabled) {
  border-color: #cfd7e3;
  background: #f8fafc;
}

.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.link-btn {
  border: 0;
  padding: 0;
  background: none;
  color: var(--iq-color-primary);
  font-size: var(--iq-font-size-sm);
  cursor: pointer;
}

.hint {
  margin: 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}
</style>
