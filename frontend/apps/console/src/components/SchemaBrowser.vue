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
  gap: 10px;
}

.browser__search {
  height: 30px;
  padding: 0 9px;
  border: 1px solid var(--iq-color-border-strong);
  border-radius: 7px;
  background: #fff;
  color: var(--iq-color-text);
  font-size: 12px;
  outline: none;
}

.browser__search:focus {
  border-color: #a5b4fc;
  box-shadow: var(--iq-focus-ring);
}

.tables {
  margin: 0;
  padding: 0;
  overflow: hidden;
  border: 1px solid var(--iq-color-border);
  border-radius: 8px;
  list-style: none;
}

.tables__item + .tables__item {
  border-top: 1px solid var(--iq-color-border-soft);
}

.tables__head {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  padding: 8px 12px;
  border: 0;
  background: #fbfcfd;
  color: var(--iq-color-text);
  font-size: 11.5px;
  text-align: left;
  cursor: pointer;
}

.tables__head:hover {
  background: var(--iq-color-primary-soft);
}

.tables__caret {
  width: 10px;
  color: var(--iq-color-text-faint);
  font-size: 9px;
}

.tables__name {
  font-family: var(--iq-font-mono);
  font-size: 11px;
  font-weight: 600;
}

.tables__comment {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: var(--iq-color-text-muted);
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.columns {
  overflow-x: auto;
  background: #fff;
}

.columns table {
  width: 100%;
  border-collapse: collapse;
  font-size: 11.5px;
}

.columns th,
.columns td {
  padding: 7px 12px;
  border-bottom: 1px solid #f2f4f8;
  text-align: left;
}

.columns th {
  background: #fafbfd;
  border-bottom: 1px solid #e9edf3;
  color: var(--iq-color-text-muted);
  font-size: 10px;
  font-weight: 500;
  letter-spacing: 0.02em;
  white-space: nowrap;
}

.columns tr:last-child td {
  border-bottom: 0;
}

.mono {
  font-family: var(--iq-font-mono);
  font-size: 10.5px;
}

.muted {
  color: var(--iq-color-text-muted);
}
</style>