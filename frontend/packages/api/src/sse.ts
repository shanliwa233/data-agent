/**
 * SSE 客户端：消费 `/ask/{id}/stream`，按帧回调。
 *
 * - `seq` 单调递增；断线重连把上次收到的 seq 放进 `Last-Event-ID`，服务端回放；
 * - 令牌只从内存 provider 取，不读 localStorage（红线 6）；
 * - 解析器纯函数单独导出，便于单测覆盖 event/data 多行与空白块。
 */

import { API_BASE, getAccessToken } from "./index";
import { ApiError } from "./failures";

export interface SseFrame<T = Record<string, unknown>> {
  event: string;
  stage: string;
  seq: number;
  elapsed_ms: number;
  payload: T;
}

export interface StreamHandlers {
  onFrame: (frame: SseFrame) => void;
  onClose?: () => void;
}

function parseErrorStatus(status: number, text: string): ApiError {
  let code = "INTERNAL_ERROR";
  let message = "请求失败";
  let traceId: string | null = null;
  try {
    const body: Record<string, unknown> = JSON.parse(text);
    if (typeof body["code"] === "string") code = body["code"];
    if (typeof body["message"] === "string") message = body["message"];
    if (typeof body["trace_id"] === "string") traceId = body["trace_id"];
  } catch {
    // 非 JSON 错误体：保留通用提示，不回显内部地址
  }
  return new ApiError(status, code, message, {}, traceId);
}

/** 解析单个 SSE 块（`event:` / `data:` 行）；无 data 返回 null。 */
export function parseSseBlock(block: string): SseFrame | null {
  let event = "message";
  let data = "";
  for (const line of block.split(/\r?\n/)) {
    if (line.startsWith("event:")) {
      event = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      data += line.slice(5).trim();
    }
  }
  if (!data) {
    return null;
  }
  const json = JSON.parse(data) as Partial<SseFrame>;
  return {
    event: typeof json.event === "string" ? json.event : event,
    stage: typeof json.stage === "string" ? json.stage : event,
    seq: typeof json.seq === "number" ? json.seq : 0,
    elapsed_ms: typeof json.elapsed_ms === "number" ? json.elapsed_ms : 0,
    payload: (json.payload as Record<string, unknown>) ?? {},
  };
}

export async function streamAsk(
  queryId: string,
  handlers: StreamHandlers,
  options: { lastEventId?: number; signal?: AbortSignal } = {},
): Promise<void> {
  const headers: Record<string, string> = { Accept: "text/event-stream" };
  const token = getAccessToken();
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  if (options.lastEventId) {
    headers["Last-Event-ID"] = String(options.lastEventId);
  }

  const init: RequestInit = {
    credentials: "include",
    headers,
  };
  if (options.signal) {
    init.signal = options.signal;
  }
  const response = await fetch(`${API_BASE}/api/v1/ask/${queryId}/stream`, init);
  if (!response.ok || !response.body) {
    const text = await response.text();
    throw parseErrorStatus(response.status, text);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        break;
      }
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split(/\r?\n\r?\n/);
      buffer = blocks.pop() ?? "";
      for (const block of blocks) {
        const frame = parseSseBlock(block);
        if (frame) {
          handlers.onFrame(frame);
        }
      }
    }
  } finally {
    reader.releaseLock();
    handlers.onClose?.();
  }
}
