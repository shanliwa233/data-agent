<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";

import { listUsers, setUserStatus, type UserRow } from "../api";

const query = reactive({
  keyword: "",
  status: "" as "" | "0" | "1",
  page: 1,
  size: 20,
});

const items = ref<UserRow[]>([]);
const total = ref(0);
const loading = ref(false);
const error = ref("");
const busyId = ref(0);

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / query.size)));

async function load(): Promise<void> {
  loading.value = true;
  error.value = "";
  try {
    const page = await listUsers({
      keyword: query.keyword,
      status: query.status,
      page: query.page,
      size: query.size,
    });
    items.value = page.items;
    total.value = page.total;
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

function goPage(delta: number): void {
  const next = query.page + delta;
  if (next < 1 || next > totalPages.value) {
    return;
  }
  query.page = next;
  void load();
}

/**
 * 停用会立刻吊销该用户全部会话，属于不可逆的「强制下线」，
 * 所以这里要求填原因并二次确认，原因会进审计。
 */
async function toggleStatus(user: UserRow): Promise<void> {
  const disable = user.status === 1;
  const action = disable ? "停用" : "启用";
  const reason = window.prompt(
    `确认${action}「${user.display_name}（${user.username}）」？${disable ? "\n停用会立即吊销该用户全部会话。" : ""}\n请填写原因（进审计）：`,
    disable ? "离职停用" : "恢复使用",
  );
  if (reason === null) {
    return;
  }
  if (reason.trim().length < 2) {
    window.alert("原因至少 2 个字");
    return;
  }
  busyId.value = user.id;
  error.value = "";
  try {
    const updated = await setUserStatus(user.id, disable ? 0 : 1, reason.trim());
    items.value = items.value.map((item) => (item.id === updated.id ? updated : item));
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    busyId.value = 0;
  }
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="card">
    <h2 class="card-title">
      用户
      <span
        class="muted"
        style="font-size: 13px; font-weight: 400"
      >共 {{ total }} 人</span>
    </h2>

    <div class="toolbar">
      <label class="field">
        关键词
        <input
          v-model="query.keyword"
          placeholder="登录名 / 姓名 / 主体 ID"
          @keyup.enter="search"
        >
      </label>
      <label class="field">
        状态
        <select
          v-model="query.status"
          @change="search()"
        >
          <option value="">全部</option>
          <option value="1">在职</option>
          <option value="0">停用</option>
        </select>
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
        @click="load()"
      >
        刷新
      </button>
    </div>

    <p
      v-if="error"
      class="notice notice-error"
    >
      {{ error }}
    </p>

    <table>
      <thead>
        <tr>
          <th>姓名</th>
          <th>登录名</th>
          <th>主体 ID</th>
          <th>主部门</th>
          <th>角色</th>
          <th>最近登录</th>
          <th>状态</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="user in items"
          :key="user.id"
        >
          <td>{{ user.display_name }}</td>
          <td class="mono">
            {{ user.username }}
          </td>
          <td class="mono">
            {{ user.sub }}
          </td>
          <td>{{ user.org_name ?? "—" }}</td>
          <td>
            <span
              v-for="role in user.role_names"
              :key="role"
              class="tag"
              style="margin-right: 4px"
            >
              {{ role }}
            </span>
            <span
              v-if="user.role_names.length === 0"
              class="muted"
            >—</span>
          </td>
          <td class="mono">
            {{ user.last_login_at ?? "从未登录" }}
          </td>
          <td>
            <span
              class="tag"
              :class="user.status === 1 ? 'tag-ok' : 'tag-danger'"
            >
              {{ user.status === 1 ? "在职" : "停用" }}
            </span>
            <span
              v-if="user.mfa_enabled"
              class="tag tag-warn"
              style="margin-left: 4px"
            >MFA</span>
          </td>
          <td>
            <button
              class="btn"
              :class="user.status === 1 ? 'btn-danger' : ''"
              :disabled="busyId === user.id"
              @click="toggleStatus(user)"
            >
              {{ user.status === 1 ? "停用" : "启用" }}
            </button>
          </td>
        </tr>
      </tbody>
    </table>

    <div
      v-if="!loading && items.length === 0"
      class="empty"
    >
      没有匹配的用户
    </div>

    <div class="pager">
      <span>第 {{ query.page }} / {{ totalPages }} 页</span>
      <button
        class="btn"
        :disabled="query.page <= 1 || loading"
        @click="goPage(-1)"
      >
        上一页
      </button>
      <button
        class="btn"
        :disabled="query.page >= totalPages || loading"
        @click="goPage(1)"
      >
        下一页
      </button>
    </div>
  </section>
</template>