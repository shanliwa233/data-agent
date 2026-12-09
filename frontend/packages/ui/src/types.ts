export interface TableColumn {
  key: string;
  label: string;
  align?: "left" | "center" | "right";
  width?: string;
}

export type StatusTone = "success" | "warning" | "danger" | "info" | "neutral";
