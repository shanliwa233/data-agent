<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";

import { createOrg, listOrgs, updateOrg, type OrgRow } from "../api";

const orgs = ref<OrgRow[]>([]);
const loading = ref(false);
const error = ref("");
const message = ref("");
const busy = ref(false);

const form = reactive({
  parentId: "" as string,
  code: "",
  name: "",
  sort: 0,
});

/** 每行的「移动到」下拉当前值，0 表示根组织。 */
const moveTarget = reactive<Record<number, string>>({});

async function load(): Promise<void> {
  loading.value = true;
  error.value = "";
  try {
    orgs.value = await listOrgs();
    for (const org of orgs.value) {
      moveTarget[org.id] = String(org.parent_id ?? 0);
    }
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    loading.value = false;
  }
}

async function submitCreate(): Promise<void> {
  error.value = "";
  message.value = "";
  if (!form.code.trim() || !form.name.trim()) {
    error.value = "组织编码与名称都要填";
    return;
  }
  busy.value = true;
  try {
    const created = await createOrg({
      code: form.code.trim(),
      name: form.name.trim(),
      parent_id: form.parentId === "" ? null : Number(form.parentId),
      sort: Number(form.sort) || 0,
    });
    message.value = `已新建「${created.name}」，path=${created.path}`;
    form.code = "";
    form.name = "";
    await load();
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    busy.value = false;
  }
}

async function rename(org: OrgRow): Promise<void> {
  const name = window.prompt("新的组织名称", org.name);
  if (name === null || name.trim() === "" || name.trim() === org.name) {
    return;
  }
  await patch(org, { name: name.trim() });
}

async function toggle(org: OrgRow): Promise<void> {
  const next = org.status === 1 ? 0 : 1;
  const action = next === 0 ? "撤销" : "恢复";
  if (!window.confirm(`确认${action}组织「${org.name}」？`)) {
    return;
  }
  await patch(org, { status: next });
}

/**
 * 移动子树：服务端会重写整棵子树的 path，并拒绝把节点挂到自己的后代下。
 * 这里只负责把目标 parent_id 发过去（0 表示提到根）。
 */
async function move(org: OrgRow): Promise<void> {
  const target = Number(moveTarget[org.id] ?? 0);
  if (target === (org.parent_id ?? 0)) {
    message.value = "目标与当前父组织相同，无需移动";
    return;
  }
  const targetName = target === 0 ? "根组织" : orgs.value.find((item) => item.id === target)?.name;
  if (!window.confirm(`把「${org.name}」移动到「${targetName ?? target}」下？子树 path 会整体重写。`)) {
    return;
  }
  await patch(org, { parent_id: target });
}

async function patch(
  org: OrgRow,
  payload: { name?: string; sort?: number; status?: number; parent_id?: number },
): Promise<void> {
  error.value = "";
  message.value = "";
  busy.value = true;
  try {
    const updated = await updateOrg(org.id, payload);
    message.value = `已更新「${updated.name}」：path=${updated.path}，层级=${updated.level}`;
    await load();
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    busy.value = false;
  }
}

function indent(level: number): string {
  return level <= 1 ? "" : `${"│ ".repeat(level - 1)}└ `;
}

/** 可作为上级的组织：排除自己与自己的子树（后缀匹配 path 前缀）。 */
function candidates(org: OrgRow): OrgRow[] {
  return orgs.value.filter((item) => !item.path.startsWith(org.path));
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="card">
    <h2 class="card-title">
      组织架构
      <span
        class="muted"
        >
        共 {{ orgs.length }} 个节点，path 决定「含下级」的数据范围
      </span>
    </h2>

    <div class="toolbar">
      <label class="field">
        上级组织
        <select v-model="form.parentId">
          <option value="">（根组织）</option>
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
        组织编码
        <input
          v-model="form.code"
          placeholder="如 DATA-01"
        >
      </label>
      <label class="field">
        组织名称
        <input
          v-model="form.name"
          placeholder="如 数据平台组"
        >
      </label>
      <label class="field">
        排序
        <input
          v-model.number="form.sort"
          type="number"
          min="0"
          style="min-width: 90px"
        >
      </label>
      <button
        class="btn btn-primary"
        :disabled="busy"
        @click="submitCreate()"
      >
        新建组织
      </button>
    </div>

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

    <table>
      <thead>
        <tr>
          <th>组织</th>
          <th>编码</th>
          <th>path</th>
          <th>人数</th>
          <th>状态</th>
          <th>移动到</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="org in orgs"
          :key="org.id"
        >
          <td>
            <span class="tree-name">
              <span class="tree-guide">{{ indent(org.level) }}</span>
              <strong>{{ org.name }}</strong>
            </span>
          </td>
          <td class="mono">
            {{ org.code }}
          </td>
          <td class="mono">
            {{ org.path }}
          </td>
          <td>{{ org.user_count }}</td>
          <td>
            <span
              class="tag"
              :class="org.status === 1 ? 'tag-ok' : 'tag-danger'"
            >
              {{ org.status === 1 ? "正常" : "撤销" }}
            </span>
          </td>
          <td>
            <select
              v-model="moveTarget[org.id]"
              style="padding: 4px 6px"
            >
              <option value="0">
                （根组织）
              </option>
              <option
                v-for="candidate in candidates(org)"
                :key="candidate.id"
                :value="String(candidate.id)"
              >
                {{ candidate.name }}
              </option>
            </select>
          </td>
          <td>
            <div class="row-actions">
              <button
                class="btn-link"
                :disabled="busy"
                @click="move(org)"
              >
                移动
              </button>
              <button
                class="btn-link"
                :disabled="busy"
                @click="rename(org)"
              >
                改名
              </button>
              <button
                class="btn-link"
                :disabled="busy"
                @click="toggle(org)"
              >
                {{ org.status === 1 ? "撤销" : "恢复" }}
              </button>
              <button
                class="btn-link"
                :disabled="busy"
                @click="
                  form.parentId = String(org.id);
                  form.code = '';
                  form.name = '';
                "
              >
                加下级
              </button>
            </div>
          </td>
        </tr>
      </tbody>
    </table>

    <div
      v-if="!loading && orgs.length === 0"
      class="empty"
    >
      还没有组织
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