<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";

import { listModels, modelHealth, updateModel } from "@insightql/api";
import type { ModelConfigItem, ModelHealth, ModelList, ModelUpdateIn } from "@insightql/api";
import { QEmptyState, QErrorState, QStatusTag } from "@insightql/ui";

const data = ref<ModelList | null>(null);
const loading = ref(false);
const failure = ref("");
const notice = ref("");
const busyCode = ref("");
const health = ref<Record<string, ModelHealth>>({});
const forms = reactive<Record<string, ModelUpdateIn>>({});

const items = computed(() => data.value?.items ?? []);
const chain = computed(() => data.value?.fallback_chain ?? []);

function describeError(cause: unknown): string {
  return cause instanceof Error ? cause.message : "操作失败，请稍后重试";
}

function statusTone(status: string): "success" | "warning" | "neutral" | "danger" {
  if (status === "active") return "success";
  if (status === "canary") return "warning";
  return "neutral";
}

function fill(model: ModelConfigItem): void {
  forms[model.code] = {
    weight: model.weight,
    status: model.status as ModelUpdateIn["status"],
    price_in: model.price_in,
    price_out: model.price_out,
    concurrency: model.concurrency,
    timeout_ms: model.timeout_ms,
  };
}

function form(code: string): ModelUpdateIn {
  return forms[code] as ModelUpdateIn;
}

function healthOf(code: string): ModelHealth | null {
  return health.value[code] ?? null;
}

async function load(): Promise<void> {
  loading.value = true;
  failure.value = "";
  try {
    const result = await listModels();
    data.value = result;
    result.items.forEach(fill);
  } catch (cause) {
    failure.value = `模型加载失败：${describeError(cause)}`;
  } finally {
    loading.value = false;
  }
}

async function save(model: ModelConfigItem): Promise<void> {
  const form = forms[model.code];
  if (!form) return;
  busyCode.value = model.code;
  failure.value = "";
  notice.value = "";
  try {
    const updated = await updateModel(model.code, form);
    notice.value = `${updated.code} 已保存：权重 ${updated.weight}%，状态 ${updated.status}`;
    await load();
  } catch (cause) {
    failure.value = describeError(cause);
  } finally {
    busyCode.value = "";
  }
}

async function check(model: ModelConfigItem): Promise<void> {
  busyCode.value = model.code;
  try {
    const result = await modelHealth(model.code);
    health.value = { ...health.value, [model.code]: result };
  } catch (cause) {
    failure.value = `${model.code} 自检失败：${describeError(cause)}`;
  } finally {
    busyCode.value = "";
  }
}

function money(value: number): string {
  if (!value) return "—";
  return `¥${value.toFixed(4)}`;
}

onMounted(load);
</script>

<template>
  <section class="stack">
    <header class="page-actions">
      <span class="xs muted">Key 只存 KMS 引用，页面不回显明文；权重用于分流，单价用于成本核算</span>
      <div class="spacer" />
      <div class="chain">
        <span class="faint xs">降级链</span>
        <template
          v-for="(code, index) in chain"
          :key="code"
        >
          <span
            v-if="index"
            class="arrow"
          >→</span>
          <code>{{ code }}</code>
        </template>
      </div>
    </header>

    <p
      v-if="failure"
      class="alert"
      role="alert"
    >
      {{ failure }}
    </p>
    <p
      v-if="notice"
      class="notice"
    >
      {{ notice }}
    </p>

    <QErrorState
      v-if="failure && !items.length"
      :message="failure"
    />
    <QEmptyState
      v-else-if="!items.length && !loading"
      title="尚未注册模型"
    />

    <div class="grid">
      <article
        v-for="model in items"
        :key="model.code"
        class="card model"
      >
        <header class="model__head">
          <div class="model__title">
            <h2>{{ model.code }}</h2>
            <QStatusTag :tone="statusTone(model.status)">
              {{ model.status }}
            </QStatusTag>
          </div>
          <div class="model__sub">
            <span>{{ model.provider }}</span>
            <span class="faint">·</span>
            <span>{{ model.model_name || "未配置模型名" }}</span>
          </div>
          <button
            type="button"
            class="btn sm model__check"
            :disabled="busyCode === model.code"
            @click="check(model)"
          >
            自检
          </button>
        </header>

        <dl class="facts">
          <div><dt>端点</dt><dd>{{ model.endpoint || "未配置" }}</dd></div>
          <div><dt>Key 引用</dt><dd><code>{{ model.secret_ref || "未配置" }}</code></dd></div>
          <div><dt>能力</dt><dd>{{ model.capability }}</dd></div>
          <div><dt>近 7 天</dt><dd>{{ model.usage.calls_7d }} 次 · {{ money(model.usage.cost_7d) }}</dd></div>
          <div><dt>单次成本</dt><dd>{{ money(model.usage.cost_per_call) }}</dd></div>
          <div>
            <dt>自检</dt>
            <dd>
              <QStatusTag
                v-if="healthOf(model.code)"
                :tone="healthOf(model.code)?.configured ? 'success' : 'warning'"
              >
                {{ healthOf(model.code)?.status }}
              </QStatusTag>
              <span
                v-else
                class="faint"
              >未检查</span>
            </dd>
          </div>
        </dl>

        <div
          v-if="form(model.code)"
          class="form-grid"
        >
          <label>
            <span>权重 %</span>
            <input
              v-model.number="form(model.code).weight"
              type="number"
              min="0"
              max="100"
            >
          </label>
          <label>
            <span>状态</span>
            <select v-model="form(model.code).status">
              <option value="active">active</option>
              <option value="canary">canary</option>
              <option value="disabled">disabled</option>
            </select>
          </label>
          <label>
            <span>输入价 / 千 token</span>
            <input
              v-model.number="form(model.code).price_in"
              type="number"
              min="0"
              step="0.0001"
            >
          </label>
          <label>
            <span>输出价 / 千 token</span>
            <input
              v-model.number="form(model.code).price_out"
              type="number"
              min="0"
              step="0.0001"
            >
          </label>
          <label>
            <span>并发</span>
            <input
              v-model.number="form(model.code).concurrency"
              type="number"
              min="1"
              max="64"
            >
          </label>
          <label>
            <span>超时 ms</span>
            <input
              v-model.number="form(model.code).timeout_ms"
              type="number"
              min="1000"
              max="120000"
              step="1000"
            >
          </label>
        </div>

        <footer class="model__foot">
          <span
            v-if="model.fallback_code"
            class="faint xs"
          >降级到 {{ model.fallback_code }}</span>
          <span class="spacer" />
          <button
            type="button"
            class="btn pri sm"
            :disabled="busyCode === model.code"
            @click="save(model)"
          >
            保存
          </button>
        </footer>
      </article>
    </div>
  </section>
</template>

<style scoped>
.stack {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.chain {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.chain code {
  padding: 2px 6px;
  border: 1px solid var(--iq-color-border);
  border-radius: 5px;
  background: #f8fafc;
  font-family: var(--iq-font-mono);
  font-size: 10.5px;
  color: var(--iq-color-text);
}

.arrow {
  color: var(--iq-color-text-faint);
  font-size: 11px;
}

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(400px, 1fr));
  gap: 12px;
}

.model {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 14px 16px;
}

.model__head {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding-right: 64px;
}

.model__title {
  display: flex;
  align-items: center;
  gap: 8px;
}

.model__title h2 {
  margin: 0;
  font-family: var(--iq-font-mono);
  font-size: 12.5px;
  font-weight: 600;
}

.model__sub {
  display: flex;
  gap: 5px;
  color: var(--iq-color-text-muted);
  font-size: 11px;
}

.model__check {
  position: absolute;
  top: 0;
  right: 0;
}

.facts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 16px;
  margin: 0;
  padding: 11px 12px;
  border: 1px solid var(--iq-color-border-soft);
  border-radius: var(--iq-radius-sm);
  background: #fbfcfd;
}

.facts div {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

dt {
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
}

dd {
  margin: 0;
  color: var(--iq-color-text);
  font-size: 11.5px;
  word-break: break-all;
}

.facts code {
  font-family: var(--iq-font-mono);
  font-size: 10.5px;
  color: var(--iq-color-text-muted);
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 9px 11px;
}

.form-grid label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
}

.form-grid input,
.form-grid select {
  height: 30px;
  padding: 0 9px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  background: #fff;
  color: var(--iq-color-text);
  font-family: inherit;
  font-size: 12px;
  outline: none;
}

.form-grid input:focus,
.form-grid select:focus {
  border-color: #a5b4fc;
  box-shadow: var(--iq-focus-ring);
}

.model__foot {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-top: 10px;
  border-top: 1px solid var(--iq-color-border-soft);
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

.notice {
  margin: 0;
  padding: 9px 12px;
  border: 1px solid #a7f3d0;
  border-radius: var(--iq-radius-sm);
  background: #ecfdf5;
  color: var(--iq-color-success);
  font-size: 11.5px;
}
</style>
