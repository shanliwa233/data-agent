<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";

import {
  createUser,
  listOrgs,
  listRoles,
  listUsers,
  setUserRoles,
  setUserStatus,
  type OrgRow,
  type RoleRow,
  type UserRow,
} from "../api";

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
const message = ref("");

const orgs = ref<OrgRow[]>([]);
const roles = ref<RoleRow[]>([]);
const showCreate = ref(false);
const saving = ref(false);
const createForm = reactive({
  username: "",
  displayName: "",
  email: "",
  password: "",
  orgId: "" as string,
  roleIds: [] as number[],
});

const editingRoles = ref<UserRow | null>(null);
const roleDraft = ref<number[]>([]);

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

async function submitCreate(): Promise<void> {
  if (saving.value) {
    return;
  }
  if (createForm.username.trim().length < 3) {
    error.value = "登录名至少 3 个字符";
    return;
  }
  if (createForm.displayName.trim().length < 2) {
    error.value = "姓名至少 2 个字";
    return;
  }
  if (createForm.password.length < 8) {
    error.value = "初始密码至少 8 位";
    return;
  }
  if (!createForm.orgId) {
    error.value = "请选择主组织";
    return;
  }
  saving.value = true;
  error.value = "";
  message.value = "";
  try {
    const created = await createUser({
      username: createForm.username.trim(),
      display_name: createForm.displayName.trim(),
      email: createForm.email.trim(),
      password: createForm.password,
      org_id: Number(createForm.orgId),
      role_ids: createForm.roleIds,
    });
    message.value = `已创建「${created.display_name}（${created.username}）」，主体 ${created.sub}`;
    createForm.username = "";
    createForm.displayName = "";
    createForm.email = "";
    createForm.password = "";
    createForm.roleIds = [];
    showCreate.value = false;
    query.page = 1;
    await load();
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    saving.value = false;
  }
}

function openRoles(user: UserRow): void {
  editingRoles.value = user;
  roleDraft.value = [...user.role_ids];
  message.value = "";
  error.value = "";
}

function toggleRole(roleId: number): void {
  roleDraft.value = roleDraft.value.includes(roleId)
    ? roleDraft.value.filter((id) => id !== roleId)
    : [...roleDraft.value, roleId];
}

async function saveRoles(): Promise<void> {
  if (!editingRoles.value || saving.value) {
    return;
  }
  saving.value = true;
  error.value = "";
  try {
    const updated = await setUserRoles(editingRoles.value.id, roleDraft.value);
    items.value = items.value.map((item) => (item.id === updated.id ? updated : item));
    message.value = `已更新「${updated.display_name}」的角色：${updated.role_names.join("、") || "无"}`;
    editingRoles.value = null;
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    saving.value = false;
  }
}

onMounted(async () => {
  void load();
  try {
    [orgs.value, roles.value] = await Promise.all([listOrgs(), listRoles()]);
  } catch (exception) {
    error.value = (exception as Error).message;
  }
});
</script>

<template>
  <section class="card">
    <h2 class="card-title">
      用户
      <span
        class="muted"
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
      <button
        class="btn btn-primary"
        @click="showCreate = !showCreate"
      >
        {{ showCreate ? "收起新建" : "新建用户" }}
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

    <div
      v-if="showCreate"
      class="toolbar"
      style="align-items: flex-end; flex-wrap: wrap"
    >
      <label class="field">
        登录名
        <input
          v-model="createForm.username"
          placeholder="如 zhangsan"
        >
      </label>
      <label class="field">
        姓名
        <input
          v-model="createForm.displayName"
          placeholder="如 张三"
        >
      </label>
      <label class="field">
        邮箱
        <input
          v-model="createForm.email"
          placeholder="选填"
        >
      </label>
      <label class="field">
        初始密码
        <input
          v-model="createForm.password"
          type="password"
          placeholder="至少 8 位"
        >
      </label>
      <label class="field">
        主组织
        <select v-model="createForm.orgId">
          <option value="">
            请选择
          </option>
          <option
            v-for="org in orgs"
            :key="org.id"
            :value="String(org.id)"
          >
            {{ org.name }}
          </option>
        </select>
      </label>
      <label class="field">
        初始角色
        <select
          v-model="createForm.roleIds"
          multiple
          style="min-width: 160px; min-height: 64px"
        >
          <option
            v-for="role in roles"
            :key="role.id"
            :value="role.id"
          >
            {{ role.name }}
          </option>
        </select>
      </label>
      <button
        class="btn btn-primary"
        :disabled="saving"
        @click="submitCreate()"
      >
        {{ saving ? "创建中…" : "创建" }}
      </button>
    </div>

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
              style="margin-right: 6px"
              @click="openRoles(user)"
            >
              角色
            </button>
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

  <section
    v-if="editingRoles"
    class="card"
  >
    <h2 class="card-title">
      角色授权：{{ editingRoles.display_name }}
      <span
        class="muted"
        >{{ editingRoles.username }}</span>
    </h2>
    <p
      class="muted"
      style="font-size: 13px"
    >
      授权范围取主组织；保存后立即失效权限缓存，下一次请求按新角色判定。
    </p>
    <div
      class="toolbar"
      style="flex-wrap: wrap"
    >
      <label
        v-for="role in roles"
        :key="role.id"
        class="field"
        style="flex-direction: row; align-items: center; gap: 6px"
      >
        <input
          type="checkbox"
          :checked="roleDraft.includes(role.id)"
          @change="toggleRole(role.id)"
        >
        {{ role.name }}
      </label>
    </div>
    <div class="toolbar">
      <button
        class="btn btn-primary"
        :disabled="saving"
        @click="saveRoles()"
      >
        {{ saving ? "保存中…" : "保存角色" }}
      </button>
      <button
        class="btn"
        :disabled="saving"
        @click="editingRoles = null"
      >
        取消
      </button>
    </div>
  </section>
</template>

<style scoped>
.card-title .muted {
  font-size: 11px;
  font-weight: 400;
}

.sub-title {
  margin: 18px 0 8px;
  font-size: 12.5px;
  font-weight: 600;
  letter-spacing: 0.01em;
}

td .btn-link + .btn-link {
  margin-left: 8px;
}
</style>