# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""template-e2e 12 (GK B note on #1645): the EH study's ``network_revision``
and its private copy are taken in one hold of the project mutation lock, so
an edit cannot land between them (in the copy, but not in the revision)."""

from __future__ import annotations

import threading

from services import dirty_state
from services.adequacy import eh_study as S
from services.adequacy import eh_study_runner as R
from tests.test_eh_study_edited_since import _edit_bus, _first_bus
from tests.test_eh_study_record_survives_reactivation import (
    STUDY_URL,
    hub_project,
    poll,
)

STAGES = {
    "archetype": "weak_flexible",
    "stages": ["apply_pack", "ens_solve", "assemble"],
}


def test_an_edit_between_revision_and_copy_cannot_split_them(
        client, install_network, monkeypatch, session_state):
    hub_project(client, install_network, "revision-one-hold")
    bus = _first_bus(client)
    x0 = float(bus.get("x") or 0.0)
    seen: dict = {"captured": False, "fired": False}

    real_capture = dirty_state.capture

    def capture(record, ctx=None, **kw):
        rev = real_capture(record, ctx, **kw)
        seen["captured"] = True
        return rev

    monkeypatch.setattr(dirty_state, "capture", capture)

    # `run_eh_study` validates its stages after the worker started and before
    # it copies the network: an edit made here, once the revision is taken,
    # is the edit that used to fall between the two lock holds.
    real_validate = S.validate_stages

    def validate_then_edit(stages):
        if seen["captured"] and not seen["fired"]:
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
    rec = poll(client, timeout=60)
    t = (session_state(client).get("eh_study") or {}).get("thread")
    if t is not None:
        t.join(30)

    assert rec["status"] == "done", rec
    assert seen["fired"] and seen.get("edit_done") and "copy_x" in seen, seen
    copy_has_edit = seen["copy_x"] != x0
    assert copy_has_edit, seen  # nothing held the lock: the copy has it
    # One hold: an edit in the copy is in the revision too, so the result
    # does not read "edited since" (it read True when the holds were split).
    assert rec["edited_since_study"] is False, (rec, seen)
