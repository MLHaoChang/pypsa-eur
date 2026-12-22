"""What `main.lifespan` runs at startup (live-voice 25).

FastAPI ignores `@app.on_event("startup")` handlers when the app has its own
lifespan, so the speech setup and the API-key log line never ran.
"""

from __future__ import annotations

import logging
import threading

import main
import pytest
from fastapi.testclient import TestClient
from harness.providers import hosted_speech as hs
from harness.providers.livekit_media import LiveKitTransport
from services import durable_conversation as dc
from services import live_speech as ls

from tests.test_live_speech_session_lc07 import (  # noqa: F401
    PROJECT,
    _reset,
    _start,
    _thread,
    _thread_json,
    transport,
)
from tests.test_live_voice_probe_gate_lv01 import FAKE


@pytest.fixture
def speech_env(monkeypatch):
    for name, value in FAKE.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv(ls.ENABLE_ENV, "1")


@pytest.fixture
def sweeps(monkeypatch):
    calls: list[int] = []
    monkeypatch.setattr(ls, "start_boot_sweep", lambda: calls.append(1))
    return calls


def _boot() -> None:
    with TestClient(main.app) as client:
        assert client.get("/api/health").status_code == 200


def test_the_app_has_no_ignored_startup_handlers():
    """An `on_event` handler would be dropped without a word: call it from
    `lifespan` instead."""
    assert main.app.router.on_startup == []
    assert main.app.router.on_shutdown == []


def test_startup_sets_up_speech_when_it_is_enabled(_auth_db, speech_env, sweeps):
    ls.configure_transport(None)
    _boot()
    assert isinstance(ls._TRANSPORT, LiveKitTransport)
    assert sweeps == [1]


def test_startup_leaves_speech_alone_when_it_is_off(
    _auth_db, speech_env, sweeps, monkeypatch
):
    monkeypatch.delenv(ls.ENABLE_ENV)
    ls.configure_transport(None)
    _boot()
    assert ls._TRANSPORT is None
    assert sweeps == []


def test_startup_logs_whether_the_chat_key_is_set(_auth_db, monkeypatch, caplog):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    _boot()
    assert "ANTHROPIC_API_KEY not set" in caplog.text


@pytest.mark.parametrize("name", ["_speech_boot_sweep", "_chatbot_startup_check"])
def test_a_failing_step_does_not_stop_the_start(_auth_db, monkeypatch, caplog, name):
    ran = []

    def _broken():
        ran.append(name)
        raise RuntimeError("broken step")

    monkeypatch.setattr(main, name, _broken)
    _boot()
    assert ran == [name]
    assert [r for r in caplog.records if r.levelno == logging.ERROR and r.exc_info]


def test_a_sweep_that_cannot_start_does_not_stop_the_start(
    _auth_db, speech_env, monkeypatch, caplog
):
    def _no_thread():
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(ls, "start_boot_sweep", _no_thread)
    monkeypatch.setattr(hs, "transport_from_env", lambda: None)
    _boot()
    assert "can't start new thread" in caplog.text


def test_the_sweep_leaves_a_session_this_server_opened(transport, tmp_path):  # noqa: F811
    """The sweep runs while the server already answers, so a session can be
    opened before it reaches that thread."""
    tid, gen = _thread()
    _, sid, _ = _start(tid, gen)
    assert ls.sweep_at_boot([tmp_path / PROJECT]) == 0
    ls.wait_for_closes()
    assert _thread_json(tid)["speech"]["state"] == "open"
    assert transport.closed == []


def test_the_sweep_leaves_a_session_whose_room_is_still_opening(
    transport,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    opening, go_on = threading.Event(), threading.Event()
    real = transport.open_session

    def _slow(**kwargs):
        opening.set()
        assert go_on.wait(20)
        return real(**kwargs)

    monkeypatch.setattr(transport, "open_session", _slow)
    tid, gen = _thread()
    result: list = []
    starter = threading.Thread(target=lambda: result.append(_start(tid, gen)))
    starter.start()
    try:
        assert opening.wait(20)
        assert ls.sweep_at_boot([tmp_path / PROJECT]) == 0
    finally:
        go_on.set()
        starter.join(20)
    assert result and _thread_json(tid)["speech"]["state"] == "open"


def test_a_closed_session_is_no_longer_this_servers(transport):  # noqa: F811
    tid, gen = _thread()
    _, sid, _ = _start(tid, gen)
    assert ls._OWN_SESSIONS == {sid}
    with dc._LOCK:
        path, thread = dc._read(tid)
        assert ls.close_in(thread, "error")
        dc._save(path, thread)
    assert ls._OWN_SESSIONS == set()
