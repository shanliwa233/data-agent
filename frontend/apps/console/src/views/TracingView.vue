<script setup lang="ts">
import { computed, ref } from "vue";
import { useRoute } from "vue-router";

import { observabilityConfig, observabilityTrace } from "@insightql/api";
import type { ObservabilityConfig, TraceDetail } from "@insightql/api";
import { QEmptyState } from "@insightql/ui";

import { lokiExploreUrl, tempoExploreUrl } from "../utils/grafana";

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
  // Loki 没有自带页面，只能经 Grafana Explore 打开（旧写法 pointer 到 :13101/graph，命中 404）
  return lokiExploreUrl(config.value.grafana_url, traceId.value);
}

function tempoUrl(): string {
  if (!config.value) return "";
  return tempoExploreUrl(config.value.grafana_url, traceId.value);
}

function langfuseUrl(): string {
  if (!config.value) return "";
  return `${config.value.langfuse_url}/project/text2sql/traces/${traceId.value.trim()}`;
}
</script>

<template>
  <section class="tracing">
    <header class="page-actions">
      <span class="xs muted">一次问数一条 trace：t2sql.http 接请求，t2sql.ask 是父 span，七个业务步各一段</span>
      <div class="spacer" />
      <a
        v-if="detail && config"
        class="btn sm"
        :href="lokiUrl()"
        target="_blank"
        rel="noreferrer"
      >
        同一 trace 的日志
      </a>
      <a
        v-if="detail && config"
        class="btn sm"
        :href="tempoUrl()"
        target="_blank"
        rel="noreferrer"
      >
        在 Grafana 打开这条链路
      </a>
      <a
        v-if="detail && config"
        class="btn sm"
        :href="langfuseUrl()"
        target="_blank"
        rel="noreferrer"
      >
        Prompt 与补全
      </a>
    </header>

    <div class="card card--pad searchbar">
      <label>
        <span>trace_id / query_id</span>
        <input
          v-model="traceId"
          placeholder="例如 34fd9fe733e46baea27c18283ce19c93"
          @keyup.enter="load"
        />
      </label>
      <button
        class="btn pri"
        :disabled="busy"
        @click="load"
      >
        {{ busy ? "查询中…" : "查链路" }}
      </button>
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
        <div class="kpi">
          <span class="kpi__lab">span 数</span>
          <strong class="kpi__num">{{ detail.span_count }}</strong>
        </div>
        <div class="kpi">
          <span class="kpi__lab">总耗时</span>
          <strong class="kpi__num">{{ Math.round(detail.total_ms) }} ms</strong>
        </div>
        <div class="kpi">
          <span class="kpi__lab">最短 span</span>
          <strong class="kpi__num">{{ Math.round(narrowest) }} ms</strong>
        </div>
        <div class="kpi">
          <span class="kpi__lab">错误 span</span>
          <strong class="kpi__num">{{ detail.spans.filter((item) => item.status === "error").length }}</strong>
        </div>
      </div>

      <section class="panel">
        <header class="panel__head">
          <h2>时间线</h2>
          <span class="faint xs">宽度按总耗时归一</span>
        </header>
        <div class="panel__body">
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
        </div>
      </section>

      <section class="panel">
        <header class="panel__head">
          <h2>关键属性</h2>
          <span class="faint xs">只记指纹与计数，不记值</span>
        </header>
        <div class="panel__body">
          <table class="t">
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
                    class="faint"
                  >
                    —
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
  </section>
</template>

<style scoped>
.tracing {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.searchbar {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 10px;
}

.searchbar label {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 4px;
  min-width: 300px;
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
}

.searchbar input {
  height: 30px;
  padding: 0 10px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: #fff;
  color: var(--iq-color-text);
  font-family: var(--iq-font-mono);
  font-size: 11.5px;
  outline: none;
}

.searchbar input:focus {
  border-color: #a5b4fc;
  box-shadow: var(--iq-focus-ring);
}

a.btn {
  text-decoration: none;
}

.kpis {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
}

.kpi {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 11px 13px;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
}

.kpi__lab {
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
}

.kpi__num {
  color: var(--iq-color-text);
  font-size: 19px;
  font-weight: 600;
  letter-spacing: -0.01em;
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
  padding: 12px 14px;
}

.spans {
  display: flex;
  flex-direction: column;
  gap: 7px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.spans li {
  display: grid;
  grid-template-columns: 214px minmax(0, 1fr);
  gap: 10px;
  align-items: center;
}

.spans__label {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 11px;
}

.spans__label code {
  overflow: hidden;
  color: var(--iq-color-text);
  font-family: var(--iq-font-mono);
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.spans__label small {
  flex: none;
  color: var(--iq-color-text-faint);
  font-size: 10px;
}

.spans__track {
  position: relative;
  height: 14px;
  border-radius: 4px;
  background: #f1f5f9;
}

.bar {
  height: 100%;
  border-radius: 4px;
  background: #a5b4fc;
}

.bar--llm {
  background: #c4b5fd;
}

.bar--http {
  background: #cbd5e1;
}

.bar--error {
  background: var(--iq-color-danger-border);
}

.t {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 11.5px;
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

.t tbody tr:last-child td {
  border-bottom: 0;
}

.t code {
  font-family: var(--iq-font-mono);
  font-size: 10.5px;
}

.attr {
  display: inline-block;
  margin: 0 6px 4px 0;
  padding: 1px 6px;
  border: 1px solid var(--iq-color-border-soft);
  border-radius: 5px;
  background: #f8fafc;
  color: var(--iq-color-text-muted);
  font-family: var(--iq-font-mono);
  font-size: 10px;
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
