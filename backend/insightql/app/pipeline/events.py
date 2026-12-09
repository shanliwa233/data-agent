"""SSE 事件日志：帧有序落盘、seq 单调递增、支持断线按 `Last-Event-ID` 续传。

契约（docs/02 §2.2、C-07）：每帧 `{event, stage, elapsed_ms, payload}`；
`meta` / `sql` / `table` / `chart` 都是 payload 内字段，不单列事件类型。
日志只保留已产生的帧，重连时先回放 `seq > Last-Event-ID` 的历史帧，再订阅新帧，
**不重跑整条流水线**。
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Final

from app.pipeline.states import Stage


@dataclass(frozen=True)
class EventFrame:
    """一帧不可变事件；`seq` 从 1 开始单调递增。"""

    seq: int
    event: str
    stage: str
    elapsed_ms: int
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "event": self.event,
            "stage": self.stage,
            "elapsed_ms": self.elapsed_ms,
            "payload": self.payload,
        }


class EventLog:
    """进程内事件队列：P0 单实例足够；多实例时帧与会话态一起迁 Redis。"""

    CLOSE_SENTINEL: Final = object()

    def __init__(self) -> None:
        self._started = time.perf_counter()
        self._frames: list[EventFrame] = []
        self._subscribers: list[asyncio.Queue[EventFrame | object]] = []
        self._closed = False

    def _elapsed_ms(self) -> int:
        return int((time.perf_counter() - self._started) * 1000)

    def append(self, event: Stage | str, payload: dict[str, Any]) -> EventFrame:
        """追加一帧；`stage` 与 `event` 同名（error 帧除外，由调用方给阶段）。"""
        if self._closed:
            raise RuntimeError("事件日志已关闭，禁止再追加帧")
        event_name = event.value if isinstance(event, Stage) else str(event)
        frame = EventFrame(
            seq=len(self._frames) + 1,
            event=event_name,
            stage=event_name,
            elapsed_ms=self._elapsed_ms(),
            payload=payload,
        )
        self._frames.append(frame)
        for queue in list(self._subscribers):
            queue.put_nowait(frame)
        return frame

    def replay_after(self, last_seq: int) -> list[EventFrame]:
        """返回 `seq > last_seq` 的历史帧；`last_seq` 非法（0/负数）时全量回放。"""
        if last_seq < 0:
            last_seq = 0
        return [frame for frame in self._frames if frame.seq > last_seq]

    @property
    def latest_seq(self) -> int:
        return len(self._frames)

    def subscribe(self) -> asyncio.Queue[EventFrame | object]:
        """订阅后续帧；关闭时队列收到哨兵，消费者据此结束流。"""
        queue: asyncio.Queue[EventFrame | object] = asyncio.Queue()
        # 已落库的历史帧由回放负责，订阅通道只推新帧，避免重复。
        self._subscribers.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[EventFrame | object]) -> None:
        if queue in self._subscribers:
            self._subscribers.remove(queue)

    def close(self) -> None:
        """流水线终态后关闭广播；未读订阅者收到哨兵退出。"""
        self._closed = True
        for queue in list(self._subscribers):
            queue.put_nowait(self.CLOSE_SENTINEL)
        self._subscribers.clear()
