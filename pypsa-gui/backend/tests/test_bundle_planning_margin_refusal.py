"""DC 20 follow-up (b), GK A (61) B2: the bundle's planning stage names the reserve margin's own
refusal, never blames the RAM firm floor for a network whose activity the margin cannot read."""

from __future__ import annotations

import threading
import types

import pytest

from services.adequacy import frontier
from services.solver import adequacy as SA
from services.study_chain import bundle_chain as BC


def _run(monkeypatch, peaks_error: Exception):
    def peaks(n, cfg):
        raise peaks_error

    monkeypatch.setattr(frontier, "prm_peaks", peaks)
    monkeypatch.setattr(BC, "_limits", lambda r, stage: {})
    monkeypatch.setattr(BC, "_fork_network", lambda r, **kw: (object(), None))
    monkeypatch.setattr(BC, "_solves_the_basis", lambda r, cfg, judged: None)
    monkeypatch.setattr(BC, "_ram_rows", lambda r: ([{"key": "firm_cover_mw"}], None))
    r = BC.StageRun(
        fork_dir="",
        fork_name="f",
        run_id="r",
        ctx=types.SimpleNamespace(solver_state={}),
        network_fingerprint="",
        ledger_keys=[],
        overrides={},
        stop_event=threading.Event(),
        solve=lambda *a, **k: None,
    )
    with pytest.raises(BC.StepRefused) as err:
        BC._run_planning(r)
    return str(err.value)


def test_a_mask_the_margin_cannot_read_is_refused_in_the_margins_words(monkeypatch):
    msg = "reserve margin: cannot read which links are active in period 2030: stub"
    assert _run(monkeypatch, SA.ReserveMarginError(msg)) == msg


def test_any_other_value_error_still_names_the_ram_floor(monkeypatch):
    assert (
        _run(monkeypatch, ValueError("no peak"))
        == "the RAM firm floor cannot be held: no peak"
    )
