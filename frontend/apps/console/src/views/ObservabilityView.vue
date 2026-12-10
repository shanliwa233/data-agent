<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import { describeFailureText, observabilityConfig, reconcileReports } from "@insightql/api";
import type { ObservabilityConfig, ReconcileReport } from "@insightql/api";
import { QEmptyState, QErrorState, QStatusTag } from "@insightql/ui";

import { formatDateTime } from "../utils/format";
import { lokiExploreUrl, tempoExploreUrl } from "../utils/grafana";

const config = ref<ObservabilityConfig | null>(null);
const reports = ref<ReconcileReport[]>([]);
const loading = ref(true);
const failure = ref("");

const boards = computed(() => {
  const map = config.value?.dashboards ?? {};
  return [
    { key: "business", title: "业务大盘", desc: "请求量 / 成功率 / P95 / token / EX" },
    { key: "pipeline", title: "流水线（7 步）", desc: "各步耗时与步间落差" },
    { key: "security", title: "安全与审计链路", desc: "越权拒绝、outbox 积压、relay 延迟、对账差异" },
  ].map((item) => ({ ...item, url: map[item.key] ?? "" }));
});

const frozen = computed(() => reports.value.filter((item) => item.frozen));

/** 日志与链路都不在 Loki/Tempo 自带页面里，入口统一走 Grafana Explore 深链。 */
const lokiUrl = computed(() => (config.value ? lokiExploreUrl(config.value.grafana_url) : ""));
const tempoUrl = computed(() => (config.value ? tempoExploreUrl(config.value.grafana_url) : ""));

async function load(): Promise<void> {
  loading.value = true;
  failure.value = "";
  try {
    const [cfg, rows] = await Promise.all([observabilityConfig(), reconcileReports(10)]);
    config.value = cfg;
    reports.value = rows;
  } catch (cause) {
    failure.value = describeFailureText(cause);
  } finally {
    loading.value = false;
  }
}

onMounted(load);
</script>

<template>
  <section class="obs">
    <header class="page-actions">
      <span class="xs muted">指标看趋势、链路看单步、日志按 trace 串、LLM 去 Langfuse 看 Prompt</span>
      <div class="spacer" />
      <button
        class="btn"
        :disabled="loading"
        @click="load"
      >
        刷新
      </button>
    </header>

    <p
      v-if="failure"
      class="alert"
    >
      {{ failure }}
    </p>

    <p
      v-if="loading"
      class="faint xs"
    >
      正在加载观测配置…
    </p>

    <QErrorState
      v-else-if="failure && !config"
      title="观测配置加载失败"
      :message="failure"
      @retry="load"
    />

    <template v-else-if="config">
      <div class="obs__links">
        <a
          v-for="board in boards"
          :key="board.key"
          class="board"
          :href="board.url"
          target="_blank"
          rel="noreferrer"
        >
          <span class="board__title">{{ board.title }}</span>
          <span class="board__desc">{{ board.desc }}</span>
          <span class="board__src">Grafana · {{ board.key }}</span>
        </a>
        <a
          class="board"
          :href="config.langfuse_url"
          target="_blank"
          rel="noreferrer"
        >
          <span class="board__title">LLM 链路</span>
          <span class="board__desc">按 trace 看 Prompt、补全、token 用量</span>
          <span class="board__src">Langfuse</span>
        </a>
        <a
          class="board"
          :href="lokiUrl"
          target="_blank"
          rel="noreferrer"
        >
          <span class="board__title">日志</span>
          <span class="board__desc">按 trace_id 精确捞同一次问数（存储 API 在 :13101，无页面）</span>
          <span class="board__src">Grafana Explore · Loki</span>
        </a>
        <a
          class="board"
          :href="tempoUrl"
          target="_blank"
          rel="noreferrer"
        >
          <span class="board__title">链路存储</span>
          <span class="board__desc">span 树与耗时，30 天（存储 API 在 :3201，无页面）</span>
          <span class="board__src">Grafana Explore · Tempo</span>
        </a>
      </div>

      <section class="panel">
        <header class="panel__head">
          <h2>指标口径</h2>
          <span class="faint xs">口径只认后端一份定义</span>
        </header>
        <div class="panel__body">
          <table class="t">
            <thead>
              <tr>
                <th>指标</th>
                <th>类型</th>
                <th>标签</th>
                <th>含义</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="item in config.metrics"
                :key="item.name"
              >
                <td>
                  <code>{{ item.name }}</code>
                </td>
                <td>{{ item.type }}</td>
                <td class="faint">
                  {{ item.labels }}
                </td>
                <td>{{ item.meaning }}</td>
              </tr>
            </tbody>
          </table>
          <p class="hint">
            {{ config.audit_note }}
          </p>
        </div>
      </section>

      <section class="panel">
        <header class="panel__head">
          <h2>对账巡检</h2>
          <span class="faint xs">差异非 0 即冻结留证 + P1 告警</span>
        </header>
        <div class="panel__body">
          <QEmptyState
            v-if="!reports.length"
            title="还没有对账记录"
            description="对账在每天 01:10 跑全量，巡检每 5 分钟写快照；也可以手动调 /api/v1/audit/reconcile 触发一次。"
          />
          <table
            v-else
            class="t"
          >
            <thead>
              <tr>
                <th>日期</th>
                <th>范围</th>
                <th>差异</th>
                <th>待投递</th>
                <th>relay 延迟</th>
                <th>状态</th>
                <th>更新时间</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in reports"
                :key="`${row.day}-${row.scope}`"
              >
                <td>{{ row.day }}</td>
                <td>{{ row.scope === "daily" ? "日全量" : "巡检快照" }}</td>
                <td :class="{ bad: row.total_diff !== 0 }">
                  {{ row.total_diff }}
                </td>
                <td>{{ row.pending }}</td>
                <td>{{ Math.round(row.lag_seconds) }}s</td>
                <td>
                  <QStatusTag
                    :tone="row.frozen ? 'danger' : 'success'"
                    :label="row.frozen ? '已冻结' : '正常'"
                  />
                </td>
                <td class="faint">
                  {{ formatDateTime(row.updated_at) }}
                </td>
              </tr>
            </tbody>
          </table>
          <p
            v-if="frozen.length"
            class="alert"
          >
            有 {{ frozen.length }} 条对账差异未归零，按 P1 处理：先看 outbox 是否卡在 dead，再看审计服务是否拒收。
          </p>
        </div>
      </section>
    </template>
  </section>
</template>

<style scoped>
.obs {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.obs__links {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(206px, 1fr));
  gap: 10px;
}

.board {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 12px 14px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  color: inherit;
  text-decoration: none;
  transition: border-color 0.12s, background 0.12s;
}

.board:hover {
  border-color: #c7d2fe;
  background: #fbfcff;
}

.board__title {
  color: var(--iq-color-text);
  font-size: 12.5px;
  font-weight: 600;
}

.board__desc {
  color: var(--iq-color-text-muted);
  font-size: 11px;
  line-height: 1.55;
}

.board__src {
  color: var(--iq-color-text-faint);
  font-family: var(--iq-font-mono);
  font-size: 10px;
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

.t tbody tr:last-child td {
  border-bottom: 0;
}

.t td.bad {
  color: var(--iq-color-danger);
  font-weight: 600;
}

.t code {
  font-family: var(--iq-font-mono);
  font-size: 10.5px;
}

.hint {
  margin: 0;
  padding: 8px 10px;
  border: 1px solid var(--iq-color-border-soft);
  border-radius: var(--iq-radius-sm);
  background: #fbfcfd;
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
  line-height: 1.6;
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
</style>
