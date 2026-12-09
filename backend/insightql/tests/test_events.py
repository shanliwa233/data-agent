"""事件日志：seq 单调、回放续传、订阅新帧与关闭哨兵。"""

from __future__ import annotations

import asyncio

from app.pipeline.events import EventLog


def test_seq_is_monotonic() -> None:
    log = EventLog()
    frames = [log.append("recall", {"i": i}) for i in range(3)]
    assert [frame.seq for frame in frames] == [1, 2, 3]
    assert log.latest_seq == 3


def test_replay_after_returns_only_newer() -> None:
    log = EventLog()
    for i in range(4):
        log.append("generate", {"i": i})
    replay = log.replay_after(2)
    assert [frame.seq for frame in replay] == [3, 4]
    assert log.replay_after(0)[0].seq == 1


async def _live_subscribe() -> None:
    log = EventLog()
    queue = log.subscribe()
    log.append("guard", {"passed": True})
    frame = await asyncio.wait_for(queue.get(), timeout=1)
    assert frame.event == "guard"
    log.close()
    sentinel = await asyncio.wait_for(queue.get(), timeout=1)
    assert sentinel is EventLog.CLOSE_SENTINEL


def test_subscribe_receives_live_frames_and_close() -> None:
    asyncio.run(_live_subscribe())


def test_closed_log_rejects_new_frames() -> None:
    log = EventLog()
    log.close()
    try:
        log.append("done", {})
    except RuntimeError:
        return
    raise AssertionError("关闭后追加帧应当抛错")
