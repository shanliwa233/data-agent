<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";

import { getAuditStats, listAudit, type AuditQuery, type AuditRow, type AuditStats } from "../api";

/** 认证侧事件范围：与 docs/02 §10.3 的 12 个事件同口径，下拉只给分组常用的几个。 */
const EVENTS: ReadonlyArray<{ value: string; label: string }> = [
  { value: "", label: "全部事件" },
  { value: "login.success", label: "login.success" },
  { value: "login.failed", label: "login.failed" },
  { value: "session.kick", label: "session.kick" },
  { value: "token.issue", label: "token.issue" },
  { value: "policy.update", label: "policy.update" },
  { value: "role.grant", label: "role.grant" },
  { value: "user.disable", label: "user.disable" },
  { value: "app.scope.change", label: "app.scope.change" },
];

const rows = ref<AuditRow[]>([]);
const total = ref(0);
const stats = ref<AuditStats | null>(null);
const loading = ref(false);
const error = ref("");

const query = reactive<AuditQuery>({
  keyword: "",
  event: "",
  result: "",
  from: "",
  to: "",
  page: 1,
  size: 20,
});

const pages = computed(() => Math.max(1, Math.ceil(total.value / query.size)));
const chainOk = computed(() => stats.value?.chain.ok ?? false);

async function load(): Promise<void> {
  loading.value = true;
  error.value = "";
  try {
    const [page, summary] = await Promise.all([listAudit(query), getAuditStats()]);
    rows.value = page.items;
    total.value = page.total;
    stats.value = summary;
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    loading.value = false;
  }
}

function search(): void {
  query.page = 1;
  void load();
}

function reset(): void {
  query.keyword = "";
  query.event = "";
  query.result = "";
  query.from = "";
  query.to = "";
  search();
}

function turnPage(step: number): void {
  const next = query.page + step;
  if (next < 1 || next > pages.value) {
    return;
  }
  query.page = next;
  void load();
}

function resultTag(result: string): string {
  return result === "success" ? "tag-ok" : "tag-danger";
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="card">
    <h2 class="card-title">
      <span>审计日志</span>
      <span class="muted summary">append-only · 哈希链 · 保留 180 天</span>
    </h2>
    <p class="muted hint">
      认证侧审计与业务同事务同步写入（无 outbox，积压恒为 0）；平台侧
      <code class="mono">data.query</code> 的 outbox 积压与每日对账在 InsightQL 侧统计，管理台不跨库读取。
    </p>

    <div class="kpis">
      <div class="kpi">
        <span class="kpi-label">今日写入</span>
        <strong>{{ stats?.today_count ?? "—" }}</strong>
        <span class="muted">条</span>
      </div>
      <div class="kpi">
        <span class="kpi-label">累计</span>
        <strong>{{ stats?.total ?? "—" }}</strong>
        <span class="muted">条</span>
      </div>
      <div class="kpi">
        <span class="kpi-label">hash 链校验</span>
        <strong :class="chainOk ? 'ok' : 'bad'">{{ chainOk ? "连续 ✓" : "异常 ✗" }}</strong>
        <span class="muted">最近 {{ stats?.chain.checked ?? 0 }} 条</span>
      </div>
      <div class="kpi">
        <span class="kpi-label">待发 / 延迟</span>
        <strong>{{ stats?.pending ?? 0 }}</strong>
        <span class="muted">同步写入，无队列</span>
      </div>
    </div>

    <div class="toolbar">
      <label class="field grow">
        <span>检索</span>
        <input
          v-model="query.keyword"
          placeholder="主体 / 资源 / trace_id"
          @keyup.enter="search()"
        >
      </label>
      <label class="field">
        <span>事件</span>
        <select v-model="query.event">
          <option
            v-for="event in EVENTS"
            :key="event.value"
            :value="event.value"
          >
            {{ event.label }}
          </option>
        </select>
      </label>
      <label class="field">
        <span>结果</span>
        <select v-model="query.result">
          <option value="">
            全部
          </option>
          <option value="success">
            success
          </option>
          <option value="failure">
            failure
          </option>
        </select>
      </label>
      <label class="field">
        <span>起始日</span>
        <input
          v-model="query.from"
          type="date"
        >
      </label>
      <label class="field">
        <span>截止日</span>
        <input
          v-model="query.to"
          type="date"
        >
      </label>
      <button
        class="btn btn-primary"
        :disabled="loading"
        @click="search()"
      >
        查询
      </button>
      <button
        class="btn"
        :disabled="loading"
        @click="reset()"
      >
        重置
      </button>
    </div>

    <p
      v-if="error"
      class="notice notice-error"
    >
      {{ error }}
    </p>

    <p
      v-if="stats && !stats.chain.ok"
      class="notice notice-error"
    >
      哈希链校验失败：断点 #{{ stats.chain.newest_id }}（{{ stats.chain.reason }}），请立即按 P1 事件处理。
    </p>

    <table v-if="rows.length > 0">
      <thead>
        <tr>
          <th>时间</th>
          <th>主体</th>
          <th>事件</th>
          <th>对象</th>
          <th>结果</th>
          <th>IP</th>
          <th>hash</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="row.id"
        >
          <td class="mono">
            {{ row.ts }}
          </td>
          <td>{{ row.subject || "—" }}</td>
          <td class="mono">
            {{ row.event }}
          </td>
          <td class="mono muted">
            {{ row.object || "—" }}
          </td>
          <td>
            <span
              class="tag"
              :class="resultTag(row.result)"
            >{{ row.result }}</span>
            <div
              v-if="row.reason"
              class="muted ua"
            >
              {{ row.reason }}
            </div>
          </td>
          <td class="mono">
            {{ row.ip || "—" }}
          </td>
          <td class="mono muted">
            {{ row.hash.slice(0, 8) }}
          </td>
        </tr>
      </tbody>
    </table>
    <p
      v-else-if="!loading"
      class="empty"
    >
      没有符合条件的审计事件
    </p>

    <div
      v-if="total > query.size"
      class="toolbar pager"
    >
      <span class="muted">第 {{ query.page }} / {{ pages }} 页 · 共 {{ total }} 条</span>
      <button
        class="btn"
        :disabled="query.page <= 1"
        @click="turnPage(-1)"
      >
        上一页
      </button>
      <button
        class="btn"
        :disabled="query.page >= pages"
        @click="turnPage(1)"
      >
        下一页
      </button>
    </div>
  </section>
</template>

<style scoped>
.hint {
  margin: 0 0 10px;
  font-size: 11px;
  line-height: 1.7;
}

.summary {
  font-size: 11px;
  font-weight: 400;
}

.kpis {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}

.kpi {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px;
  padding: 10px 12px;
  border: 1px solid var(--iq-color-border);
  border-radius: 10px;
  background: #fff;
}

.kpi-label {
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
}

.kpi strong {
  font-size: 18px;
  font-weight: 600;
  letter-spacing: -0.01em;
}

.kpi .muted {
  font-size: 10.5px;
}

.kpi .ok {
  color: var(--iq-color-success);
}

.kpi .bad {
  color: var(--iq-color-danger);
}

.grow {
  flex: 1;
  min-width: 180px;
}

.ua {
  max-width: 240px;
  overflow: hidden;
  color: var(--iq-color-text-muted);
  font-family: var(--iq-font-mono);
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pager {
  justify-content: flex-end;
  margin-top: 11px;
}

@media (max-width: 900px) {
  .kpis {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>