<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";

import {
  createRole,
  listPermissions,
  listRoles,
  updateRole,
  type PermissionRow,
  type RoleRow,
} from "../api";

const roles = ref<RoleRow[]>([]);
const permissions = ref<PermissionRow[]>([]);
const loading = ref(false);
const saving = ref(false);
const error = ref("");
const message = ref("");
const selectedId = ref(0);

const draft = reactive({
  name: "",
  scope: "global",
  parentId: "0",
  status: 1,
  permissions: [] as string[],
});

const newRole = reactive({
  code: "",
  name: "",
  scope: "global",
  parentId: "0",
  permissions: [] as string[],
});

const selected = computed(() => roles.value.find((role) => role.id === selectedId.value) ?? null);

/** 控制台导航与权限点的对应关系：勾选后即时预览「这个人能看到哪些菜单」。 */
const MENU_PREVIEW: ReadonlyArray<{ code: string; label: string }> = [
  { code: "text2sql:chat:ask", label: "问数 / 历史" },
  { code: "text2sql:semantic:edit", label: "语义模型" },
  { code: "text2sql:semantic:publish", label: "语义模型 · 发布" },
  { code: "text2sql:knowledge:manage", label: "知识库" },
  { code: "text2sql:datasource:manage", label: "数据源" },
  { code: "text2sql:eval:run", label: "评测中心" },
  { code: "text2sql:audit:read", label: "审计日志" },
];

const visibleMenus = computed(() =>
  MENU_PREVIEW.filter((item) => draft.permissions.includes(item.code)),
);

async function load(): Promise<void> {
  loading.value = true;
  error.value = "";
  try {
    const [roleList, permissionList] = await Promise.all([listRoles(), listPermissions()]);
    roles.value = roleList;
    permissions.value = permissionList;
    if (selectedId.value === 0 && roleList.length > 0) {
      const first = roleList[0];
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

function select(role: RoleRow): void {
  selectedId.value = role.id;
  draft.name = role.name;
  draft.scope = role.scope;
  draft.parentId = String(role.parent_id ?? 0);
  draft.status = role.status;
  draft.permissions = [...role.permissions];
  message.value = "";
  error.value = "";
}

function togglePermission(code: string, checked: boolean): void {
  if (checked) {
    if (!draft.permissions.includes(code)) {
      draft.permissions = [...draft.permissions, code];
    }
  } else {
    draft.permissions = draft.permissions.filter((item) => item !== code);
  }
}

/**
 * 保存是「全量覆盖」语义：权限点按勾选结果整份提交，
 * 后端先清后插，未知编码会 422 并回滚整笔事务。
 */
async function save(): Promise<void> {
  const role = selected.value;
  if (!role) {
    return;
  }
  error.value = "";
  message.value = "";
  saving.value = true;
  try {
    const payload: {
      name?: string;
      parent_id?: number;
      scope?: string;
      status?: number;
      permissions?: string[];
    } = {
      name: draft.name.trim(),
      parent_id: Number(draft.parentId),
      scope: draft.scope,
      status: draft.status,
      permissions: [...draft.permissions],
    };
    const updated = await updateRole(role.id, payload);
    message.value = `已保存「${updated.name}」，权限点 ${updated.permissions.length} 个；平台会在 60s 内刷新权限缓存`;
    await load();
    selectedId.value = updated.id;
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    saving.value = false;
  }
}

async function submitCreate(): Promise<void> {
  error.value = "";
  message.value = "";
  if (!newRole.code.trim() || !newRole.name.trim()) {
    error.value = "角色编码与名称都要填";
    return;
  }
  saving.value = true;
  try {
    const created = await createRole({
      code: newRole.code.trim(),
      name: newRole.name.trim(),
      parent_id: Number(newRole.parentId) === 0 ? null : Number(newRole.parentId),
      scope: newRole.scope,
      permissions: [...newRole.permissions],
    });
    message.value = `已新建角色「${created.name}」`;
    newRole.code = "";
    newRole.name = "";
    newRole.permissions = [];
    await load();
    const fresh = roles.value.find((role) => role.id === created.id);
    if (fresh) {
      select(fresh);
    }
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    saving.value = false;
  }
}

/** 父角色候选：排除自己（服务端还会拦住整条继承链成环）。 */
function parentCandidates(): RoleRow[] {
  return roles.value.filter((role) => role.id !== selectedId.value);
}

onMounted(() => {
  void load();
});
</script>

<template>
  <div class="split">
    <section class="card">
      <h2 class="card-title">
        角色
        <span
          class="muted"
          >共 {{ roles.length }} 个</span>
      </h2>

      <table>
        <thead>
          <tr>
            <th>角色</th>
            <th>编码</th>
            <th>作用域</th>
            <th>权限点</th>
            <th>人数</th>
            <th>状态</th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="role in roles"
            :key="role.id"
          >
            <td>{{ role.name }}</td>
            <td class="mono">
              {{ role.code }}
            </td>
            <td>{{ role.scope === "global" ? "全公司" : "本组织" }}</td>
            <td>{{ role.permissions.length }}</td>
            <td>{{ role.user_count }}</td>
            <td>
              <span
                class="tag"
                :class="role.status === 1 ? 'tag-ok' : 'tag-danger'"
              >
                {{ role.status === 1 ? "启用" : "停用" }}
              </span>
            </td>
            <td>
              <button
                class="btn-link"
                @click="select(role)"
              >
                编辑
              </button>
            </td>
          </tr>
        </tbody>
      </table>

      <div
        v-if="!loading && roles.length === 0"
        class="empty"
      >
        还没有角色
      </div>

      <h3 class="sub-title">
        新建角色
      </h3>
      <div class="toolbar">
        <label class="field">
          编码
          <input
            v-model="newRole.code"
            placeholder="如 analyst"
            style="min-width: 140px"
          >
        </label>
        <label class="field">
          名称
          <input
            v-model="newRole.name"
            placeholder="如 数据分析师"
            style="min-width: 140px"
          >
        </label>
        <label class="field">
          作用域
          <select v-model="newRole.scope">
            <option value="global">全公司</option>
            <option value="org">本组织</option>
          </select>
        </label>
        <label class="field">
          继承自
          <select v-model="newRole.parentId">
            <option value="0">（不继承）</option>
            <option
              v-for="role in roles"
              :key="role.id"
              :value="String(role.id)"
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
          新建
        </button>
      </div>
    </section>

    <section class="card">
      <h2 class="card-title">
        角色配置
      </h2>

      <p
        v-if="message"
        class="notice"
      >
        {{ message }}
      </p>
      <p
        v-if="error"
        class="notice notice-error"
        style="margin-top: 8px"
      >
        {{ error }}
      </p>

      <template v-if="selected">
        <div class="toolbar">
          <label class="field">
            角色名称
            <input
              v-model="draft.name"
              style="min-width: 180px"
            >
          </label>
          <label class="field">
            作用域
            <select v-model="draft.scope">
              <option value="global">全公司</option>
              <option value="org">本组织</option>
            </select>
          </label>
          <label class="field">
            继承自
            <select v-model="draft.parentId">
              <option value="0">（不继承）</option>
              <option
                v-for="role in parentCandidates()"
                :key="role.id"
                :value="String(role.id)"
              >
                {{ role.name }}
              </option>
            </select>
          </label>
          <label class="field">
            状态
            <select v-model.number="draft.status">
              <option :value="1">启用</option>
              <option :value="0">停用</option>
            </select>
          </label>
        </div>

        <p
          class="muted"
          style="font-size: 11.5px; margin: 8px 0"
        >
          {{ selected.code }} · 已勾选 {{ draft.permissions.length }} / {{ permissions.length }} 个权限点
        </p>

        <div class="perm-grid">
          <label
            v-for="permission in permissions"
            :key="permission.code"
            class="perm-item"
          >
            <input
              type="checkbox"
              :checked="draft.permissions.includes(permission.code)"
              @change="togglePermission(permission.code, ($event.target as HTMLInputElement).checked)"
            >
            <span>
              {{ permission.name }}<br>
              <code>{{ permission.code }}</code>
            </span>
          </label>
        </div>

        <h3 class="sub-title">
          可见菜单预览
        </h3>
        <p
          class="muted"
          style="font-size: 12px; margin: 0 0 6px"
        >
          按当前勾选实时推导；实际裁剪以控制台后端返回的权限点为准。
        </p>
        <div style="display: flex; gap: 6px; flex-wrap: wrap">
          <span
            v-for="menu in visibleMenus"
            :key="menu.code"
            class="tag tag-ok"
          >{{ menu.label }}</span>
          <span
            v-if="visibleMenus.length === 0"
            class="muted"
            style="font-size: 12px"
          >无可见菜单（登录后只能看到空首页）</span>
        </div>

        <div
          class="toolbar"
          style="margin-top: 12px; justify-content: flex-end"
        >
          <button
            class="btn"
            :disabled="saving"
            @click="select(selected)"
          >
            撤销修改
          </button>
          <button
            class="btn btn-primary"
            :disabled="saving"
            @click="save()"
          >
            {{ saving ? "保存中…" : "保存" }}
          </button>
        </div>
      </template>

      <p
        v-else
        class="empty"
      >
        从左侧选择一个角色进行配置
      </p>
    </section>
  </div>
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