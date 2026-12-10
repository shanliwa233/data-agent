<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";

import { listApps, updateApp, type AppItem } from "../api";

const apps = ref<AppItem[]>([]);
const loading = ref(false);
const saving = ref(false);
const error = ref("");
const message = ref("");
const selectedId = ref(0);

const draft = reactive({
  redirectUris: "",
  scopes: [] as string[],
  tokenTtl: 3600,
  status: 1,
  reason: "",
});

const SCOPES: ReadonlyArray<{ code: string; label: string }> = [
  { code: "openid", label: "openid（必需）" },
  { code: "profile", label: "profile" },
  { code: "email", label: "email" },
  { code: "offline_access", label: "offline_access" },
];

/** 事件订阅是平台固定配置（docs/03 §4.1）：这里只读展示，避免页面与配置两套真相。 */
const EVENTS: ReadonlyArray<{ code: string; label: string }> = [
  { code: "user.created", label: "用户创建" },
  { code: "user.disabled", label: "用户停用（吊销会话）" },
  { code: "role.changed", label: "角色或权限变更" },
  { code: "policy.changed", label: "策略变更（清空权限缓存）" },
];

const selected = computed(() => apps.value.find((app) => app.id === selectedId.value) ?? null);

function select(app: AppItem): void {
  selectedId.value = app.id;
  draft.redirectUris = app.redirectUris.join("\n");
  draft.scopes = [...app.scopes];
  draft.tokenTtl = app.tokenTtl;
  draft.status = app.status;
  draft.reason = "";
  error.value = "";
  message.value = "";
}

async function load(): Promise<void> {
  loading.value = true;
  error.value = "";
  try {
    apps.value = await listApps();
    const current = apps.value.find((app) => app.id === selectedId.value);
    if (current) {
      select(current);
    } else if (apps.value.length > 0) {
      const first = apps.value[0];
      if (first) {
        select(first);
      }
    }
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    loading.value = false;
  }
}

function toggleScope(code: string, checked: boolean): void {
  if (code === "openid") {
    return;
  }
  if (checked) {
    if (!draft.scopes.includes(code)) {
      draft.scopes = [...draft.scopes, code];
    }
  } else {
    draft.scopes = draft.scopes.filter((item) => item !== code);
  }
}

/**
 * 回调白名单按行提交，空行忽略；前端不做合法性判断，
 * 由认证中心统一校验 https / 本机 http / 无通配符，避免两套规则漂移。
 */
async function save(): Promise<void> {
  const app = selected.value;
  if (!app) {
    return;
  }
  saving.value = true;
  error.value = "";
  message.value = "";
  try {
    const updated = await updateApp(app.id, {
      redirectUris: draft.redirectUris
        .split("\n")
        .map((line) => line.trim())
        .filter((line) => line.length > 0),
      scopes: [...draft.scopes],
      tokenTtl: Number(draft.tokenTtl),
      status: draft.status,
      reason: draft.reason.trim(),
    });
    apps.value = apps.value.map((item) => (item.id === updated.id ? updated : item));
    select(updated);
    message.value = `已保存 ${updated.code}，当前回调 ${updated.redirectUris.length} 条`;
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    saving.value = false;
  }
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="card">
    <h2 class="card-title">
      <span>应用接入</span>
      <button
        class="btn"
        :disabled="loading"
        @click="load()"
      >
        刷新
      </button>
    </h2>
    <p class="muted hint">
      管理 OIDC 客户端的回调白名单、scope 与令牌有效期。client_secret 只在创建时展示一次，本页读不到哈希。
    </p>

    <p
      v-if="error"
      class="notice notice-error"
    >
      {{ error }}
    </p>
    <p
      v-if="message"
      class="notice"
    >
      {{ message }}
    </p>

    <table v-if="apps.length > 0">
      <thead>
        <tr>
          <th>应用</th>
          <th>client_id</th>
          <th>回调</th>
          <th>scope</th>
          <th>TTL</th>
          <th>状态</th>
          <th />
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="app in apps"
          :key="app.id"
          :class="{ 'row-active': app.id === selectedId }"
        >
          <td>
            <strong>{{ app.name }}</strong>
            <div class="mono muted">
              {{ app.code }}
            </div>
          </td>
          <td class="mono">
            {{ app.clientId }}
          </td>
          <td>{{ app.redirectUris.length }} 条</td>
          <td class="mono">
            {{ app.scopes.join(" ") }}
          </td>
          <td>{{ app.tokenTtl }}s</td>
          <td>
            <span
              class="tag"
              :class="app.status === 1 ? 'tag-ok' : 'tag-danger'"
            >{{ app.status === 1 ? "启用" : "停用" }}</span>
          </td>
          <td>
            <button
              class="btn-link"
              @click="select(app)"
            >
              {{ app.id === selectedId ? "编辑中" : "编辑" }}
            </button>
          </td>
        </tr>
      </tbody>
    </table>
    <p
      v-else-if="!loading"
      class="empty"
    >
      还没有接入应用
    </p>
  </section>

  <section
    v-if="selected"
    class="card"
  >
    <h3 class="card-title">
      <span>编辑 {{ selected.name }}</span>
      <span class="mono muted">创建于 {{ selected.createdAt }}</span>
    </h3>

    <form @submit.prevent="save()">
      <label class="field block">
        <span>回调白名单（每行一个，必须精确匹配；仅 https 或本机 http）</span>
        <textarea
          v-model="draft.redirectUris"
          rows="4"
          class="mono"
          placeholder="https://bi.example.com/oauth/callback"
        />
      </label>

      <div class="scope-row">
        <label
          v-for="scope in SCOPES"
          :key="scope.code"
          class="check"
        >
          <input
            type="checkbox"
            :checked="draft.scopes.includes(scope.code)"
            :disabled="scope.code === 'openid'"
            @change="toggleScope(scope.code, ($event.target as HTMLInputElement).checked)"
          >
          {{ scope.label }}
        </label>
      </div>

      <div class="toolbar">
        <label class="field">
          <span>令牌有效期（秒，300 ~ 86400）</span>
          <input
            v-model.number="draft.tokenTtl"
            type="number"
            min="300"
            max="86400"
          >
        </label>
        <label class="field">
          <span>状态</span>
          <select v-model.number="draft.status">
            <option :value="1">启用</option>
            <option :value="0">停用</option>
          </select>
        </label>
        <label class="field grow">
          <span>变更原因（写入审计）</span>
          <input
            v-model="draft.reason"
            maxlength="60"
            placeholder="如：新增预发回调地址"
          >
        </label>
        <button
          class="btn btn-primary"
          type="submit"
          :disabled="saving"
        >
          {{ saving ? "保存中…" : "保存" }}
        </button>
        <button
          class="btn"
          type="button"
          @click="select(selected)"
        >
          重置
        </button>
      </div>
    </form>
  </section>

  <section class="card">
    <h3 class="card-title">
      <span>事件订阅</span>
      <span class="muted summary">平台固定订阅 · 只读</span>
    </h3>
    <p class="muted hint">
      认证中心按配置向平台 <code class="mono">POST /webhooks</code> 推送，签名与重试由服务端负责；
      应用侧不需要、也不允许在这里改订阅关系，避免出现第二套事件配置。
    </p>
    <table>
      <thead>
        <tr>
          <th>事件</th>
          <th>含义</th>
          <th>状态</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="event in EVENTS"
          :key="event.code"
        >
          <td class="mono">
            {{ event.code }}
          </td>
          <td>{{ event.label }}</td>
          <td><span class="tag tag-ok">已订阅</span></td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<style scoped>
.hint {
  margin: 0 0 10px;
  color: var(--iq-color-text-muted);
  font-size: 11px;
  line-height: 1.7;
}

.summary {
  font-size: 11px;
  font-weight: 400;
}

.row-active {
  background: var(--iq-color-primary-soft);
}

.block {
  margin-bottom: 12px;
}

.field textarea {
  padding: 8px 9px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: 7px;
  background: #fff;
  color: var(--iq-color-text);
  font: inherit;
  font-size: 12px;
  line-height: 1.6;
  outline: none;
  resize: vertical;
}

.field textarea:focus {
  border-color: #a5b4fc;
  box-shadow: var(--iq-focus-ring);
}

.scope-row {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin-bottom: 12px;
}

.check {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
}

.check input {
  accent-color: var(--iq-color-primary);
}

.grow {
  flex: 1;
  min-width: 220px;
}
</style>