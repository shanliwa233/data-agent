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
  <view class="iq-card">
    <text class="question">{{ card.question }}</text>

    <view class="headline">
      <view v-for="(line, index) in card.headline" :key="index" class="headline-row">
        <text class="dot">·</text>
        <text class="headline-text">{{ line }}</text>
      </view>
    </view>

    <MiniChart
      :chart="chart"
      :columns="card.columns"
      :rows="card.rows"
      :total-rows="card.total_rows"
    />

    <view class="table-toggle" @tap="tableOpen = !tableOpen">
      <text>{{ tableOpen ? "收起明细" : "查看明细" }}</text>
      <text class="iq-sub">共 {{ card.total_rows }} 行</text>
    </view>

    <view v-if="!tableOpen && previewRows.length" class="preview">
      <view v-for="(row, rowIndex) in previewRows" :key="rowIndex" class="preview-row">
        <text v-for="(cell, cellIndex) in row" :key="cellIndex" class="preview-cell">
          {{ cell }}
        </text>
      </view>
    </view>

    <view v-if="tableOpen" class="table">
      <view class="table-head">
        <text v-for="column in card.columns" :key="column" class="table-head-cell">{{ column }}</text>
      </view>
      <view v-for="(row, rowIndex) in card.rows" :key="rowIndex" class="table-row">
        <text v-for="(cell, cellIndex) in row" :key="cellIndex" class="table-cell">{{ cell }}</text>
      </view>
      <text v-if="card.truncated" class="iq-sub table-note">
        小程序只带前 20 行，完整明细请在电脑端查看
      </text>
    </view>

    <text v-if="restCount > 0 && !tableOpen" class="iq-sub">还有 {{ restCount }} 行未展示</text>
  </view>
</template>

<style scoped>
.question {
  font-size: 15px;
  font-weight: 600;
  color: #0f172a;
}

.headline {
  margin: 8px 0 4px;
}

.headline-row {
  display: flex;
  align-items: flex-start;
  margin-bottom: 4px;
}

.dot {
  color: #4f46e5;
  margin-right: 6px;
}

.headline-text {
  flex: 1;
  font-size: 13px;
  line-height: 1.5;
  color: #0f172a;
}

.table-toggle {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid #e6e9ef;
  font-size: 13px;
  color: #4f46e5;
}

.preview {
  margin-top: 8px;
}

.preview-row {
  display: flex;
  gap: 8px;
  font-size: 12px;
  color: #64748b;
  margin-bottom: 4px;
}

.preview-cell {
  flex: 1;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.table {
  margin-top: 8px;
  overflow-x: auto;
}

.table-head,
.table-row {
  display: flex;
  gap: 8px;
  border-bottom: 1px solid #f1f5f9;
  padding: 6px 0;
}

.table-head-cell {
  min-width: 72px;
  font-size: 11px;
  color: #64748b;
}

.table-cell {
  min-width: 72px;
  font-size: 12px;
  color: #0f172a;
}

.table-note {
  display: block;
  margin-top: 8px;
}
</style>