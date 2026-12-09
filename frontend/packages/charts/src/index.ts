/** 图表配色、数据装配与 SVG 组件的唯一来源。 */
export { default as QChart } from "./components/QChart.vue";
export {
  buildChart,
  CHART_PALETTE,
  formatNumber,
  MAX_CATEGORY_POINTS,
  MAX_LINE_POINTS,
} from "./series";
export type { ChartBuild, ChartData, ChartKind, ChartPoint, ChartSpec } from "./series";