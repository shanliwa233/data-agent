<script setup lang="ts">
import type { TableColumn } from "../types";
import QEmptyState from "./QEmptyState.vue";

withDefaults(
  defineProps<{
    columns: TableColumn[];
    rows: Array<Record<string, unknown>>;
    caption?: string;
    emptyText?: string;
    dense?: boolean;
  }>(),
  {
    caption: "",
    emptyText: "暂无数据",
    dense: false,
  },
);
</script>

<template>
  <div class="iq-table-shell">
    <div
      v-if="$slots.toolbar"
      class="iq-table-shell__toolbar"
    >
      <slot name="toolbar" />
    </div>

    <div class="iq-table-shell__scroll">
      <table
        class="iq-table"
        :class="{ 'iq-table--dense': dense }"
      >
        <caption v-if="caption">
          {{ caption }}
        </caption>
        <thead>
          <tr>
            <th
              v-for="column in columns"
              :key="column.key"
              scope="col"
              :style="{ textAlign: column.align ?? 'left', width: column.width }"
            >
              {{ column.label }}
            </th>
          </tr>
        </thead>
        <tbody v-if="rows.length">
          <tr
            v-for="(row, rowIndex) in rows"
            :key="rowIndex"
          >
            <td
              v-for="column in columns"
              :key="column.key"
              :style="{ textAlign: column.align ?? 'left' }"
            >
              <slot
                :name="`cell-${column.key}`"
                :row="row"
                :value="row[column.key]"
              >
                {{ row[column.key] }}
              </slot>
            </td>
          </tr>
        </tbody>
      </table>

      <QEmptyState
        v-if="!rows.length"
        :title="emptyText || '暂无数据'"
      >
        <template
          v-if="$slots.empty"
          #action
        >
          <slot name="empty" />
        </template>
      </QEmptyState>
    </div>

    <footer
      v-if="$slots.footer"
      class="iq-table-shell__footer"
    >
      <slot name="footer" />
    </footer>
  </div>
</template>

<style scoped>
/* 与原型 table.t / .card 一致：平铺、无阴影、表头小字号、行悬停浅底 */
.iq-table-shell {
  overflow: hidden;
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-surface);
}

.iq-table-shell__toolbar,
.iq-table-shell__footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--iq-space-3);
  padding: 9px 12px;
  background: var(--iq-color-surface-muted);
  font-size: var(--iq-font-size-sm);
}

.iq-table-shell__toolbar {
  border-bottom: 1px solid var(--iq-color-border-soft);
}

.iq-table-shell__footer {
  border-top: 1px solid var(--iq-color-border-soft);
  color: var(--iq-color-text-muted);
}

.iq-table-shell__scroll {
  overflow-x: auto;
}

.iq-table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 12.5px;
}

.iq-table caption {
  padding: 9px 12px;
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
  text-align: left;
}

.iq-table th,
.iq-table td {
  border-bottom: 1px solid #f2f4f8;
  padding: 10px 12px;
}

.iq-table th {
  border-bottom-color: #e9edf3;
  background: var(--iq-color-surface-muted);
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-xs);
  font-weight: 500;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  white-space: nowrap;
}

.iq-table td {
  color: #1e293b;
  vertical-align: middle;
}

.iq-table tbody tr:last-child td {
  border-bottom: 0;
}

.iq-table tbody tr:hover td {
  background: #fbfcfe;
}

.iq-table--dense th,
.iq-table--dense td {
  padding: 7px 10px;
}
</style>
