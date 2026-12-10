/**
 * SSE 消费层：H5 用 `fetch` + `ReadableStream`，小程序用 `enableChunked` 分块接收。
 *
 * 不能用 `EventSource`：它无法带 `Authorization` 头（正式版没有 Cookie 可依赖）。
 * 两者的解析逻辑共用 `SseParser`，只把「字节流 → 文本块」这一层按平台分支。
 */

import type { AskFrame } from "../api/types";
import { apiBase, HttpError } from "../api/http";

export interface StreamHandlers {
  onFrame: (frame: AskFrame) => void;
  onError: (error: HttpError) => void;
  onClose: () => void;
}

/** 按 SSE 规范切帧：`event:` 与 `data:` 两行一组，空行分隔。 */
export class SseParser {
  private buffer = "";
  private event = "";

  constructor(private readonly emit: (frame: AskFrame) => void) {}

  push(chunk: string): void {
    this.buffer += chunk;
    let boundary = this.buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const block = this.buffer.slice(0, boundary);
      this.buffer = this.buffer.slice(boundary + 2);
      this.parseBlock(block);
      boundary = this.buffer.indexOf("\n\n");
    }
  }

  private parseBlock(block: string): void {
    for (const rawLine of block.split("\n")) {
      const line = rawLine.trimEnd();
      if (line.startsWith("event:")) {
        this.event = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        const text = line.slice(5).trim();
        if (!text) {
          continue;
        }
        try {
          const frame = JSON.parse(text) as AskFrame;
          this.emit(frame);
        } catch {
          continue;
        }
      }
    }
    this.event = "";
  }
}

function decode(buffer: ArrayBuffer): string {
  if (typeof TextDecoder !== "undefined") {
    return new TextDecoder("utf-8").decode(buffer);
  }
  // 兜底：微信低版本没有 TextDecoder，按 UTF-8 手工解码（足够解析 JSON 帧）
  const bytes = new Uint8Array(buffer);
  let out = "";
  let index = 0;
  while (index < bytes.length) {
    const byte = bytes[index] ?? 0;
    if (byte < 0x80) {
      out += String.fromCharCode(byte);
      index += 1;
    } else if (byte < 0xe0) {
      out += String.fromCharCode(((byte & 0x1f) << 6) | ((bytes[index + 1] ?? 0) & 0x3f));
      index += 2;
    } else if (byte < 0xf0) {
      out += String.fromCharCode(
        ((byte & 0x0f) << 12) | (((bytes[index + 1] ?? 0) & 0x3f) << 6) | ((bytes[index + 2] ?? 0) & 0x3f),
      );
      index += 3;
    } else {
      index += 4;
    }
  }
  return out;
}

function openWithFetch(url: string, token: string, handlers: StreamHandlers): () => void {
  const controller = new AbortController();
  void (async () => {
    try {
      const response = await fetch(url, {
        headers: { Authorization: `Bearer ${token}`, Accept: "text/event-stream" },
        signal: controller.signal,
      });
      if (!response.ok || !response.body) {
        handlers.onError(new HttpError(response.status, "UPSTREAM_UNAVAILABLE", "流式通道不可用"));
        return;
      }
      const reader = response.body.getReader();
      const parser = new SseParser(handlers.onFrame);
      for (;;) {
        const { value, done } = await reader.read();
        if (done) {
          break;
        }
        parser.push(decode(value.buffer as ArrayBuffer));
      }
      handlers.onClose();
    } catch (error) {
      if (controller.signal.aborted) {
        return;
      }
      handlers.onError(new HttpError(0, "UPSTREAM_UNAVAILABLE", error instanceof Error ? error.message : "网络中断"));
    }
  })();
  return () => controller.abort();
}

function openWithChunked(url: string, token: string, handlers: StreamHandlers): () => void {
  const parser = new SseParser(handlers.onFrame);
  /** 微信基础库有 `onChunkReceived`，但 @dcloudio/types 未声明，这里按可选能力断言。 */
  interface ChunkedTask {
    onChunkReceived?: (listener: (chunk: { data: ArrayBuffer }) => void) => void;
    abort: () => void;
  }
  const task = uni.request({
    url,
    method: "GET",
    header: { Authorization: `Bearer ${token}`, Accept: "text/event-stream" },
    enableChunked: true,
    timeout: 120000,
    success: (response) => {
      if (response.statusCode !== 200) {
        handlers.onError(new HttpError(response.statusCode, "UPSTREAM_UNAVAILABLE", "流式通道不可用"));
        return;
      }
      handlers.onClose();
    },
    fail: () => {
      handlers.onError(new HttpError(0, "UPSTREAM_UNAVAILABLE", "网络中断，请重试"));
    },
  }) as unknown as ChunkedTask;
  if (typeof task.onChunkReceived === "function") {
    task.onChunkReceived((chunk) => {
      parser.push(decode(chunk.data));
    });
  }
  return () => {
    task.abort();
  };
}

export function openAskStream(queryId: string, token: string, handlers: StreamHandlers): () => void {
  const url = `${apiBase()}/api/v1/ask/${queryId}/stream`;
  if (typeof fetch === "function") {
    return openWithFetch(url, token, handlers);
  }
  return openWithChunked(url, token, handlers);
}