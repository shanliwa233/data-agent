<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";

import {
  formatPolicy,
  listPolicies,
  listPolicyConflicts,
  simulatePolicy,
  type PolicyConflict,
  type PolicyItem,
  type PolicySimulation,
} from "../api";

const policies = ref<PolicyItem[]>([]);
const conflicts = ref<PolicyConflict[]>([]);
const loading = ref(false);
const error = ref("");
const message = ref("");

const formatter = reactive({ input: "", output: "" });
const formatting = ref(false);

const simulator = reactive({ sub: "sub_10231", datasource: "live_dw" });
const simulation = ref<PolicySimulation | null>(null);
const simulating = ref(false);

const activeDeny = computed(() => policies.value.filter((item) => item.effect === "deny").length);

function maskCount(raw: string | null): number {
  if (!raw) {
    return 0;
  }
  try {
    const parsed = JSON.parse(raw) as Record<string, unknown> | string[];
    return Array.isArray(parsed) ? parsed.length : Object.keys(parsed).length;
  } catch {
    return 1;
  }
}

async function load(): Promise<void> {
  loading.value = true;
  error.value = "";
  try {
    policies.value = await listPolicies();
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    loading.value = false;
  }
}

async function runFormat(): Promise<void> {
  formatting.value = true;
  error.value = "";
  try {
    const result = await formatPolicy(formatter.input);
    formatter.output = result.formatted;
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    formatting.value = false;
  }
}

async function runSimulate(): Promise<void> {
  simulating.value = true;
  error.value = "";
  simulation.value = null;
  try {
    simulation.value = await simulatePolicy(simulator.sub.trim(), simulator.datasource.trim());
  } catch (exception) {
    error.value = (exception as Error).message;
  } finally {
    simulating.value = false;
  }
}

/** 冲突检测每次现算：策略变更后结果立即刷新，不依赖页面加载时的快照。 */
async function detect(): Promise<void> {
  error.value = "";
  message.value = "";
  try {
    conflicts.value = await listPolicyConflicts();
    message.value = conflicts.value.length === 0
      ? "未发现同主体同资源上的 allow / deny 冲突"
      : `发现 ${conflicts.value.length} 处潜在冲突`;
  } catch (exception) {
    error.value = (exception as Error).message;
  }
}

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="card">
    <h2 class="card-title">
      <span>数据策略</span>
      <span class="muted summary">
        生效 {{ policies.length }} 条 · DENY {{ activeDeny }} 条
      </span>
    </h2>
    <p class="muted hint">
      策略按主体（用户 / 角色）与资源匹配，DENY 优先于 ALLOW。页面只读，变更走策略发布流程；这里提供格式化、模拟与冲突检测。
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

    <table v-if="policies.length > 0">
      <thead>
        <tr>
          <th>策略</th>
          <th>主体</th>
          <th>资源</th>
          <th>效果</th>
          <th>优先级</th>
          <th>条件</th>
          <th>脱敏列</th>
          <th>更新时间</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="policy in policies"
          :key="policy.id"
        >
          <td>{{ policy.name }}</td>
          <td class="mono">
            {{ policy.subjectType }}:{{ policy.subjectId }}
          </td>
          <td class="mono">
            {{ policy.resource }}
          </td>
          <td>
            <span
              class="tag"
              :class="policy.effect === 'deny' ? 'tag-danger' : 'tag-ok'"
            >{{ policy.effect.toUpperCase() }}</span>
          </td>
          <td>{{ policy.priority }}</td>
          <td>
            <code class="mono condition">{{ policy.condition || "—" }}</code>
          </td>
          <td>{{ maskCount(policy.maskColumns) || "—" }}</td>
          <td class="mono muted">
            {{ policy.updatedAt }}
          </td>
        </tr>
      </tbody>
    </table>
    <p
      v-else-if="!loading"
      class="empty"
    >
      当前没有生效策略
    </p>
  </section>

  <div class="grid">
    <section class="card">
      <h3 class="card-title">
        <span>条件格式化</span>
        <button
          class="btn"
          :disabled="formatting || !formatter.input.trim()"
          @click="runFormat()"
        >
          {{ formatting ? "格式化中…" : "格式化" }}
        </button>
      </h3>
      <label class="field block">
        <span>原始条件</span>
        <textarea
          v-model="formatter.input"
          rows="4"
          class="mono"
          placeholder="region = '华东' and (level in ('A','B') or amount > 100)"
        />
      </label>
      <pre
        v-if="formatter.output"
        class="output"
      >{{ formatter.output }}</pre>
      <p
        v-else
        class="muted small"
      >
        只改排版不改语义：关键字大写、AND / OR 换行缩进，引号内原样保留。
      </p>
    </section>

    <section class="card">
      <h3 class="card-title">
        <span>模拟器</span>
        <button
          class="btn btn-primary"
          :disabled="simulating || !simulator.sub.trim() || !simulator.datasource.trim()"
          @click="runSimulate()"
        >
          {{ simulating ? "计算中…" : "运行" }}
        </button>
      </h3>
      <div class="toolbar">
        <label class="field">
          <span>subject（sub）</span>
          <input
            v-model="simulator.sub"
            class="mono"
          >
        </label>
        <label class="field">
          <span>数据源编码</span>
          <input
            v-model="simulator.datasource"
            class="mono"
          >
        </label>
      </div>

      <template v-if="simulation">
        <dl class="kv">
          <dt>可见表</dt>
          <dd class="mono">
            {{ simulation.tables.join(", ") || "—" }}
          </dd>
          <dt>拒绝表</dt>
          <dd class="mono">
            {{ simulation.denyTables.join(", ") || "—" }}
          </dd>
          <dt>行级条件</dt>
          <dd class="mono">
            {{ simulation.rowFilter || "—" }}
          </dd>
          <dt>拒绝列</dt>
          <dd class="mono">
            {{ simulation.denyColumns.join(", ") || "—" }}
          </dd>
          <dt>脱敏列</dt>
          <dd class="mono">
            {{ Object.keys(simulation.maskColumns).join(", ") || "—" }}
          </dd>
          <dt>policy_hash</dt>
          <dd class="mono">
            {{ simulation.policyHash }}
          </dd>
          <dt>参与策略</dt>
          <dd>{{ simulation.activePolicies }} 条</dd>
        </dl>
        <p class="muted small">
          与 <code class="mono">/api/v1/data-scope</code> 同构；模拟不读 60s 缓存，直接按当前策略重算。
        </p>
      </template>
      <p
        v-else
        class="muted small"
      >
        输入主体与数据源，查看该用户实际拿到的表、行条件与脱敏列。
      </p>
    </section>
  </div>

  <section class="card">
    <h2 class="card-title">
      <span>冲突检测</span>
      <button
        class="btn"
        @click="detect()"
      >
        检测
      </button>
    </h2>
    <ul
      v-if="conflicts.length > 0"
      class="conflict-list"
    >
      <li
        v-for="conflict in conflicts"
        :key="`${conflict.leftId}-${conflict.rightId}`"
      >
        <span
          class="tag"
          :class="conflict.severity === 'high' ? 'tag-danger' : conflict.severity === 'medium' ? 'tag-warn' : 'tag'"
        >{{ conflict.severity }}</span>
        <span class="mono">{{ conflict.rule }}</span>
        <span>#{{ conflict.leftId }} / #{{ conflict.rightId }}</span>
        <p>{{ conflict.message }}</p>
      </li>
    </ul>
    <p
      v-else
      class="muted small"
    >
      点击「检测」扫描同主体、同资源上同时存在 ALLOW 与 DENY 的组合。
    </p>
  </section>
</template>

<style scoped>
.hint,
.small {
  font-size: var(--iq-font-size-sm);
}

.hint {
  margin: 0 0 var(--iq-space-3);
}

.summary {
  font-size: var(--iq-font-size-sm);
  font-weight: 400;
}

.condition {
  display: inline-block;
  max-width: 320px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: middle;
}

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
  gap: var(--iq-space-4);
  margin-top: var(--iq-space-4);
}

.grid .card + .card {
  margin-top: 0;
}

.block {
  margin-bottom: var(--iq-space-2);
}

.field textarea {
  padding: 6px 8px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  font: inherit;
  color: var(--iq-color-text);
  background: var(--iq-color-surface);
  resize: vertical;
}

.output {
  margin: 0;
  padding: var(--iq-space-3);
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-surface-muted);
  border: 1px solid var(--iq-color-border);
  font-family: var(--iq-font-mono);
  font-size: var(--iq-font-size-xs);
  white-space: pre-wrap;
}

.kv {
  display: grid;
  grid-template-columns: 96px minmax(0, 1fr);
  gap: var(--iq-space-2) var(--iq-space-3);
  margin: 0 0 var(--iq-space-2);
  font-size: var(--iq-font-size-sm);
}

.kv dt {
  color: var(--iq-color-text-muted);
}

.kv dd {
  margin: 0;
  word-break: break-all;
}

.conflict-list {
  margin: 0;
  padding: 0;
  list-style: none;
  display: grid;
  gap: var(--iq-space-2);
}

.conflict-list li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--iq-space-2);
  padding: var(--iq-space-2) var(--iq-space-3);
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-sm);
  font-size: var(--iq-font-size-sm);
}

.conflict-list p {
  flex-basis: 100%;
  margin: 0;
  color: var(--iq-color-text-muted);
}
</style>