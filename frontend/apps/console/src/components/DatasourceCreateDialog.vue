<script setup lang="ts">
import { computed, reactive, ref } from "vue";

import type { DatasourceCreate } from "@insightql/api";

const emit = defineEmits<{
  submit: [payload: DatasourceCreate];
  close: [];
}>();

const props = withDefaults(
  defineProps<{
    open: boolean;
    submitting?: boolean;
    error?: string;
  }>(),
  { submitting: false, error: "" },
);

const form = reactive<DatasourceCreate>({
  code: "",
  name: "",
  db_type: "mysql",
  host: "127.0.0.1",
  port: 3307,
  db_name: "",
  account_mode: "readonly",
  secret_ref: "kms://ds/",
  max_rows: 5000,
  query_timeout_s: 30,
});

const touched = ref(false);

/** 前端只做体验校验：真正的约束在后端 schema 与认证中心（服务端仍要校验）。 */
const errors = computed<Record<string, string>>(() => {
  const result: Record<string, string> = {};
  if (!/^[a-z][a-z0-9_]{2,31}$/.test(form.code)) {
    result["code"] = "3–32 位，小写字母开头，仅含小写字母、数字与下划线";
  }
  if (!form.name.trim()) {
    result["name"] = "请填写展示名称";
  }
  if (!form.host.trim()) {
    result["host"] = "请填写主机";
  }
  if (!Number.isInteger(form.port) || form.port < 1 || form.port > 65535) {
    result["port"] = "端口需在 1–65535 之间";
  }
  if (!form.db_name.trim()) {
    result["db_name"] = "请填写库名";
  }
  if (!form.secret_ref.startsWith("kms://") || form.secret_ref.length <= 6) {
    result["secret_ref"] = "必须是 KMS 引用（kms://...），不允许填明文口令";
  }
  if (form.max_rows < 1 || form.max_rows > 10000) {
    result["max_rows"] = "1–10000";
  }
  if (form.query_timeout_s < 1 || form.query_timeout_s > 300) {
    result["query_timeout_s"] = "1–300 秒";
  }
  return result;
});

const valid = computed(() => Object.keys(errors.value).length === 0);

function submit(): void {
  touched.value = true;
  if (!valid.value || props.submitting) {
    return;
  }
  emit("submit", { ...form });
}
</script>

<template>
  <div
    v-if="open"
    class="overlay"
    role="presentation"
    @click.self="emit('close')"
  >
    <section
      class="panel"
      role="dialog"
      aria-modal="true"
      aria-labelledby="create-ds-title"
    >
      <header class="panel__head">
        <h2 id="create-ds-title">
          接入数据源
        </h2>
        <button
          type="button"
          class="icon"
          aria-label="关闭"
          @click="emit('close')"
        >
          ×
        </button>
      </header>

      <form
        class="form"
        @submit.prevent="submit"
      >
        <label class="field">
          <span>编码</span>
          <input
            v-model.trim="form.code"
            placeholder="live_dw"
            autocomplete="off"
          >
          <em v-if="touched && errors.code">{{ errors.code }}</em>
        </label>

        <label class="field">
          <span>展示名称</span>
          <input
            v-model.trim="form.name"
            placeholder="直播电商数仓"
            autocomplete="off"
          >
          <em v-if="touched && errors.name">{{ errors.name }}</em>
        </label>

        <div class="grid">
          <label class="field">
            <span>库类型</span>
            <select v-model="form.db_type">
              <option value="mysql">MySQL</option>
              <option value="doris">Doris</option>
              <option value="clickhouse">ClickHouse</option>
              <option value="postgres">PostgreSQL</option>
            </select>
          </label>
          <label class="field">
            <span>账号模式</span>
            <select v-model="form.account_mode">
              <option value="readonly">只读账号</option>
              <option value="sso">SSO 代填</option>
            </select>
          </label>
        </div>

        <div class="grid grid--three">
          <label class="field">
            <span>主机</span>
            <input
              v-model.trim="form.host"
              autocomplete="off"
            >
            <em v-if="touched && errors.host">{{ errors.host }}</em>
          </label>
          <label class="field">
            <span>端口</span>
            <input
              v-model.number="form.port"
              type="number"
              min="1"
              max="65535"
            >
            <em v-if="touched && errors.port">{{ errors.port }}</em>
          </label>
          <label class="field">
            <span>库名</span>
            <input
              v-model.trim="form.db_name"
              placeholder="live_dw"
              autocomplete="off"
            >
            <em v-if="touched && errors.db_name">{{ errors.db_name }}</em>
          </label>
        </div>

        <label class="field">
          <span>凭据引用（KMS）</span>
          <input
            v-model.trim="form.secret_ref"
            placeholder="kms://ds/live_dw_ro"
            autocomplete="off"
          >
          <em v-if="touched && errors.secret_ref">{{ errors.secret_ref }}</em>
          <small>只填引用，不填账号口令；明文口令会被后端直接拒绝。</small>
        </label>

        <div class="grid">
          <label class="field">
            <span>单次返回行数上限</span>
            <input
              v-model.number="form.max_rows"
              type="number"
              min="1"
              max="10000"
            >
            <em v-if="touched && errors.max_rows">{{ errors.max_rows }}</em>
          </label>
          <label class="field">
            <span>查询超时（秒）</span>
            <input
              v-model.number="form.query_timeout_s"
              type="number"
              min="1"
              max="300"
            >
            <em v-if="touched && errors.query_timeout_s">{{ errors.query_timeout_s }}</em>
          </label>
        </div>

        <p
          v-if="error"
          class="form__error"
          role="alert"
        >
          {{ error }}
        </p>

        <footer class="panel__foot">
          <button
            type="button"
            class="btn btn--ghost"
            @click="emit('close')"
          >
            取消
          </button>
          <button
            type="submit"
            class="btn"
            :disabled="submitting"
          >
            {{ submitting ? "提交中…" : "保存并测试连接" }}
          </button>
        </footer>
      </form>
    </section>
  </div>
</template>

<style scoped>
.overlay {
  position: fixed;
  inset: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: var(--iq-space-4);
  background: rgba(15, 23, 42, 0.45);
}

.panel {
  width: min(620px, 100%);
  max-height: 90vh;
  overflow-y: auto;
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-md);
}

.panel__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--iq-space-4) var(--iq-space-5);
  border-bottom: 1px solid var(--iq-color-border);
}

.panel__head h2 {
  margin: 0;
  font-size: var(--iq-font-size-lg);
}

.icon {
  border: 0;
  background: none;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xl);
  line-height: 1;
  cursor: pointer;
}

.form {
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-3);
  padding: var(--iq-space-5);
}

.grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--iq-space-3);
}

.grid--three {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: var(--iq-font-size-sm);
}

.field > span {
  color: var(--iq-color-text-muted);
}

.field input,
.field select {
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  padding: 8px 10px;
  font-size: var(--iq-font-size-sm);
  font-family: inherit;
  background: var(--iq-color-surface);
}

.field input:focus,
.field select:focus {
  outline: none;
  border-color: var(--iq-color-primary);
  box-shadow: var(--iq-focus-ring);
}

.field em {
  color: var(--iq-color-danger);
  font-size: var(--iq-font-size-xs);
  font-style: normal;
}

.field small {
  color: var(--iq-color-text-muted);
  font-size: 11px;
}

.form__error {
  margin: 0;
  padding: 8px 10px;
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-danger-soft);
  color: var(--iq-color-danger);
  font-size: var(--iq-font-size-sm);
}

.panel__foot {
  display: flex;
  justify-content: flex-end;
  gap: var(--iq-space-3);
  padding-top: var(--iq-space-2);
}

.btn {
  border: 1px solid transparent;
  border-radius: var(--iq-radius-sm);
  padding: 9px 16px;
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
  background: transparent;
  border-color: var(--iq-color-border-strong);
  color: var(--iq-color-text);
}

@media (max-width: 560px) {
  .grid,
  .grid--three {
    grid-template-columns: 1fr;
  }
}
</style>