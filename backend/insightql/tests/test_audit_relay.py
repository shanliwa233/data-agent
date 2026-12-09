"""审计 relay：成功标记、失败退避重试、超限转 dead、指数退避时序。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.clients.audit_events import AuditEventsClient
from app.core.errors import ApiError
from app.repositories.queries import OutboxRow
from app.services import audit_relay


class FakeSession:
    def __init__(self) -> None:
        self.committed = False

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    async def commit(self) -> None:
        self.committed = True


class FakeFactory:
    def __init__(self, session: FakeSession) -> None:
        self._session = session

    def __call__(self) -> FakeSession:
        return self._session


class RecordingClient(AuditEventsClient):
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.batches: list[list[dict[str, object]]] = []

    async def report_batch(self, events: list[dict[str, object]]) -> None:
        self.batches.append(events)
        if self.fail:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "认证中心不可用")


def _row(event_id: str, retry: int, age_s: float = 10_000) -> OutboxRow:
    return OutboxRow(
        id=1,
        event_id=event_id,
        payload={"event": "data.query"},
        retry=retry,
        created_at=datetime.now(UTC) - timedelta(seconds=age_s),
    )


def _relay(client: RecordingClient, rows: list[OutboxRow]) -> audit_relay.AuditRelay:
    relay = audit_relay.AuditRelay(FakeFactory(FakeSession()), client)
    return relay


def test_backoff_exponential_and_capped() -> None:
    relay = audit_relay.AuditRelay(FakeFactory(FakeSession()), RecordingClient())
    assert relay._delay_s(0) == 30
    assert relay._delay_s(1) == 60
    assert relay._delay_s(2) == 120
    assert relay._delay_s(20) == 3_600


def test_not_due_before_delay() -> None:
    relay = audit_relay.AuditRelay(FakeFactory(FakeSession()), RecordingClient())
    fresh = _row("e1", retry=0, age_s=1)
    assert not relay._is_due(fresh, datetime.now(UTC))


def test_success_marks_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    client = RecordingClient()
    relay = _relay(client, [])
    rows = [_row("e1", 0)]
    monkeypatch.setattr(audit_relay, "list_pending_outbox", lambda *_a, **_k: _async(rows))
    sent: list[str] = []
    monkeypatch.setattr(
        audit_relay, "mark_outbox_sent", lambda _s, eid: _async(sent.append(eid))
    )

    stats = asyncio_run(relay.drain_once())
    assert stats.sent == 1
    assert sent == ["e1"]
    assert client.batches[0][0]["event_id"] == "e1"


def test_failure_increments_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    client = RecordingClient(fail=True)
    relay = _relay(client, [])
    rows = [_row("e1", retry=0)]
    monkeypatch.setattr(audit_relay, "list_pending_outbox", lambda *_a, **_k: _async(rows))
    retried: list[tuple[str, int, bool]] = []
    monkeypatch.setattr(
        audit_relay,
        "mark_outbox_retry",
        lambda _s, eid, retry, dead: _async(retried.append((eid, retry, dead))),
    )

    stats = asyncio_run(relay.drain_once())
    assert stats.retried == 1
    assert retried == [("e1", 1, False)]


def test_max_retry_marks_dead(monkeypatch: pytest.MonkeyPatch) -> None:
    client = RecordingClient(fail=True)
    relay = audit_relay.AuditRelay(FakeFactory(FakeSession()), client, max_retry=2)
    rows = [_row("e1", retry=1)]
    monkeypatch.setattr(audit_relay, "list_pending_outbox", lambda *_a, **_k: _async(rows))
    retried: list[tuple[str, int, bool]] = []
    monkeypatch.setattr(
        audit_relay,
        "mark_outbox_retry",
        lambda _s, eid, retry, dead: _async(retried.append((eid, retry, dead))),
    )

    stats = asyncio_run(relay.drain_once())
    assert stats.dead == 1
    assert retried == [("e1", 2, True)]


async def _async(value: object) -> object:
    return value


def asyncio_run(coro: object) -> object:
    import asyncio

    return asyncio.run(coro)  # type: ignore[arg-type]
