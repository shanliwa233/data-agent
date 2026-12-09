export { default as QEmptyState } from "./components/QEmptyState.vue";
export { default as QErrorState } from "./components/QErrorState.vue";
export { default as QStatusTag } from "./components/QStatusTag.vue";
export { default as QTable } from "./components/QTable.vue";
export type { StatusTone, TableColumn } from "./types";

export const BRAND = "InsightQL";

export function statusTone(code: string): "ok" | "warn" | "danger" {
  if (code.startsWith("AUTH")) {
    return "danger";
  }
  if (code.startsWith("UPSTREAM") || code.startsWith("RATE")) {
    return "warn";
  }
  return "ok";
}
