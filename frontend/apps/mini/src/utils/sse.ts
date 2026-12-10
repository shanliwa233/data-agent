/**
 * SSE 消费层：H5 用 `fetch` + `ReadableStream`，小程序用 `enableChunked` 分块接收。
 *
 * 不能用 `EventSource`：它无法带 `Authorization` 头（正式版没有 Cookie 可依赖）。
 * 两者的解析逻辑共用 `SseParser`，只把「字节流 → 文本块」这一层按平台分支。
 *
 * 帧分隔符必须按 CRLF 兼容处理：后端 `_sse_frame()` 发的是 `\r\n\r\n`，
 * 只按 `\n\n` 切会一帧都切不出来（表现为进度不走、跑完一片空白）。
 */

import type { AskFrame } from "../api/types";
import { apiBase, HttpError } from "../api/http";

export interface StreamHandlers {
  onFrame: (frame: AskFrame) => void;
  onError: (error: HttpError) => void;
  onClose: () => void;
}

/** 空行分隔帧：SSE 规范允许 `\r\n`，块边界也可能把 `\r\n` 拆开，用正则匹配。 */
const FRAME_SEPARATOR = /\r?\n\r?\n/;
const LINE_SEPARATOR = /\r?\n/;

/** 按 SSE 规范切帧：`event:` 与 `data:` 两行一组，空行分隔。 */
export class SseParser {
  private buffer = "";

  constructor(private readonly emit: (frame: AskFrame) => void) {}

  push(chunk: string): void {
    this.buffer += chunk;
    let match = FRAME_SEPARATOR.exec(this.buffer);
    while (match) {
      const block = this.buffer.slice(0, match.index);
      this.buffer = this.buffer.slice(match.index + match[0].length);
      this.parseBlock(block);
      match = FRAME_SEPARATOR.exec(this.buffer);
    }
  }

  private parseBlock(block: string): void {
    for (const rawLine of block.split(LINE_SEPARATOR)) {
      const line = rawLine.trimEnd();
      if (!line.startsWith("data:")) {
        continue;
      }
      const text = line.slice(5).trim();
      if (!text) {
        continue;
      }
      try {
        this.emit(JSON.parse(text) as AskFrame);
      } catch {
        // 坏帧直接丢弃：SSE 允许服务端发心跳/注释行，不能因此打断整条流。
      }
    }
  }
}

/** 兜底：微信低版本没有 TextDecoder，按 UTF-8 手工解码（足够解析 JSON 帧）。 */
function decodeFallback(buffer: ArrayBuffer): string {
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

/**
 * 分块解码：网络分块常把一个汉字的 3 个字节切开，必须用流式解码，
 * 否则每块单独 decode 会把中文切坏，JSON 解析随之失败。
 */
function createChunkDecoder(): (buffer: ArrayBuffer) => string {
  if (typeof TextDecoder !== "undefined") {
    const decoder = new TextDecoder("utf-8");
    return (buffer) => decoder.decode(buffer, { stream: true });
  }
  return decodeFallback;
}

function openWithFetch(url: string, token: string, handlers: StreamHandlers): () => void {
  const controller = new AbortController();
  const decodeChunk = createChunkDecoder();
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
        parser.push(decodeChunk(value.buffer as ArrayBuffer));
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
  const decodeChunk = createChunkDecoder();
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
      parser.push(decodeChunk(chunk.data));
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