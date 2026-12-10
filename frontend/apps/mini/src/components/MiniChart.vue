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

const MAX_POINTS = 8;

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
  return `${Math.max((Math.abs(value) / maxValue.value) * 100, 3)}%`;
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
  <view
    v-if="chart && points.length"
    class="chart"
  >
    <view
      v-if="chart.type === 'kpi'"
      class="kpi"
    >
      <text class="kpi__value">
        {{ formatValue(points[0]?.value ?? 0) }}
      </text>
      <text class="xs muted">
        {{ points[0]?.label }}
      </text>
    </view>

    <view
      v-else-if="chart.type === 'pie'"
      class="rows"
    >
      <view
        v-for="point in points"
        :key="point.label"
        class="chart-row"
      >
        <text class="chart-row__label">
          {{ point.label }}
        </text>
        <view class="track">
          <view
            class="fill fill--solid"
            :style="{ width: shareRatio(point.value) }"
          />
        </view>
        <text class="chart-row__value">
          {{ shareRatio(point.value) }}
        </text>
      </view>
    </view>

    <view
      v-else
      class="rows"
    >
      <view
        v-for="point in points"
        :key="point.label"
        class="chart-row"
      >
        <text class="chart-row__label">
          {{ point.label }}
        </text>
        <view class="track">
          <view
            class="fill"
            :style="{ width: widthRatio(point.value) }"
          />
        </view>
        <text class="chart-row__value">
          {{ formatValue(point.value) }}
        </text>
      </view>
    </view>

    <text
      v-if="totalRows > points.length"
      class="xs muted chart__note"
    >
      仅展示前 {{ points.length }} 项，共 {{ totalRows }} 行
    </text>
  </view>
</template>

<style scoped>
.chart {
  margin-top: 10px;
  padding: 10px;
  border: 1px solid #eef1f6;
  border-radius: 10px;
  background: #fafbfd;
}

.kpi {
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.kpi__value {
  color: #4f46e5;
  font-size: 20px;
  font-weight: 650;
  letter-spacing: -0.01em;
}

.chart-row {
  display: flex;
  align-items: center;
  margin-bottom: 6px;
}

.chart-row:last-child {
  margin-bottom: 0;
}

.chart-row__label {
  width: 72px;
  overflow: hidden;
  color: #1e293b;
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.track {
  flex: 1;
  height: 8px;
  margin: 0 8px;
  overflow: hidden;
  border-radius: 4px;
  background: #eef1f6;
}

.fill {
  height: 8px;
  border-radius: 4px;
  background: linear-gradient(90deg, #6366f1, #22d3ee);
}

.fill--solid {
  background: #4f46e5;
}

.chart-row__value {
  width: 54px;
  color: #64748b;
  font-size: 10px;
  text-align: right;
}

.chart__note {
  display: block;
  margin-top: 6px;
}
</style>
