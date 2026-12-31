"""Study-harness 40 (owner SH40-FREQ-1): the shipped microgrid templates at
the island frequency check, at their own island hours, with the island
sidecar's retuned grid-forming battery settings (2 % droop, τ_f 0.3 s; they
were 4 % and 0.1 s). ``mg.island.frequency`` stays a ``warn`` rule meanwhile.

Measured on this plan (2026-11-13), the campus run up to I6 at the Guided
default ranking:

- ``eh_microgrid``: 10 island hours, none failing, no bridge hour failing
  (before: hours 68, 141 and 165 failed E2 and E3 on the 2 Hz/s transition
  RoCoF);
- ``eh_microgrid_staged``: 35 island hours, none failing (before: 15, on E2,
  E3 and E5). Its bridge check failed at 24 hours on I4's AC-loss step.

SH40-BRIDGE-2 (2026-11-14): both templates' subsea tie is open (p_max_pu 0),
so the solve imports nothing and there is no islanding step. The check reads
the run's own tie state (``campus_pcc.csv`` ``tie_open``): on every island
hour of both templates E1 and the bridge read "not applicable: tie open",
none failing, and the summary says they were not evaluated.

OFFGRID-DIESEL-1 (2026-12-22): a diesel that stands still no longer counts,
which the passes above rested on, and since E3-09 every island hour is judged,
not the critical ones only. 70 of 168 hours then failed in ``eh_microgrid`` and
36 of 504 in ``eh_microgrid_staged``. Since MG-REPAIR-1 (2026-12-23) both plans
hold their own events, the island's losses and 60 s of each battery's rating
(E3-10), the staged one with 1.5 % droop and τ_f 0.316 s, and no hour fails.
"""

from __future__ import annotations

import json

import pandas as pd
import pytest
from fastapi import HTTPException

from gridspine.static.frequency import ENERGY_NOT_A_CUT, failed
from services import campus_electrical_service as ce
from services import campus_island_tuning as cit
from services import project_registry
from tests.test_campus_island_cuts_e2e import user_and_db  # noqa: F401
from tests.test_eh_staged_hubs import H, T, _solve
from tests.test_microgrid_gfm_demo import _before_the_repair, _frequency_check, _project

MICROGRIDS = ("eh_microgrid", "eh_microgrid_staged")
#: ``(droop %, tau_f s)`` of each template's grid-forming batteries (owner, MG-REPAIR-1).
SETTINGS = {"eh_microgrid": (2.0, 0.3), "eh_microgrid_staged": (1.5, 0.316)}


@pytest.mark.parametrize("tid", MICROGRIDS)
def test_every_grid_forming_battery_ships_the_retuned_settings(tid):
    units = T.ISLAND_CONFIG[tid]["units"]
    gfm = {name: u for name, u in units.items() if u.get("control") == "gfm_droop"}
    assert gfm and all(u["kind"] == "bess" for u in gfm.values())
    for u in gfm.values():
        assert u["droop_pct"] == {"value": SETTINGS[tid][0], "source": "assumed"}
        assert u["tau_f_s"] == {"value": SETTINGS[tid][1], "source": "assumed"}


@pytest.mark.parametrize("tid", MICROGRIDS)
def test_the_plan_holds_the_losses_and_a_minute_in_each_battery(tid):
    assert T.solver_config(tid)["island_constraints"] is True
    req = T.ISLAND_CONFIG[tid]["requirements"]
    assert req["island_loss_mw"] == {"value": 0.025, "source": "assumed"}
    assert req["battery_reserve_s"] == {"value": 60.0, "source": "assumed"}


def test_the_single_year_ledger_states_the_shipped_battery_settings():
    """``eh_templates`` cannot import the staged module's constants (it is
    registered into by it), so its ledger text is pinned to them here."""
    row = next(
        r
        for r in T.TEMPLATE_META["eh_microgrid"]["ledger"]
        if r["item"] == "island unit data"
    )
    assert (
        f"batteries droop {H.MG_GFM_DROOP_PCT:g} %, tau_f {H.MG_GFM_TAU_F_S:g} s"
        in row["value"]
    )


@pytest.mark.parametrize("tid", MICROGRIDS)
def test_the_shipped_sidecar_file_is_the_built_one(tid):
    from pathlib import Path

    shipped = Path(T.__file__).parent / tid / T.ISLAND_FILE
    assert json.loads(shipped.read_text()) == json.loads(
        json.dumps(T.island_config(tid))
    )


def _shipped_meta_ids():
    from pathlib import Path

    root = Path(T.__file__).parent
    return sorted(t for t in T.TEMPLATE_META if (root / t / T.META_FILE).is_file())


@pytest.mark.parametrize("tid", _shipped_meta_ids())
def test_the_shipped_metadata_file_is_the_built_one(tid):
    """A ledger edit reaches new projects only through the shipped file
    (``from_template`` copies it), so it must be regenerated with the code."""
    from pathlib import Path

    shipped = Path(T.__file__).parent / tid / T.META_FILE
    assert json.loads(shipped.read_text()) == json.loads(
        json.dumps(T.template_meta(tid))
    )


@pytest.mark.live_solve
@pytest.mark.slow
@pytest.mark.parametrize("tid", MICROGRIDS)
def test_the_template_passes_its_island_frequency_check_at_every_hour(
    tid,
    user_and_db,  # noqa: F811
    reset_backend,
    monkeypatch,
    tmp_path,
):
    n, _cfg, _state = _solve(tid, monkeypatch, tmp_path)
    db, user = user_and_db
    row = project_registry.create_root(db, user, f"SH 40 {tid}")
    d = project_registry.ensure_project_dir(row)
    n.export_to_netcdf(str(d / "network.nc"))
    T.write_sidecars(d, tid)
    ce.draft(row)
    run = _frequency_check(row)
    summary = json.loads((run / "campus_freq_summary.json").read_text())
    assert summary["island_hours"]  # the check judged some hours
    events = pd.read_csv(run / "campus_freq_events.csv")
    failing = events[events["ok"].map(failed) & events["i_max_pu"].isna()]
    assert failing[["event", "period", "hour"]].values.tolist() == []
    assert summary["failing_hours"] == []
    # the check found no larger losses and no longer time than the plan holds
    assert summary["plan_reserve"]["seconds"] == 60.0
    assert summary["reserve_short"] == []
    assert summary["planned_infeasible_hours"] == []
    # SH40-BRIDGE-2: the subsea tie is open (p_max_pu 0), so there is no
    # islanding step: E1 and the bridge are not judged, never failing.
    assert summary["bridge_failing_hours"] == []
    assert summary["hours_judged"] == summary["hours_total"] == len(n.snapshots)
    assert len(summary["tie_open_hours"]) == summary["hours_total"]
    assert summary["e1_bridge_note"] == "not evaluated (tie open in every hour)"


@pytest.mark.live_solve
@pytest.mark.slow
def test_a_microgrid_that_lacks_stored_energy_is_told_so(
    user_and_db,  # noqa: F811
    reset_backend,
    monkeypatch,
    tmp_path,
):
    """
    No setting helps a battery that runs empty or full, so none is offered, and the answer names it (E3-02). The plan holds
    the battery's rating for 20 s (E3-10), so it lasts that long; these events need longer. The template itself
    holds 60 s since MG-REPAIR-1, so the plan is made with the settings it had before.
    """
    _before_the_repair(monkeypatch, 2.0, 0.3)
    row, _ = _project(user_and_db, monkeypatch, tmp_path)
    cit.recommend(_frequency_check(row), max_sims=cit.MAX_SIMS)
    rec = cit.get_settings(row)["recommendation"]
    assert rec["status"] == "not_achievable", rec["notes"]
    short = [c for c in rec["capacity"] if ENERGY_NOT_A_CUT in c["note"]]
    # empty after a loss of power, full after a loss of load: the plan's free choice of hours says which comes up
    assert any(
        f"runs {how} after 20 s" in c["note"]
        for c in short
        for how in ("empty", "full")
    )
    assert not any(" is empty" in c["note"] for c in short)
    assert all(c["delta"] is None and not c["feasible"] for c in short)
    with pytest.raises(HTTPException) as exc:
        cit.apply_settings(row)
    assert exc.value.status_code == 422
