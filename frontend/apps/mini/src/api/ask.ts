/** 问数接口：创建任务、消费事件流、回看结果卡。 */

import { apiBase, HttpError, request } from "./http";
import type { AskAccepted, MpCardOut, QueryLogDetailOut, QueryLogListOut } from "./types";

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

/** 单条详情：流断了之后用它确认这条问数到底是成功还是失败，再决定跳结果页还是报错。 */
export async function loadDetail(queryId: string): Promise<QueryLogDetailOut> {
  return request<QueryLogDetailOut>(`/api/v1/queries/${queryId}`);
}

/** 最近问数：接口只认 `limit` 与游标 `before_id`，`page/page_size` 会被忽略。 */
export async function recentQueries(limit = 10): Promise<QueryLogListOut> {
  return request<QueryLogListOut>(`/api/v1/queries?limit=${limit}`);
}

/** 历史分页：按主键倒序游标翻页，`beforeId` 取上一页最后一条的 `query_id`。 */
export async function pageQueries(limit = 20, beforeId?: number): Promise<QueryLogListOut> {
  const cursor = beforeId ? `&before_id=${beforeId}` : "";
  return request<QueryLogListOut>(`/api/v1/queries?limit=${limit}${cursor}`);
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