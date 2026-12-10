/** 结果页共享态：一次问数的卡片。页面之间传递 query_id，不传大对象。 */

import { describeFailureText } from "@insightql/api";
import { reactive } from "vue";

import { loadCard } from "../api/ask";
import type { MpCardOut } from "../api/types";

export const resultState = reactive({
  queryId: "",
  question: "",
  card: null as MpCardOut | null,
  loading: false,
  error: "",
});

export function setResult(queryId: string, question: string, card: MpCardOut | null): void {
  resultState.queryId = queryId;
  resultState.question = question;
  resultState.card = card;
  resultState.error = "";
}

/** 回看：内存里有就直接用，否则按 query_id 拉快照（分享打开走这条路）。 */
export async function ensureCard(queryId: string): Promise<void> {
  if (resultState.queryId === queryId && resultState.card) {
    return;
  }
  resultState.queryId = queryId;
  resultState.loading = true;
  resultState.error = "";
  try {
    resultState.card = await loadCard(queryId);
  } catch (error) {
    resultState.card = null;
    resultState.error = describeFailureText(error);
  } finally {
    resultState.loading = false;
  }
}