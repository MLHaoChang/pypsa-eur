# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""template-e2e 12 (GK B note on #1645): the EH study's ``network_revision``
and its private copy are taken in one hold of the project mutation lock, so
an edit cannot land between them (in the copy, but not in the revision)."""

from __future__ import annotations

import logging
import threading

import pytest

from services import dirty_state
from services.adequacy import eh_study as S
from services.adequacy import eh_study_runner as R
from tests.test_eh_study_edited_since import _edit_bus, _first_bus
from tests.test_eh_study_import_cap import _Via
from tests.test_eh_study_record_survives_reactivation import (
    STUDY_URL,
    hub_project,
    poll,
)


@pytest.fixture
def make(request, install_network):
    return lambda via, n: _Via(via, request, install_network, n)


STAGES = {
    "archetype": "weak_flexible",
    "stages": ["apply_pack", "ens_solve", "assemble"],
}


def test_an_edit_between_revision_and_copy_cannot_split_them(
    client, install_network, monkeypatch, session_state
):
    hub_project(client, install_network, "revision-one-hold")
    bus = _first_bus(client)
    x0 = float(bus.get("x") or 0.0)
    seen: dict = {"fired": False}

    # `run_eh_study` validates its stages on the study's thread after the
    # worker's early lock hold and before the hold that copies the network:
    # an edit made here is the edit that used to fall between the revision
    # (taken in the early hold) and the copy.
    real_validate = S.validate_stages

    def validate_then_edit(stages):
        if threading.current_thread().name == "adequacy-eh-study" and not seen["fired"]:
            seen["fired"] = True
            done = threading.Event()

            def _edit():
                _edit_bus(client, dx=1.0)
                done.set()

            threading.Thread(target=_edit, daemon=True).start()
            seen["edit_done"] = done.wait(10)
        return real_validate(stages)

    monkeypatch.setattr(S, "validate_stages", validate_then_edit)

    real_recorder = R._assumptions_recorder

    def recorder(*a, **kw):
        inner = real_recorder(*a, **kw)

        def on_copy(network):
            seen["copy_x"] = float(network.buses.at[bus["name"], "x"])
            return inner(network)

        return on_copy

    monkeypatch.setattr(R, "_assumptions_recorder", recorder)

    r = client.post(STUDY_URL, json=STAGES)
    assert r.status_code == 200, r.text
    rec = poll(client)
    t = (session_state(client).get("eh_study") or {}).get("thread")
    if t is not None:
        t.join(30)

    assert rec["status"] == "done", rec
    assert seen["fired"] and seen.get("edit_done") and "copy_x" in seen, seen
    # The edit succeeded and is in the live network (GK B C3), so "the copy
    # has it" below is the edit's doing, not a failed edit.
    live = {b["name"]: b for b in client.get("/api/network/buses").json()}
    assert float(live[bus["name"]].get("x") or 0.0) == x0 + 1.0, live[bus["name"]]
    copy_has_edit = seen["copy_x"] != x0
    assert copy_has_edit, seen  # nothing held the lock: the copy has it
    # One hold: an edit in the copy is in the revision too, so the result
    # does not read "edited since" (it read True when the holds were split).
    assert rec["edited_since_study"] is False, (rec, seen)


@pytest.mark.parametrize("via", ["route"])
def test_a_cap_made_stale_just_before_the_copy_hold_fails_in_that_hold(
    make, via, monkeypatch, caplog
):
    """GK B C4: the connection limit passes the worker's early check, then
    changes just before the hold that copies the network. The check in that
    hold (``take_revision``) fails the study with the existing sentence, and
    the store holds no study output."""
    from services.pypsa_service import PyPSAService
    from tests.test_eh_study_import_cap import _EditOnEntry, _imports, _network

    n = _network(45.0)
    s = make(via, n)

    def edit():
        n.links.loc[_imports(n), "p_nom"] = 60.0

    class _EditOnSecondEntry(_EditOnEntry):
        def __enter__(self):
            # Only the study thread's holds count: 1 is the early check,
            # 2 the copy's hold.
            if threading.current_thread().name == "adequacy-eh-study":
                self.entries += 1
                if self.entries == 2:
                    edit()
            return self._lock.__enter__()

    proxy = _EditOnSecondEntry(PyPSAService.get_lock(), edit)
    monkeypatch.setattr(PyPSAService, "get_lock", staticmethod(lambda: proxy))
    # Seed the very store `run_eh_study` is handed (the study context's
    # solver_state), just before it runs.
    sentinel = object()
    stores: list = []
    real_run = S.run_eh_study

    def run_seeded(*a, **kw):
        # `store` is a proxy onto the active context; take that context's
        # own dict here, on the study's thread, so the test reads the same one.
        own = PyPSAService.get_active_context().solver_state
        own[S.SIBLING_STORE_KEYS[0]] = sentinel
        assert kw["store"].get(S.SIBLING_STORE_KEYS[0]) is sentinel
        stores.append(own)
        return real_run(*a, **kw)

    monkeypatch.setattr(S, "run_eh_study", run_seeded)
    with caplog.at_level(logging.ERROR):
        assert s.start() is None
    rec = s.record()
    assert proxy.entries == 2, proxy.entries
    assert rec["status"] == "failed", rec
    assert rec["error"] == R._stale_import_cap(45.0, "weak_flexible", n)
    assert rec.get("report") is None
    assert len(stores) == 1
    try:
        # The study had started, so it cleared the earlier results as any
        # study does when it starts (P31 S-1); nothing new was written.
        assert S.SIBLING_STORE_KEYS[0] not in stores[0]
        assert S.report_mod.EH_REPORT_STORE_KEY not in stores[0]
    finally:
        stores[0].pop(S.SIBLING_STORE_KEYS[0], None)
    # A stale cap is a refusal, not a crash: no worker traceback is logged.
    assert not [r for r in caplog.records if "eh_study worker failed" in r.getMessage()]


class _EditAfterCopyHold:
    """The project lock, with a bus edit landing the moment the study's
    thread leaves its second hold (the copy's): the revision must already be
    taken by then, so the edit reads as made after the study."""

    def __init__(self, lock, edit):
        self._lock, self._edit, self.study_entries, self.fired = lock, edit, 0, False

    def acquire(self, *a, **kw):
        return self._lock.acquire(*a, **kw)

    def release(self):
        self._lock.release()

    def __enter__(self):
        if threading.current_thread().name == "adequacy-eh-study":
            self.study_entries += 1
        return self._lock.__enter__()

    def __exit__(self, *exc):
        out = self._lock.__exit__(*exc)
        if (
            threading.current_thread().name == "adequacy-eh-study"
            and self.study_entries == 2
            and not self.fired
        ):
            self.fired = True
            self._edit()
        return out


def test_an_edit_right_after_the_copy_hold_reads_edited_since(
    client, install_network, monkeypatch, session_state
):
    from services.pypsa_service import PyPSAService

    hub_project(client, install_network, "revision-after-hold")
    bus = _first_bus(client)
    x0 = float(bus.get("x") or 0.0)
    seen: dict = {}

    real_recorder = R._assumptions_recorder

    def recorder(*a, **kw):
        inner = real_recorder(*a, **kw)

        def on_copy(network):
            seen["copy_x"] = float(network.buses.at[bus["name"], "x"])
            return inner(network)

        return on_copy

    monkeypatch.setattr(R, "_assumptions_recorder", recorder)
    proxy = _EditAfterCopyHold(
        PyPSAService.get_lock(), lambda: _edit_bus(client, dx=1.0)
    )
    monkeypatch.setattr(PyPSAService, "get_lock", staticmethod(lambda: proxy))

    r = client.post(STUDY_URL, json=STAGES)
    assert r.status_code == 200, r.text
    rec = poll(client)
    t = (session_state(client).get("eh_study") or {}).get("thread")
    if t is not None:
        t.join(30)

    assert rec["status"] == "done", rec
    assert proxy.fired, proxy.study_entries
    live = {b["name"]: b for b in client.get("/api/network/buses").json()}
    assert float(live[bus["name"]].get("x") or 0.0) == x0 + 1.0
    assert seen["copy_x"] == x0, seen  # the copy was made before the edit
    assert rec["edited_since_study"] is True, rec


@pytest.mark.parametrize("archetype", ["weak_flexible", "strong_grid"])
def test_a_study_that_stops_before_its_copy_keeps_the_early_revision(
    client, install_network, monkeypatch, session_ctx, archetype
):
    """GK B (2): the worker's early capture stays, so a study that fails
    before the copy's hold still carries the revision it started on."""
    hub_project(client, install_network, "revision-early")
    start_rev = session_ctx(client).network_revision
    real_validate = S.validate_stages

    def boom(stages):
        if threading.current_thread().name == "adequacy-eh-study":
            raise RuntimeError("stopped before the copy")
        return real_validate(stages)

    monkeypatch.setattr(S, "validate_stages", boom)
    # weak_flexible has an import cap (the capture in the early check's
    # hold), strong_grid none (`capture(..., lock=lock)`).
    r = client.post(STUDY_URL, json={**STAGES, "archetype": archetype})
    assert r.status_code == 200, r.text
    rec = poll(client)
    assert rec["status"] == "failed", rec
    assert rec["network_revision"] == start_rev, rec


def test_the_copy_hold_captures_from_the_study_context(
    client, install_network, monkeypatch, session_ctx
):
    """GK B (3): both captures read the study's own context, never the
    active one (`capture` with ctx=None)."""
    hub_project(client, install_network, "revision-ctx")
    ctx = session_ctx(client)
    calls: list = []
    real_capture = dirty_state.capture

    def spy(record, c=None, **kw):
        calls.append((c, kw.get("lock") is not None))
        return real_capture(record, c, **kw)

    monkeypatch.setattr(dirty_state, "capture", spy)
    r = client.post(STUDY_URL, json=STAGES)
    assert r.status_code == 200, r.text
    rec = poll(client)
    assert rec["status"] == "done", rec
    assert len(calls) == 2, calls  # the early capture, then the copy's hold
    assert all(c is ctx for c, _ in calls), calls
    assert calls[1][1] is False  # inside the hold: no lock= of its own


@pytest.mark.parametrize("via", ["route"])
def test_a_study_keeps_the_ends_its_network_used(make, via, client, session_state):
    from services.adequacy.assumed_ranges import RECORD_KEY, ends_used
    from tests.test_eh_study_import_cap import _network

    n = _network(45.0)
    n.generators["outage_range"] = "battery"
    s = make(via, n)
    assert s.start(stages=STAGES["stages"]) is None
    kept = session_state(client)["eh_study"][RECORD_KEY]
    assert set(kept) == {"battery", "grid_connection"} and kept == ends_used(n)
