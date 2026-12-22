"""The page reads that wait for the lock never answer from a replaced network,
and read what they pair with it after the wait (PR 3072 reviews)."""

from __future__ import annotations

import threading
import time

import pypsa
import pytest

from services import study_chain
from services.pypsa_service import PyPSAService
from tests import test_viewer_role_gate as gate
from tests.test_viewer_role_gate import as_user, baseline, world  # noqa: F401


def _get(client, name):
    return client.get(f"/api/projects/{name}/study-chain/assumptions")


def _while_the_lock_is_held(client, name, monkeypatch, change):
    """GET the assumptions while another thread holds the lock, makes
    ``change(ctx)`` and lets go; the response."""
    seen = []
    real = study_chain._resident
    monkeypatch.setattr(
        study_chain, "_resident", lambda *a: seen.append(real(*a)) or seen[-1]
    )
    assert _get(client, name).status_code == 200
    ctx = seen[-1]
    held = threading.Event()
    failed = []

    def writer():
        with ctx.mutation_lock:
            held.set()
            time.sleep(0.2)
            try:
                change(ctx)
            except BaseException as exc:  # a thread's own failure is otherwise silent
                failed.append(exc)

    t = threading.Thread(target=writer)
    t.start()
    held.wait()
    try:
        return _get(client, name)
    finally:
        t.join()
        assert not failed, failed


@pytest.mark.parametrize("how", ["set_network", "reset_network"])
def test_a_network_replaced_during_the_wait_is_never_answered_from(
    client, api_project, monkeypatch, how
):
    name = api_project(f"wait_replaced_{how}")

    def change(ctx):
        PyPSAService._set_scoped(ctx)
        if how == "set_network":
            PyPSAService.set_network(pypsa.Network())
        else:
            PyPSAService.reset_network(carry="same")
        # Undo leaves the slot on the old context until it re-keys, later.
        assert PyPSAService.get_request_context() is not ctx

    r = _while_the_lock_is_held(client, name, monkeypatch, change)
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error_kind"] == "network_busy"


def test_settings_changed_during_the_wait_are_the_ones_read(
    client, api_project, monkeypatch
):
    from services import reliability_goal
    from services.adequacy import run_assumptions as ra

    name = api_project("wait_settings")
    setting = ["old"]
    monkeypatch.setattr(reliability_goal, "stored_config", lambda d: setting[0])
    read_with = []
    monkeypatch.setattr(
        ra, "run_assumptions", lambda n, cfg, t: read_with.append(cfg) or []
    )
    monkeypatch.setattr(
        "services.flow_service._connection", lambda n, cfg, t: (None, [])
    )
    r = _while_the_lock_is_held(
        client, name, monkeypatch, lambda ctx: setting.__setitem__(0, "new")
    )
    assert r.status_code == 200, r.text
    assert read_with[-1] == "new"
