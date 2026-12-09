<script setup lang="ts">
import { computed, onMounted } from "vue";
import { useRoute } from "vue-router";

import { listDatasources, listTables } from "@insightql/api";
import { QErrorState, QStatusTag } from "@insightql/ui";

import SchemaBrowser from "../components/SchemaBrowser.vue";
import { useQuery } from "../composables/useQuery";
import { formatDateTime, formatRelative } from "../utils/format";

const route = useRoute();
const datasourceId = Number(route.params["id"]);

const datasources = useQuery(listDatasources);
const tables = useQuery(() => listTables(datasourceId));

const current = computed(() =>
  (datasources.data.value ?? []).find((item) => item.id === datasourceId),
);

const columnTotal = computed(() =>
  (tables.data.value ?? []).reduce((sum, table) => sum + (table.columns ?? []).length, 0),
);

onMounted(async () => {
  if (!Number.isInteger(datasourceId) || datasourceId <= 0) {
    return;
  }
  await Promise.all([datasources.refresh(), tables.refresh()]);
});
</script>

<template>
  <section class="stack">
    <header class="page-head">
      <div>
        <p class="crumb">
          <RouterLink to="/datasources">
            数据源
          </RouterLink>
          <span aria-hidden="true">/</span>
          <span>{{ current?.code ?? `#${route.params["id"]}` }}</span>
        </p>
        <h1>表与字段</h1>
        <p class="page-head__hint">
          元数据只读：类型、注释、分区与敏感性来自最近一次 Schema 同步；要改结构请回源库改 DDL 再同步，平台不提供在线改表。
        </p>
      </div>
      <div class="page-head__actions">
        <button
          type="button"
          class="btn btn--ghost"
          :disabled="tables.loading.value"
          @click="tables.refresh"
        >
          {{ tables.loading.value ? "读取中…" : "刷新" }}
        </button>
        <RouterLink
          class="btn"
          to="/datasources"
        >
          返回列表
        </RouterLink>
      </div>
    </header>

    <QErrorState
      v-if="!Number.isInteger(datasourceId) || datasourceId <= 0"
      title="数据源编号不正确"
      message="地址里的 id 必须是正整数。"
      :retryable="false"
    />

    <QErrorState
      v-else-if="tables.error.value"
      title="元数据读取失败"
      :message="tables.error.value"
      @retry="tables.refresh"
    />

    <template v-else>
      <section
        v-if="current"
        class="card facts"
      >
        <div class="facts__item">
          <span class="facts__label">数据源</span>
          <span>
            {{ current.name }}
            <code class="code">{{ current.code }}</code>
          </span>
        </div>
        <div class="facts__item">
          <span class="facts__label">连接</span>
          <span class="mono">{{ current.host }}:{{ current.port }} / {{ current.db_name }}</span>
        </div>
        <div class="facts__item">
          <span class="facts__label">账号</span>
          <QStatusTag
            :tone="current.account_mode === 'readonly' ? 'success' : 'info'"
            :label="current.account_mode === 'readonly' ? '只读账号' : 'SSO 代填'"
          />
        </div>
        <div class="facts__item">
          <span class="facts__label">最近同步</span>
          <span>{{ formatDateTime(current.last_sync_at) }}（{{ formatRelative(current.last_sync_at) }}）</span>
        </div>
        <div class="facts__item">
          <span class="facts__label">规模</span>
          <span>{{ tables.data.value?.length ?? 0 }} 张表 · {{ columnTotal }} 个字段</span>
        </div>
      </section>

      <section class="card">
        <header class="card__head">
          <h2>表清单</h2>
          <span class="card__meta">点击表名展开字段</span>
        </header>
        <p
          v-if="tables.loading.value && !tables.data.value"
          class="hint"
        >
          正在读取元数据…
        </p>
        <SchemaBrowser
          v-else
          :tables="tables.data.value ?? []"
        />
      </section>
    </template>
  </section>
</template>

<style scoped>
.stack {
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-4);
}

.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--iq-space-4);
}

.page-head h1 {
  margin: 0;
  font-size: var(--iq-font-size-xl);
}

.page-head__hint {
  margin: var(--iq-space-1) 0 0;
  max-width: 72ch;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
  line-height: 1.6;
}

.page-head__actions {
  display: flex;
  gap: var(--iq-space-2);
}

.crumb {
  display: flex;
  align-items: center;
  gap: var(--iq-space-2);
  margin: 0 0 4px;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.crumb a {
  color: var(--iq-color-primary);
  text-decoration: none;
}

.btn {
  border: 1px solid transparent;
  border-radius: var(--iq-radius-sm);
  padding: 8px 16px;
  background: var(--iq-color-primary);
  color: #fff;
  font-size: var(--iq-font-size-sm);
  text-decoration: none;
  cursor: pointer;
}

.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.btn--ghost {
  background: var(--iq-color-surface);
  border-color: var(--iq-color-border-strong);
  color: var(--iq-color-text);
}

.card {
  padding: var(--iq-space-4) var(--iq-space-5) var(--iq-space-5);
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
  box-shadow: var(--iq-shadow-sm);
}

.card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--iq-space-3);
  margin-bottom: var(--iq-space-3);
}

.card__head h2 {
  margin: 0;
  font-size: var(--iq-font-size-md);
  font-weight: 600;
}

.card__meta {
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
}

.facts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--iq-space-3) var(--iq-space-5);
}

.facts__item {
  display: flex;
  gap: var(--iq-space-3);
  font-size: var(--iq-font-size-sm);
  align-items: center;
}

.facts__label {
  flex: 0 0 76px;
  color: var(--iq-color-text-muted);
}

.code,
.mono {
  font-family: var(--iq-font-mono);
  font-size: 12px;
}

.code {
  margin-left: 6px;
  padding: 1px 6px;
  border-radius: var(--iq-radius-sm);
  background: var(--iq-color-neutral-soft);
  color: var(--iq-color-neutral);
}

.hint {
  margin: var(--iq-space-2) 0;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
}

@media (max-width: 900px) {
  .page-head {
    flex-direction: column;
  }

  .facts {
    grid-template-columns: 1fr;
  }
}
</style>