<script setup lang="ts">
import { computed } from "vue";

import type { ChartSpec } from "../api/types";

/** 只画「一张图」：kpi / bar / line 用原生 view 拼，pie 用占比条表达，不引第二套图表库。 */
const props = defineProps<{
  chart: ChartSpec | null;
  columns: string[];
  rows: string[][];
  totalRows: number;
}>();

interface Point {
  label: string;
  value: number;
}

const MAX_POINTS = 12;

const measureIndex = computed(() => {
  const y = props.chart?.y;
  if (y) {
    const index = props.columns.indexOf(y);
    if (index >= 0) {
      return index;
    }
  }
  return props.columns.length > 1 ? props.columns.length - 1 : 0;
});

const labelIndex = computed(() => {
  const x = props.chart?.x;
  if (x) {
    const index = props.columns.indexOf(x);
    if (index >= 0) {
      return index;
    }
  }
  return props.columns.length > 1 ? 0 : -1;
});

const points = computed<Point[]>(() =>
  props.rows.slice(0, MAX_POINTS).map((row, rowIndex) => {
    const raw = Number(row[measureIndex.value]);
    const label = labelIndex.value >= 0 ? (row[labelIndex.value] ?? "") : `第 ${rowIndex + 1} 行`;
    return { label: String(label), value: Number.isFinite(raw) ? raw : 0 };
  }),
);

const maxValue = computed(() => Math.max(...points.value.map((point) => Math.abs(point.value)), 1));

const total = computed(() => points.value.reduce((sum, point) => sum + Math.abs(point.value), 0));

function widthRatio(value: number): string {
  return `${Math.max((Math.abs(value) / maxValue.value) * 100, 2)}%`;
}

function shareRatio(value: number): string {
  if (total.value === 0) {
    return "0%";
  }
  return `${((Math.abs(value) / total.value) * 100).toFixed(0)}%`;
}

function formatValue(value: number): string {
  return value.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
}
</script>

<template>
  <view v-if="chart && points.length" class="chart">
    <view v-if="chart.type === 'kpi'" class="kpi">
      <text class="kpi-value">{{ formatValue(points[0]?.value ?? 0) }}</text>
      <text class="kpi-label">{{ points[0]?.label }}</text>
    </view>

    <view v-else-if="chart.type === 'pie'" class="pie">
      <view v-for="point in points" :key="point.label" class="pie-row">
        <text class="pie-label">{{ point.label }}</text>
        <view class="pie-bar">
          <view class="pie-fill" :style="{ width: shareRatio(point.value) }" />
        </view>
        <text class="pie-value">{{ shareRatio(point.value) }}</text>
      </view>
    </view>

    <view v-else class="bars">
      <view v-for="point in points" :key="point.label" class="bar-row">
        <text class="bar-label">{{ point.label }}</text>
        <view class="bar-track">
          <view class="bar-fill" :style="{ width: widthRatio(point.value) }" />
        </view>
        <text class="bar-value">{{ formatValue(point.value) }}</text>
      </view>
    </view>

    <text v-if="totalRows > points.length" class="chart-note">
      仅展示前 {{ points.length }} 项，共 {{ totalRows }} 行
    </text>
  </view>
</template>

<style scoped>
.chart {
  margin-top: 10px;
}

.kpi {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
}

.kpi-value {
  font-size: 26px;
  font-weight: 600;
  color: #4f46e5;
}

.kpi-label {
  color: #64748b;
  font-size: 12px;
}

.bar-row,
.pie-row {
  display: flex;
  align-items: center;
  margin-bottom: 6px;
}

.bar-label,
.pie-label {
  width: 84px;
  font-size: 12px;
  color: #0f172a;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.bar-track,
.pie-bar {
  flex: 1;
  height: 10px;
  background: #f1f5f9;
  border-radius: 5px;
  margin: 0 8px;
  overflow: hidden;
}

.bar-fill {
  height: 10px;
  border-radius: 5px;
  background: linear-gradient(90deg, #6366f1, #22d3ee);
}

.pie-fill {
  height: 10px;
  border-radius: 5px;
  background: #4f46e5;
}

.bar-value,
.pie-value {
  width: 56px;
  text-align: right;
  font-size: 11px;
  color: #64748b;
}

.chart-note {
  font-size: 11px;
  color: #64748b;
}
</style>