<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";

import {
  listSessions,
  revokeAllSessions,
  revokeSession,
  type SessionQuery,
  type SessionRow,
} from "../api";

const rows = ref<SessionRow[]>([]);
const total = ref(0);
const loading = ref(false);
const error = ref("");
const message = ref("");
const revokingId = ref("");
const reason = ref("");

const query = reactive<SessionQuery>({
  keyword: "",
  state: "online",
  page: 1,
  size: 20,
});

const pages = computed(() => Math.max(1, Math.ceil(total.value / query.size)));

async function load(): Promise<void> {
  loading.value = true;
  error.value = "";
  try {
    const page = await listSessions(query);
    rows.value = page.items;
    total.value = page.total;
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    loading.value = false;
  }
}

async function kick(row: SessionRow): Promise<void> {
  revokingId.value = row.id;
  error.value = "";
  message.value = "";
  try {
    await revokeSession(row.id, reason.value.trim());
    message.value = `已下线 ${row.display_name} 的会话 ${row.id}，下游在 60s 缓存 TTL 内拒绝该令牌`;
    await load();
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    revokingId.value = "";
  }
}

async function kickAll(): Promise<void> {
  if (!window.confirm("确认强制下线当前所有在线会话？该操作写入审计且不可撤销。")) {
    return;
  }
  error.value = "";
  message.value = "";
  try {
    const result = await revokeAllSessions(reason.value.trim());
    message.value = `已下线 ${result.changed} 个会话`;
    await load();
  } catch (exception) {
    error.value = (exception as Error).message;
  }
}

function search(): void {
  query.page = 1;
  void load();
}

function turnPage(step: number): void {
  const next = query.page + step;
  if (next < 1 || next > pages.value) {
    return;
  }
  query.page = next;
  void load();
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="card">
    <h2 class="card-title">
      <span>会话与登录态</span>
      <span class="muted summary">共 {{ total }} 条 · {{ query.state === "online" ? "在线" : "全部" }}</span>
    </h2>
    <p class="muted hint">
      吊销只把 <code class="mono">revoked_at</code> 置为当前时间，不删除令牌行，便于事后取证；
      下游系统在权限缓存 TTL（≤ 60s）内拒绝该令牌。
    </p>

    <div class="toolbar">
      <label class="field grow">
        <span>搜索</span>
        <input
          v-model="query.keyword"
          placeholder="姓名 / 登录名 / IP"
          @keyup.enter="search()"
        >
      </label>
      <label class="field">
        <span>状态</span>
        <select
          v-model="query.state"
          @change="search()"
        >
          <option value="online">
            在线
          </option>
          <option value="revoked">
            已下线
          </option>
          <option value="all">
            全部
          </option>
        </select>
      </label>
      <label class="field grow">
        <span>下线原因（写入审计）</span>
        <input
          v-model="reason"
          maxlength="60"
          placeholder="如：设备丢失 / 离职回收"
        >
      </label>
      <button
        class="btn"
        :disabled="loading"
        @click="search()"
      >
        查询
      </button>
      <button
        class="btn btn-danger"
        :disabled="loading"
        @click="kickAll()"
      >
        全部下线
      </button>
    </div>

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

    <table v-if="rows.length > 0">
      <thead>
        <tr>
          <th>用户</th>
          <th>应用</th>
          <th>设备 / UA</th>
          <th>IP</th>
          <th>登录时间</th>
          <th>到期</th>
          <th>状态</th>
          <th />
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="row.id"
        >
          <td>
            <strong>{{ row.display_name }}</strong>
            <div class="mono muted">
              {{ row.sub }}
            </div>
          </td>
          <td>{{ row.app_name }}</td>
          <td class="muted">
            {{ row.device || "—" }}
            <div class="ua">
              {{ row.ua || "" }}
            </div>
          </td>
          <td class="mono">
            {{ row.ip || "—" }}
          </td>
          <td>{{ row.issued_at }}</td>
          <td class="muted">
            {{ row.expires_at }}
          </td>
          <td>
            <span
              class="tag"
              :class="row.online ? 'tag-ok' : 'tag-danger'"
            >{{ row.online ? "在线" : "已下线" }}</span>
          </td>
          <td>
            <button
              class="btn-link"
              :disabled="!row.online || revokingId === row.id"
              @click="kick(row)"
            >
              {{ revokingId === row.id ? "下线中…" : "下线" }}
            </button>
          </td>
        </tr>
      </tbody>
    </table>
    <p
      v-else-if="!loading"
      class="empty"
    >
      没有符合条件的会话
    </p>

    <div
      v-if="total > query.size"
      class="toolbar pager"
    >
      <span class="muted">第 {{ query.page }} / {{ pages }} 页</span>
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

.btn-danger {
  border-color: var(--iq-color-danger-border);
  color: var(--iq-color-danger);
}
</style>