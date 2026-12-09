<script setup lang="ts">
import { computed, ref } from "vue";

import type { TableMeta } from "@insightql/api";
import { QEmptyState, QStatusTag } from "@insightql/ui";

const props = defineProps<{
  tables: TableMeta[];
}>();

const keyword = ref("");
const expanded = ref<string[]>([]);

const filtered = computed(() => {
  const needle = keyword.value.trim().toLowerCase();
  if (!needle) {
    return props.tables;
  }
  return props.tables.filter((table) => {
    const haystack = [table.table_name, table.table_comment ?? ""]
      .concat((table.columns ?? []).map((column) => `${column.column_name} ${column.column_comment ?? ""}`))
      .join(" ")
      .toLowerCase();
    return haystack.includes(needle);
  });
});

function toggle(name: string): void {
  expanded.value = expanded.value.includes(name)
    ? expanded.value.filter((item) => item !== name)
    : [...expanded.value, name];
}
</script>

<template>
  <div class="browser">
    <input
      v-model="keyword"
      class="browser__search"
      type="search"
      placeholder="搜索表名、注释或字段"
      aria-label="搜索表与字段"
    >

    <QEmptyState
      v-if="!filtered.length"
      title="没有匹配的表"
      description="换个关键词，或先执行一次 Schema 同步。"
    />

    <ul
      v-else
      class="tables"
    >
      <li
        v-for="table in filtered"
        :key="table.table_name"
        class="tables__item"
      >
        <button
          type="button"
          class="tables__head"
          :aria-expanded="expanded.includes(table.table_name)"
          @click="toggle(table.table_name)"
        >
          <span class="tables__caret">
            {{ expanded.includes(table.table_name) ? "▾" : "▸" }}
          </span>
          <span class="tables__name">{{ table.table_name }}</span>
          <span class="tables__comment">{{ table.table_comment || "无注释" }}</span>
          <QStatusTag
            tone="neutral"
            :label="`${table.column_count} 列`"
          />
        </button>

        <div
          v-if="expanded.includes(table.table_name)"
          class="columns"
        >
          <table>
            <thead>
              <tr>
                <th>字段</th>
                <th>类型</th>
                <th>注释</th>
                <th>可空</th>
                <th>分区</th>
                <th>敏感性</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="column in table.columns ?? []"
                :key="column.column_name"
              >
                <td>
                  <code>{{ column.column_name }}</code>
                </td>
                <td class="mono">
                  {{ column.data_type }}
                </td>
                <td>{{ column.column_comment || "—" }}</td>
                <td>{{ column.is_nullable ? "是" : "否" }}</td>
                <td>{{ column.is_partition ? "是" : "—" }}</td>
                <td>
                  <QStatusTag
                    v-if="column.is_sensitive"
                    tone="warning"
                    label="敏感"
                  />
                  <span
                    v-else
                    class="muted"
                  >—</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.browser {
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-3);
}

.browser__search {
  border: 1px solid var(--iq-color-border-strong);
  border-radius: var(--iq-radius-sm);
  padding: 8px 10px;
  font-size: var(--iq-font-size-sm);
}

.browser__search:focus {
  outline: none;
  border-color: var(--iq-color-primary);
  box-shadow: var(--iq-focus-ring);
}

.tables {
  margin: 0;
  padding: 0;
  list-style: none;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-sm);
  overflow: hidden;
}

.tables__item + .tables__item {
  border-top: 1px solid var(--iq-color-border);
}

.tables__head {
  display: flex;
  align-items: center;
  gap: var(--iq-space-3);
  width: 100%;
  padding: var(--iq-space-3) var(--iq-space-4);
  border: 0;
  background: var(--iq-color-surface-muted);
  text-align: left;
  cursor: pointer;
  font-size: var(--iq-font-size-sm);
}

.tables__head:hover {
  background: var(--iq-color-primary-soft);
}

.tables__caret {
  color: var(--iq-color-text-muted);
  width: 12px;
}

.tables__name {
  font-family: var(--iq-font-mono);
  font-weight: 600;
}

.tables__comment {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.columns {
  overflow-x: auto;
  background: var(--iq-color-surface);
}

.columns table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--iq-font-size-sm);
}

.columns th,
.columns td {
  padding: 8px var(--iq-space-4);
  border-bottom: 1px solid var(--iq-color-border);
  text-align: left;
}

.columns th {
  color: var(--iq-color-text-muted);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.03em;
  text-transform: uppercase;
}

.columns tr:last-child td {
  border-bottom: 0;
}

.mono {
  font-family: var(--iq-font-mono);
  font-size: 12px;
}

.muted {
  color: var(--iq-color-text-muted);
}
</style>