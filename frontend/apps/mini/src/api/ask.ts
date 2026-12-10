/** 问数接口：创建任务、消费事件流、回看结果卡。 */

import { apiBase, HttpError, request } from "./http";
import type { AskAccepted, MpCardOut, QueryLogListOut } from "./types";

export async function createAsk(question: string): Promise<AskAccepted> {
  return request<AskAccepted>("/api/v1/ask", { method: "POST", data: { question } });
}

export async function answerClarify(queryId: string, answer: string): Promise<AskAccepted> {
  return request<AskAccepted>(`/api/v1/clarify/${queryId}`, {
    method: "POST",
    data: { answer },
  });
}

export async function loadCard(queryId: string): Promise<MpCardOut> {
  return request<MpCardOut>(`/api/v1/mp/queries/${queryId}/card`);
}

export async function recentQueries(limit = 10): Promise<QueryLogListOut> {
  return request<QueryLogListOut>(`/api/v1/queries?page=1&page_size=${limit}`);
}

/** H5 的 `EventSource` 不能带令牌，这里直接给出流地址，令牌由 sse.ts 加头。 */
export function streamUrl(queryId: string): string {
  return `${apiBase()}/api/v1/ask/${queryId}/stream`;
}

export function assertStreamSupport(): void {
  if (typeof fetch !== "function" && typeof uni.request !== "function") {
    throw new HttpError(0, "UPSTREAM_UNAVAILABLE", "当前环境不支持流式接收");
  }
}