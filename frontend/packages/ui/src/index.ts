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
