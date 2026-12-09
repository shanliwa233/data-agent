<script setup lang="ts">
/**
 * 轻量 SVG 图表：line / bar / pie / kpi。
 *
 * 不引图表库的理由：四类图只需静态坐标，SVG 直接渲染体积最小、无运行时依赖，
 * 也不受第三方主题影响；交互只保留「悬停看原值」（<title>）。
 * 数据装配在 `series.ts` 完成，本组件不接收原始结果集，避免两处各判一次合法性。
 */
import { computed } from "vue";

import { CHART_PALETTE, formatNumber } from "../series";
import type { ChartData } from "../series";

const props = defineProps<{ data: ChartData }>();

const LINE_WIDTH = 640;
const LINE_PAD = { left: 68, right: 18, top: 18, bottom: 44 };

const color = (index: number): string =>
  CHART_PALETTE[index % CHART_PALETTE.length] ?? "#2563eb";

const kpi = computed(() => (props.data.kind === "kpi" ? props.data : null));

const line = computed(() => {
  const data = props.data;
  if (data.kind !== "line") {
    return null;
  }
  const points = data.points;
  const count = points.length;
  const values = points.map((point) => point.value);
  let min = Math.min(...values);
  let max = Math.max(...values);
  if (min === max) {
    min -= 1;
    max += 1;
  } else {
    const padding = (max - min) * 0.08;
    min -= padding;
    max += padding;
  }
  const innerWidth = LINE_WIDTH - LINE_PAD.left - LINE_PAD.right;
  const innerHeight = 300 - LINE_PAD.top - LINE_PAD.bottom;
  const coords = points.map((point, index) => ({
    x:
      LINE_PAD.left +
      (count <= 1 ? innerWidth / 2 : (index * innerWidth) / (count - 1)),
    y: LINE_PAD.top + innerHeight * (1 - (point.value - min) / (max - min)),
    label: point.label,
    value: point.value,
  }));
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((ratio) => ({
    y: LINE_PAD.top + innerHeight * (1 - ratio),
    value: min + (max - min) * ratio,
  }));
  const step = Math.max(1, Math.ceil(count / 6));
  const xLabels = coords
    .map((coord, index) => ({ ...coord, index }))
    .filter((coord) => coord.index % step === 0 || coord.index === count - 1)
    .map((coord) => ({ x: coord.x, label: coord.label }));
  return {
    polyline: coords.map((coord) => `${coord.x.toFixed(1)},${coord.y.toFixed(1)}`).join(" "),
    coords,
    ticks,
    xLabels,
    width: LINE_WIDTH,
    height: 300,
  };
});

const bar = computed(() => {
  const data = props.data;
  if (data.kind !== "bar") {
    return null;
  }
  const points = data.points;
  const labelWidth = 148;
  const width = 640;
  const rowHeight = 30;
  const top = 12;
  const height = top * 2 + points.length * rowHeight;
  const max = Math.max(...points.map((point) => Math.abs(point.value)), 1);
  const track = width - labelWidth - 96;
  return {
    width,
    height,
    labelWidth,
    rows: points.map((point, index) => ({
      y: top + index * rowHeight,
      label: point.label,
      value: point.value,
      barWidth: Math.max(2, (Math.abs(point.value) / max) * track),
      color: color(index),
    })),
  };
});

const pie = computed(() => {
  const data = props.data;
  if (data.kind !== "pie") {
    return null;
  }
  const points = data.points;
  const total = points.reduce((sum, point) => sum + point.value, 0);
  if (total <= 0) {
    return null;
  }
  const cx = 120;
  const cy = 120;
  const outer = 96;
  const inner = 58;
  let angle = -Math.PI / 2;
  const slices = points.map((point, index) => {
    const sweep = (point.value / total) * Math.PI * 2;
    const start = angle;
    const end = angle + sweep;
    angle = end;
    const large = sweep > Math.PI ? 1 : 0;
    const path = [
      `M ${cx + inner * Math.cos(start)} ${cy + inner * Math.sin(start)}`,
      `L ${cx + outer * Math.cos(start)} ${cy + outer * Math.sin(start)}`,
      `A ${outer} ${outer} 0 ${large} 1 ${cx + outer * Math.cos(end)} ${cy + outer * Math.sin(end)}`,
      `L ${cx + inner * Math.cos(end)} ${cy + inner * Math.sin(end)}`,
      `A ${inner} ${inner} 0 ${large} 0 ${cx + inner * Math.cos(start)} ${cy + inner * Math.sin(start)}`,
      "Z",
    ].join(" ");
    return {
      path,
      color: color(index),
      label: point.label,
      value: point.value,
      share: (point.value / total) * 100,
    };
  });
  return { cx, cy, slices, total };
});
</script>

<template>
  <figure class="chart">
    <div
      v-if="kpi"
      class="kpi"
    >
      <span class="kpi__value">{{ formatNumber(kpi.value) }}</span>
      <span class="kpi__label">{{ kpi.label }}</span>
    </div>

    <svg
      v-else-if="line"
      class="chart__svg"
      :viewBox="`0 0 ${line.width} ${line.height}`"
      role="img"
      aria-label="折线图"
    >
      <g>
        <line
          v-for="tick in line.ticks"
          :key="tick.y"
          :x1="LINE_PAD.left"
          :x2="line.width - LINE_PAD.right"
          :y1="tick.y"
          :y2="tick.y"
          class="grid"
        />
        <text
          v-for="tick in line.ticks"
          :key="`t-${tick.y}`"
          :x="LINE_PAD.left - 8"
          :y="tick.y + 4"
          class="axis"
          text-anchor="end"
        >{{ formatNumber(tick.value) }}</text>
      </g>
      <polyline
        :points="line.polyline"
        fill="none"
        stroke="#2563eb"
        stroke-width="2"
        stroke-linejoin="round"
        stroke-linecap="round"
      />
      <g>
        <circle
          v-for="(point, index) in line.coords"
          :key="`p-${index}`"
          :cx="point.x"
          :cy="point.y"
          r="2.5"
          fill="#2563eb"
        >
          <title>{{ point.label }}：{{ formatNumber(point.value) }}</title>
        </circle>
      </g>
      <g>
        <text
          v-for="(item, index) in line.xLabels"
          :key="`x-${index}`"
          :x="item.x"
          :y="line.height - 14"
          class="axis"
          text-anchor="middle"
        >{{ item.label }}</text>
      </g>
    </svg>

    <svg
      v-else-if="bar"
      class="chart__svg"
      :viewBox="`0 0 ${bar.width} ${bar.height}`"
      role="img"
      aria-label="柱状图"
    >
      <g
        v-for="(row, index) in bar.rows"
        :key="`b-${index}`"
      >
        <text
          :x="0"
          :y="row.y + 14"
          class="axis"
        >{{ row.label.length > 12 ? `${row.label.slice(0, 12)}…` : row.label }}</text>
        <rect
          :x="bar.labelWidth"
          :y="row.y + 2"
          :width="row.barWidth"
          :height="16"
          :fill="row.color"
          rx="3"
        >
          <title>{{ row.label }}：{{ formatNumber(row.value) }}</title>
        </rect>
        <text
          :x="bar.labelWidth + row.barWidth + 8"
          :y="row.y + 14"
          class="value"
        >{{ formatNumber(row.value) }}</text>
      </g>
    </svg>

    <div
      v-else-if="pie"
      class="pie"
    >
      <svg
        class="chart__svg pie__svg"
        viewBox="0 0 240 240"
        role="img"
        aria-label="占比图"
      >
        <path
          v-for="(slice, index) in pie.slices"
          :key="`s-${index}`"
          :d="slice.path"
          :fill="slice.color"
          stroke="#fff"
          stroke-width="1"
        >
          <title>{{ slice.label }}：{{ formatNumber(slice.value) }}（{{ slice.share.toFixed(1) }}%）</title>
        </path>
        <text
          :x="pie.cx"
          :y="pie.cy - 4"
          class="pie__total"
          text-anchor="middle"
        >{{ formatNumber(pie.total) }}</text>
        <text
          :x="pie.cx"
          :y="pie.cy + 14"
          class="axis"
          text-anchor="middle"
        >合计</text>
      </svg>
      <ul class="legend">
        <li
          v-for="(slice, index) in pie.slices"
          :key="`l-${index}`"
        >
          <span
            class="legend__dot"
            :style="{ background: slice.color }"
          />
          <span class="legend__label">{{ slice.label }}</span>
          <span class="legend__value">{{ slice.share.toFixed(1) }}%</span>
        </li>
      </ul>
    </div>
  </figure>
</template>

<style scoped>
.chart {
  margin: 0;
  padding: var(--iq-space-3);
  border: 1px solid var(--iq-color-border);
  border-radius: var(--iq-radius-md);
  background: var(--iq-color-bg);
}

.chart__svg {
  display: block;
  width: 100%;
  height: auto;
}

.grid {
  stroke: var(--iq-color-border);
  stroke-width: 1;
  stroke-dasharray: 3 3;
}

.axis {
  fill: var(--iq-color-text-muted);
  font-size: 11px;
}

.value {
  fill: var(--iq-color-text);
  font-size: 11px;
}

.kpi {
  display: flex;
  flex-direction: column;
  gap: var(--iq-space-1);
  padding: var(--iq-space-4) var(--iq-space-2);
}

.kpi__value {
  font-size: 32px;
  font-weight: 600;
  color: var(--iq-color-text);
  line-height: 1.1;
}

.kpi__label {
  color: var(--iq-color-text-muted);
  font-size: var(--iq-font-size-sm);
}

.pie {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--iq-space-4);
}

.pie__svg {
  width: min(240px, 46%);
}

.pie__total {
  fill: var(--iq-color-text);
  font-size: 16px;
  font-weight: 600;
}

.legend {
  flex: 1;
  min-width: 180px;
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.legend li {
  display: flex;
  align-items: center;
  gap: var(--iq-space-2);
  font-size: var(--iq-font-size-sm);
}

.legend__dot {
  width: 10px;
  height: 10px;
  border-radius: 2px;
  flex: none;
}

.legend__label {
  flex: 1;
  color: var(--iq-color-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.legend__value {
  color: var(--iq-color-text-muted);
  font-variant-numeric: tabular-nums;
}
</style>