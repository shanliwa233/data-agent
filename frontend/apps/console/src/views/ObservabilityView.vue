<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import { observabilityConfig, reconcileReports } from "@insightql/api";
import type { ObservabilityConfig, ReconcileReport } from "@insightql/api";
import { QEmptyState, QErrorState, QStatusTag } from "@insightql/ui";

import { formatDateTime } from "../utils/format";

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

async function load(): Promise<void> {
  loading.value = true;
  failure.value = "";
  try {
    const [cfg, rows] = await Promise.all([observabilityConfig(), reconcileReports(10)]);
    config.value = cfg;
    reports.value = rows;
  } catch (cause) {
    failure.value = cause instanceof Error ? cause.message : "观测配置加载失败";
  } finally {
    loading.value = false;
  }
}

onMounted(load);
</script>

<template>
  <section class="obs">
    <header class="obs__head">
      <div>
        <h1>观测</h1>
        <p class="muted">
          四路信号各自的职责：指标看趋势与告警，链路看单次慢在哪一步，日志按 trace 串起来，
          LLM 调用去 Langfuse 看 Prompt 与补全。地址由后端下发，端口变了不用改前端。
        </p>
      </div>
      <button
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

    <QErrorState
      v-if="loading"
      title="正在加载观测配置"
    />

    <template v-else-if="config">
      <div class="obs__links">
        <a
          v-for="board in boards"
          :key="board.key"
          class="card"
          :href="board.url"
          target="_blank"
          rel="noreferrer"
        >
          <strong>{{ board.title }}</strong>
          <span class="muted">{{ board.desc }}</span>
          <small>Grafana · {{ board.key }}</small>
        </a>
        <a
          class="card"
          :href="config.langfuse_url"
          target="_blank"
          rel="noreferrer"
        >
          <strong>LLM 链路</strong>
          <span class="muted">按 trace 看 Prompt、补全、token 用量</span>
          <small>Langfuse</small>
        </a>
        <a
          class="card"
          :href="config.loki_url"
          target="_blank"
          rel="noreferrer"
        >
          <strong>日志</strong>
          <span class="muted">按 trace_id 精确捞同一次问数</span>
          <small>Loki</small>
        </a>
        <a
          class="card"
          :href="config.tempo_url"
          target="_blank"
          rel="noreferrer"
        >
          <strong>链路存储</strong>
          <span class="muted">span 树与耗时，30 天</span>
          <small>Tempo</small>
        </a>
      </div>

      <section class="panel">
        <h2>指标口径</h2>
        <p class="muted">
          口径只认后端一份定义，看板与页面不各算一套。指标标签禁止 user_id / query_id / trace_id。
        </p>
        <table>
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
              <td class="muted">{{ item.labels }}</td>
              <td>{{ item.meaning }}</td>
            </tr>
          </tbody>
        </table>
        <p class="hint">
          {{ config.audit_note }}
        </p>
      </section>

      <section class="panel">
        <h2>对账巡检</h2>
        <p class="muted">
          每日全量 + 每 5 分钟快照；差异非 0 的行冻结留证（frozen），P1 告警同时触发。
        </p>
        <QEmptyState
          v-if="!reports.length"
          title="还没有对账记录"
          description="对账在每天 01:10 跑全量，巡检每 5 分钟写快照；也可以手动调 /api/v1/audit/reconcile 触发一次。"
        />
        <table v-else>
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
              <td class="muted">{{ formatDateTime(row.updated_at) }}</td>
            </tr>
          </tbody>
        </table>
        <p
          v-if="frozen.length"
          class="alert"
        >
          有 {{ frozen.length }} 条对账差异未归零，按 P1 处理：先看 outbox 是否卡在 dead，再看审计服务是否拒收。
        </p>
      </section>
    </template>
  </section>
</template>

<style scoped>
.obs {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.obs__head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
}
.obs__head h1 {
  margin: 0 0 6px;
  font-size: 20px;
}
.obs__links {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 12px;
}
.card {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  text-decoration: none;
  color: inherit;
  background: #fff;
}
.card:hover {
  border-color: var(--accent);
}
.card small {
  color: var(--muted);
}
.panel {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 14px;
  background: #fff;
}
.panel h2 {
  margin: 0 0 6px;
  font-size: 15px;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  margin-top: 8px;
}
th,
td {
  text-align: left;
  padding: 6px 8px;
  border-bottom: 1px solid var(--line);
}
th {
  color: var(--muted);
  font-weight: 500;
}
td.bad {
  color: #b91c1c;
  font-weight: 600;
}
code {
  font-size: 12px;
}
.muted {
  color: var(--muted);
}
.hint {
  margin: 10px 0 0;
  font-size: 12px;
  color: #475569;
  background: #f8fafc;
  border-radius: 8px;
  padding: 8px 10px;
}
.alert {
  margin: 0;
  padding: 10px 12px;
  border-radius: 8px;
  background: #fef2f2;
  color: #b91c1c;
  font-size: 13px;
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
</style>