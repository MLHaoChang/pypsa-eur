"""live-voice 20: the progress stream survives a proxy's clean close.

A proxy with an idle timeout can close a quiet GET /progress cleanly while the
monitor still runs. The server now sends a `: keepalive` comment (no `id:`, so
it never moves Last-Event-ID) on an idle stream, and a final `progress_end`
frame on every close it makes itself, so the client can tell its own end from
a cut (`.scratch/live-voice/issues/20-progress-stream-clean-close-behind-proxies.md`,
GK B plan GO conditions).
"""

from __future__ import annotations

# ruff: noqa: F811 -- imported pytest fixtures
import pytest

from routers import chat as chat_router
from services import shutdown as shutdown_service
from tests.test_lv11c_progress_resume import _get, _lines, owned  # noqa: F401


def _blocks(body: str) -> list[str]:
    return [b for b in body.split("\n\n") if b.strip()]


def _end(reason: str) -> str:
    return f'event: progress_end\ndata: {{"reason": "{reason}"}}'


def _active_for(owned, monkeypatch, rounds: int) -> None:
    calls = []

    def active(_tid=None):
        calls.append(1)
        return len(calls) <= rounds

    monkeypatch.setattr(owned, "detached_monitor_active", active)


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(chat_router, "PROGRESS_POLL_SECONDS", 0.01)


def test_the_keepalive_interval_is_a_named_fifteen_seconds():
    assert chat_router.PROGRESS_KEEPALIVE_SECONDS == 15.0


def test_a_monitor_end_closes_with_a_final_frame_that_has_no_id(client, owned):
    _lines(owned, "a")
    blocks = _blocks(_get(client, owned).text)
    assert blocks[0].startswith("id: ")
    assert blocks[-1] == _end("monitor_ended")


def test_an_idle_watched_stream_sends_keepalive_comments_without_an_id(
    client, owned, fast, monkeypatch
):
    monkeypatch.setattr(chat_router, "PROGRESS_KEEPALIVE_SECONDS", 0.0)
    _active_for(owned, monkeypatch, 4)
    _lines(owned, "a")
    blocks = _blocks(_get(client, owned).text)
    keepalives = [b for b in blocks if b.startswith(":")]
    assert len(keepalives) >= 2
    assert set(keepalives) == {": keepalive"}
    # Only the one solver line carries an id: a keepalive never moves the
    # client's Last-Event-ID.
    assert [b for b in blocks if "id:" in b] == [blocks[0]]
    assert blocks[-1] == _end("monitor_ended")


def test_a_keepalive_waits_for_its_interval(client, owned, fast, monkeypatch):
    _active_for(owned, monkeypatch, 4)
    blocks = _blocks(_get(client, owned).text)
    assert blocks == [_end("monitor_ended")]


def test_shutdown_closes_a_watched_stream_with_a_final_frame(
    client, owned, fast, monkeypatch
):
    _active_for(owned, monkeypatch, 50)
    monkeypatch.setattr(shutdown_service, "mutations_gated", lambda: True)
    _lines(owned, "a")
    blocks = _blocks(_get(client, owned).text)
    assert blocks[-1] == _end("shutdown")
    assert len(blocks) == 2


def test_a_fault_closes_the_stream_with_a_final_frame(client, owned, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("ring broke")

    monkeypatch.setattr(owned, "drain_detached_progress", broken)
    assert _blocks(_get(client, owned).text) == [_end("error")]
