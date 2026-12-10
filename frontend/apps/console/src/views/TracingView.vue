<script setup lang="ts">
import { computed, ref } from "vue";
import { useRoute } from "vue-router";

import { observabilityConfig, observabilityTrace } from "@insightql/api";
import type { ObservabilityConfig, TraceDetail } from "@insightql/api";
import { QEmptyState } from "@insightql/ui";

const route = useRoute();
const traceId = ref<string>(String(route.query.trace_id ?? route.query.query_id ?? ""));
const detail = ref<TraceDetail | null>(null);
const config = ref<ObservabilityConfig | null>(null);
const busy = ref(false);
const failure = ref("");

const narrowest = computed(() => {
  const spans = detail.value?.spans ?? [];
  if (!spans.length) return 0;
  return Math.max(1, Math.min(...spans.map((item) => item.duration_ms)));
});

const scale = computed(() => {
  const total = detail.value?.total_ms ?? 0;
  return total > 0 ? total : 1;
});

function width(start: number, duration: number): string {
  const percent = (duration / scale.value) * 100;
  return `margin-left:${(start / scale.value) * 100}%;width:${Math.max(percent, 0.6)}%`;
}

function tone(name: string, status: string): string {
  if (status === "error") return "bar bar--error";
  if (name.startsWith("t2sql.http")) return "bar bar--http";
  if (name.includes("generate")) return "bar bar--llm";
  return "bar";
}

async function load(): Promise<void> {
  const id = traceId.value.trim();
  if (!id) {
    failure.value = "先填 trace_id 或摘一次问数的 query_id";
    return;
  }
  busy.value = true;
  failure.value = "";
  detail.value = null;
  try {
    config.value = config.value ?? (await observabilityConfig());
    detail.value = await observabilityTrace(id);
  } catch (cause) {
    failure.value = cause instanceof Error ? cause.message : "链路查询失败";
  } finally {
    busy.value = false;
  }
}

function lokiUrl(): string {
  if (!config.value) return "";
  const query = `{service_name="insightql"} | trace_id="${traceId.value.trim()}"`;
  return `${config.value.loki_url}/graph?query=${encodeURIComponent(query)}`;
}

function langfuseUrl(): string {
  if (!config.value) return "";
  return `${config.value.langfuse_url}/project/text2sql/traces/${traceId.value.trim()}`;
}
</script>

<template>
  <section class="tracing">
    <header class="tracing__head">
      <div>
        <h1>链路</h1>
        <p class="muted">
          一次问数在 Tempo 里是一条 trace：<code>t2sql.http</code> 接请求，<code>t2sql.ask</code>
          是父 span，七个业务步各自一段。页面只读代理，避免前端直连 Tempo 跨域。
        </p>
      </div>
    </header>

    <div class="tracing__bar">
      <label>
        <span>trace_id / query_id</span>
        <input
          v-model="traceId"
          placeholder="例如 34fd9fe733e46baea27c18283ce19c93"
          @keyup.enter="load"
        />
      </label>
      <button
        class="primary"
        :disabled="busy"
        @click="load"
      >
        {{ busy ? "查询中…" : "查链路" }}
      </button>
      <a
        v-if="detail && config"
        :href="lokiUrl()"
        target="_blank"
        rel="noreferrer"
      >
        同一 trace 的日志
      </a>
      <a
        v-if="detail && config"
        :href="langfuseUrl()"
        target="_blank"
        rel="noreferrer"
      >
        Prompt 与补全
      </a>
    </div>

    <p
      v-if="failure"
      class="alert"
    >
      {{ failure }}
    </p>

    <QEmptyState
      v-if="!detail && !failure"
      title="还没有查询"
      description="从历史记录里复制一条 query_id，或直接在 Tempo 里找到 trace_id 填进来。"
    />

    <template v-if="detail">
      <div class="kpis">
        <div>
          <span>span 数</span>
          <strong>{{ detail.span_count }}</strong>
        </div>
        <div>
          <span>总耗时</span>
          <strong>{{ Math.round(detail.total_ms) }} ms</strong>
        </div>
        <div>
          <span>最短 span</span>
          <strong>{{ Math.round(narrowest) }} ms</strong>
        </div>
        <div>
          <span>错误 span</span>
          <strong>{{ detail.spans.filter((item) => item.status === "error").length }}</strong>
        </div>
      </div>

      <section class="panel">
        <h2>时间线</h2>
        <ul class="spans">
          <li
            v-for="span in detail.spans"
            :key="span.span_id"
          >
            <div class="spans__label">
              <code>{{ span.name }}</code>
              <small>{{ Math.round(span.duration_ms) }} ms</small>
            </div>
            <div class="spans__track">
              <div
                :class="tone(span.name, span.status)"
                :style="width(span.start_ms, span.duration_ms)"
              />
            </div>
          </li>
        </ul>
      </section>

      <section class="panel">
        <h2>关键属性</h2>
        <p class="muted">
          单元格值、完整 SQL 参数、Authorization 头不进链路；这里只看得到指纹与计数。
        </p>
        <table>
          <thead>
            <tr>
              <th>span</th>
              <th>属性</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="span in detail.spans"
              :key="`attr-${span.span_id}`"
            >
              <td>
                <code>{{ span.name }}</code>
              </td>
              <td>
                <span
                  v-for="(value, key) in span.attributes"
                  :key="`${span.span_id}-${key}`"
                  class="attr"
                >
                  {{ key }}={{ value }}
                </span>
                <span
                  v-if="!Object.keys(span.attributes).length"
                  class="muted"
                >
                  —
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </section>
    </template>
  </section>
</template>

<style scoped>
.tracing {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.tracing__head h1 {
  margin: 0 0 6px;
  font-size: 20px;
}
.tracing__bar {
  display: flex;
  align-items: flex-end;
  gap: 12px;
  flex-wrap: wrap;
}
.tracing__bar label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: #475569;
  min-width: 320px;
}
input {
  font: inherit;
  font-size: 13px;
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 6px 8px;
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
.kpis {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 12px;
}
.kpis div {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  background: #fff;
}
.kpis span {
  color: var(--muted);
  font-size: 12px;
}
.kpis strong {
  font-size: 18px;
}
.panel {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 14px;
  background: #fff;
}
.panel h2 {
  margin: 0 0 8px;
  font-size: 15px;
}
.spans {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.spans li {
  display: grid;
  grid-template-columns: 220px 1fr;
  gap: 10px;
  align-items: center;
}
.spans__label {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
}
.spans__label small {
  color: var(--muted);
}
.spans__track {
  background: #f1f5f9;
  border-radius: 6px;
  height: 16px;
  position: relative;
}
.bar {
  height: 100%;
  border-radius: 6px;
  background: #93c5fd;
}
.bar--llm {
  background: #c4b5fd;
}
.bar--http {
  background: #cbd5e1;
}
.bar--error {
  background: #fca5a5;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
th,
td {
  text-align: left;
  padding: 6px 8px;
  border-bottom: 1px solid var(--line);
  vertical-align: top;
}
th {
  color: var(--muted);
  font-weight: 500;
}
.attr {
  display: inline-block;
  margin: 0 8px 4px 0;
  padding: 1px 6px;
  border-radius: 6px;
  background: #f8fafc;
  color: #334155;
}
.muted {
  color: var(--muted);
}
.alert {
  margin: 0;
  padding: 10px 12px;
  border-radius: 8px;
  background: #fef2f2;
  color: #b91c1c;
  font-size: 13px;
}
</style>