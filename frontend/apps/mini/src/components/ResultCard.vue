<script setup lang="ts">
import { computed, ref } from "vue";

import type { MpCardOut } from "../api/types";
import { toChartSpec } from "../api/types";
import MiniChart from "./MiniChart.vue";

/** 结果卡：结论优先，其次一张图，表格默认折叠（frontend/AGENTS.md §9）。 */
const props = defineProps<{ card: MpCardOut }>();

const tableOpen = ref(false);

const chart = computed(() => toChartSpec(props.card.chart));
const previewRows = computed(() => props.card.rows.slice(0, 3));
const restCount = computed(() => Math.max(props.card.total_rows - 3, 0));
</script>

<template>
  <view class="mcard result">
    <view class="result__head">
      <text
        class="tag"
        :class="card.truncated ? 'y' : 'g'"
      >
        {{ card.truncated ? "已截断" : "完整结果" }}
      </text>
      <view class="spacer" />
      <text class="xs muted">
        {{ card.columns.length }} 列 · {{ card.total_rows }} 行
      </text>
    </view>

    <text class="result__q">
      {{ card.question }}
    </text>

    <view
      v-if="card.headline.length"
      class="headline"
    >
      <view
        v-for="(line, index) in card.headline"
        :key="index"
        class="headline__row"
      >
        <text class="headline__dot">
          ·
        </text>
        <text class="headline__text">
          {{ line }}
        </text>
      </view>
    </view>

    <MiniChart
      :chart="chart"
      :columns="card.columns"
      :rows="card.rows"
      :total-rows="card.total_rows"
    />

    <view
      v-if="!tableOpen && previewRows.length"
      class="preview"
    >
      <view class="preview__row preview__row--head">
        <text
          v-for="column in card.columns"
          :key="column"
          class="preview__cell"
        >
          {{ column }}
        </text>
      </view>
      <view
        v-for="(row, rowIndex) in previewRows"
        :key="rowIndex"
        class="preview__row"
      >
        <text
          v-for="(cell, cellIndex) in row"
          :key="cellIndex"
          class="preview__cell"
        >
          {{ cell }}
        </text>
      </view>
      <text
        v-if="restCount > 0"
        class="xs muted preview__note"
      >
        还有 {{ restCount }} 行未展示
      </text>
    </view>

    <view
      class="toggle"
      @tap="tableOpen = !tableOpen"
    >
      <text class="toggle__label">
        {{ tableOpen ? "收起明细" : "查看明细" }}
      </text>
      <text class="chev">
        {{ tableOpen ? "⌃" : "⌄" }}
      </text>
    </view>

    <view
      v-if="tableOpen"
      class="table"
    >
      <view class="table__head">
        <text
          v-for="column in card.columns"
          :key="column"
          class="table__th"
        >
          {{ column }}
        </text>
      </view>
      <view
        v-for="(row, rowIndex) in card.rows"
        :key="rowIndex"
        class="table__row"
      >
        <text
          v-for="(cell, cellIndex) in row"
          :key="cellIndex"
          class="table__td"
        >
          {{ cell }}
        </text>
      </view>
      <text
        v-if="card.truncated"
        class="xs muted table__note"
      >
        小程序只带前 20 行，完整明细请在电脑端查看
      </text>
    </view>
  </view>
</template>

<style scoped>
.result {
  padding: 12px;
}

.result__head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.spacer {
  flex: 1;
}

.result__q {
  display: block;
  padding-bottom: 8px;
  border-bottom: 1px solid #f4f6f9;
  color: #0f172a;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.55;
}

.headline {
  margin: 10px 0 2px;
}

.headline__row {
  display: flex;
  align-items: flex-start;
  margin-bottom: 4px;
}

.headline__dot {
  margin-right: 6px;
  color: #4f46e5;
  font-size: 12px;
  line-height: 1.6;
}

.headline__text {
  flex: 1;
  color: #1e293b;
  font-size: 12px;
  line-height: 1.7;
}

.preview {
  margin-top: 10px;
  padding: 8px 10px;
  border-radius: 8px;
  background: #fafbfd;
}

.preview__row {
  display: flex;
  gap: 8px;
  margin-bottom: 4px;
  font-size: 11px;
  color: #64748b;
}

.preview__row--head {
  margin-bottom: 5px;
  padding-bottom: 5px;
  border-bottom: 1px solid #eef1f6;
  color: #94a3b8;
  font-size: 9.5px;
}

.preview__cell {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.preview__note {
  display: block;
  margin-top: 2px;
}

.toggle {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 10px;
  padding-top: 9px;
  border-top: 1px solid #f4f6f9;
}

.toggle__label {
  color: #4f46e5;
  font-size: 11.5px;
  font-weight: 500;
}

.chev {
  color: #94a3b8;
  font-size: 12px;
}

.table {
  margin-top: 8px;
  overflow-x: auto;
}

.table__head,
.table__row {
  display: flex;
  gap: 8px;
  padding: 7px 0;
  border-bottom: 1px solid #f4f6f9;
}

.table__head {
  border-bottom-color: #eef1f6;
}

.table__th {
  min-width: 68px;
  color: #64748b;
  font-size: 10px;
  font-weight: 500;
}

.table__td {
  min-width: 68px;
  color: #1e293b;
  font-size: 11px;
}

.table__note {
  display: block;
  margin-top: 8px;
}
</style>
