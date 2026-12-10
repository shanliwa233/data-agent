<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";

import { describeFailureText, observabilityConfig, observabilityQueries, observabilityTrace } from "@insightql/api";
import type { ObservabilityConfig, TraceDetail, TraceQuery } from "@insightql/api";
import { QEmptyState, QStatusTag } from "@insightql/ui";

import { formatDateTime } from "../utils/format";
import { lokiExploreUrl, tempoExploreUrl } from "../utils/grafana";

const route = useRoute();
const router = useRouter();

/** 输入框与 URL 共用同一个值：数字 / uuid.hex 是 query_id，32 hex 也可能是 trace_id。 */
const refId = ref<string>(String(route.query.trace_id ?? route.query.query_id ?? ""));
const recent = ref<TraceQuery[]>([]);
const detail = ref<TraceDetail | null>(null);
const config = ref<ObservabilityConfig | null>(null);
const busy = ref(false);
const failure = ref("");
/** 当前这次查询用的 ref，用来高亮左侧选中项（用户填的可能是 query_id 也可能是 trace_id）。 */
const activeRef = ref("");

const current = computed(() =>
  recent.value.find(
    (item) => item.query_id === activeRef.value || item.trace_id === activeRef.value,
  ),
);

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

/** 左侧列表：最近有 trace 的问数，进来就有东西可点，不用记 id。 */
async function loadRecent(): Promise<void> {
  try {
    recent.value = (await observabilityQueries(20)).items;
  } catch {
    // 列表拉不到不挡手工输入，但要让用户知道列表是空的
    recent.value = [];
  }
}

async function load(value?: string): Promise<void> {
  const id = (value ?? refId.value).trim();
  if (!id) {
    failure.value = "从左边点一条，或填 trace_id / query_id";
    return;
  }
  busy.value = true;
  failure.value = "";
  detail.value = null;
  try {
    config.value = config.value ?? (await observabilityConfig());
    const found = await observabilityTrace(id);
    detail.value = found;
    activeRef.value = id;
    refId.value = id;
    // 用 trace_id 归一化 URL：刷新页面还是同一条链路
    await router.replace({ query: { trace_id: found.trace_id } });
  } catch (cause) {
    failure.value = describeFailureText(cause);
  } finally {
    busy.value = false;
  }
}

function lokiUrl(): string {
  if (!config.value) return "";
  return lokiExploreUrl(config.value.grafana_url, detail.value?.trace_id ?? refId.value);
}

function tempoUrl(): string {
  if (!config.value) return "";
  return tempoExploreUrl(config.value.grafana_url, detail.value?.trace_id ?? refId.value);
}

function langfuseUrl(): string {
  if (!config.value) return "";
  const id = detail.value?.trace_id ?? refId.value;
  return `${config.value.langfuse_url}/project/text2sql/traces/${id.trim()}`;
}

async function refresh(): Promise<void> {
  await loadRecent();
  const first = recent.value[0];
  if (first) {
    await load(first.query_id);
  }
}

onMounted(async () => {
  await loadRecent();
  const initial = String(route.query.trace_id ?? route.query.query_id ?? "");
  const first = recent.value[0];
  if (initial) {
    await load(initial);
  } else if (first) {
    await load(first.query_id);
  }
});
</script>

<template>
  <section class="tracing">
    <header class="page-actions">
      <span class="xs muted">一次问数一条 trace：t2sql.http 接请求，t2sql.ask 是父 span，七个业务步各一段</span>
      <div class="spacer" />
      <button
        class="btn sm"
        :disabled="busy"
        @click="refresh"
      >
        刷新列表
      </button>
    </header>

    <div class="tracing__split">
      <aside class="rail">
        <header class="rail__head">
          <b>最近链路</b>
          <span class="faint xs">点一条直接看</span>
        </header>
        <p
          v-if="!recent.length"
          class="rail__empty"
        >
          还没有带链路的历史问数，先去「对话式问数」问一句。
        </p>
        <ul
          v-else
          class="rail__list"
        >
          <li
            v-for="row in recent"
            :key="row.query_id"
          >
            <button
              type="button"
              class="rail__item"
              :class="{
                'rail__item--active':
                  row.query_id === activeRef || row.trace_id === activeRef,
              }"
              @click="load(row.query_id)"
            >
              <span class="rail__q">{{ row.question }}</span>
              <span class="rail__meta">
                <QStatusTag
                  :tone="row.status === 'success' ? 'success' : 'danger'"
                  :label="row.status === 'success' ? '成功' : '失败'"
                />
                <span>{{ row.duration_ms ?? 0 }} ms</span>
                <span class="faint">{{ formatDateTime(row.created_at) }}</span>
              </span>
            </button>
          </li>
        </ul>
      </aside>

      <div class="tracing__pane">
        <div class="card card--pad searchbar">
          <label>
            <span>trace_id / query_id（可选，左边点一条就不用填）</span>
            <input
              v-model="refId"
              placeholder="32 位十六进制 trace_id，或历史里的 query_id"
              @keyup.enter="load()"
            >
          </label>
          <button
            class="btn pri"
            :disabled="busy"
            @click="load()"
          >
            {{ busy ? "查询中…" : "查链路" }}
          </button>
        </div>

        <div
          v-if="current"
          class="card card--pad picked"
        >
          <div class="picked__q">
            {{ current.question }}
          </div>
          <div class="picked__meta">
            <QStatusTag
              :tone="current.status === 'success' ? 'success' : 'danger'"
              :label="current.status === 'success' ? '成功' : '失败'"
            />
            <span>{{ current.duration_ms ?? 0 }} ms</span>
            <span class="faint">{{ current.subject_id }}</span>
            <span class="faint">{{ formatDateTime(current.created_at) }}</span>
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
          </div>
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
          description="左边点一条最近的链路；也可以直接填 32 位 trace_id，或从查询历史复制的 query_id。"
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
              <span class="faint xs">宽度按总耗时归一 · trace {{ detail.trace_id }}</span>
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
      </div>
    </div>
  </section>
</template>

<style scoped>
.tracing {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.tracing__split {
  display: grid;
  grid-template-columns: 268px minmax(0, 1fr);
  gap: 12px;
  align-items: start;
}

.tracing__pane {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.rail {
  display: flex;
  flex-direction: column;
  gap: 6px;
  overflow: hidden;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
}

.rail__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 12px;
  border-bottom: 1px solid var(--iq-color-border-soft);
  font-size: 12px;
}

.rail__empty {
  margin: 0;
  padding: 12px;
  color: var(--iq-color-text-muted);
  font-size: 11px;
  line-height: 1.6;
}

.rail__list {
  display: flex;
  flex-direction: column;
  max-height: 520px;
  margin: 0;
  padding: 4px;
  overflow-y: auto;
  list-style: none;
}

.rail__item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
  padding: 8px 9px;
  border: 1px solid transparent;
  border-radius: var(--iq-radius-sm);
  background: transparent;
  color: inherit;
  text-align: left;
  cursor: pointer;
}

.rail__item:hover {
  background: #f7f9fc;
}

.rail__item--active {
  border-color: #c7d2fe;
  background: #f4f6ff;
}

.rail__q {
  display: -webkit-box;
  overflow: hidden;
  color: var(--iq-color-text);
  font-size: 11.5px;
  line-height: 1.5;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.rail__meta {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--iq-color-text-muted);
  font-size: 10px;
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
  min-width: 260px;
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

.picked {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.picked__q {
  font-size: 13px;
  font-weight: 600;
}

.picked__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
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

@media (max-width: 1080px) {
  .tracing__split {
    grid-template-columns: 1fr;
  }

  .rail__list {
    max-height: 220px;
  }
}
</style>