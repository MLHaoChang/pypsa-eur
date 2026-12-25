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

OFFGRID-DIESEL-1 (2026-12-22): a diesel that stands still no longer counts.
The passes above rested on such diesels. Since E3-09 the check judges every
island hour, not the critical ones only, and since E3-02 a battery counts only
with the energy it has stored: 117 results in 70 of 168 hours fail in
``eh_microgrid`` and 830 in 399 of 504 in ``eh_microgrid_staged``, exactly those
in ``FAILS`` (owner's rule MG-TEMPLATE-FAIL-1). The repair, which makes both
templates pass again, is
``.scratch/offgrid-running-diesels/issues/04-microgrid-templates-fail-their-own-frequency-check.md``.
"""

from __future__ import annotations

import json

import pandas as pd
import pytest

from gridspine.static.frequency import failed
from services import campus_electrical_service as ce
from services import project_registry
from tests.test_campus_island_cuts_e2e import user_and_db  # noqa: F401
from tests.test_eh_staged_hubs import H, T, _solve
from tests.test_microgrid_gfm_demo import _frequency_check

MICROGRIDS = ("eh_microgrid", "eh_microgrid_staged")
#: ``{(event, period): hours}`` of every result that fails today; empty once issue 04 is done.
#: Which hours the diesels of ``eh_microgrid`` stand still is a tie: other hours cost
#: the same. A change of costs may move the hours; issue 04 says how to check that.
# fmt: off
FAILS = {
    "eh_microgrid": {
        ("E2", 2030): [1, 5, 6, 7, 14, 17, 40, 43, 45, 69, 71, 74, 75, 78, 80, 81, 90, 91, 92, 93, 94, 95, 102, 103, 104, 110, 113, 136, 149, 150, 151, 161, 162],
        ("E3", 2030): [0, 1, 2, 5, 6, 11, 12, 13, 14, 15, 16, 17, 31, 37, 38, 39, 40, 43, 45, 62, 69, 71, 74, 75, 78, 80, 87, 88, 90, 91, 93, 94, 95, 102, 107, 108, 109, 110, 111, 112, 113, 126, 133, 134, 135, 136, 149, 150, 151, 152, 153, 161, 162],
        ("E5", 2030): [6, 7, 10, 11, 14, 17, 40, 80, 81, 82, 83, 84, 85, 86, 90, 91, 102, 103, 104, 106, 107, 110, 113, 136, 155, 156, 157, 158, 159, 161, 162],
    },
    "eh_microgrid_staged": {
        ("E2", 2027): [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 29, 30, 31, 32, 33, 41, 69, 70, 71, 73, 74, 75, 78, 79, 80, 81, 82, 83, 84, 85, 86, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 115, 116, 117, 118, 119, 125, 126, 127, 128, 129, 138, 144, 145, 147, 148, 149, 150, 151, 152, 153, 154, 155, 163, 164, 165, 166, 167],
        ("E2", 2030): [1, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 28, 29, 30, 31, 32, 33, 34, 41, 42, 55, 63, 71, 72, 73, 74, 75, 76, 77, 79, 80, 81, 82, 83, 84, 85, 87, 88, 91, 92, 93, 94, 95, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 115, 116, 117, 118, 119, 125, 126, 127, 128, 129, 130, 137, 138, 143, 146, 147, 148, 149, 150, 151, 152, 153, 154, 155, 164, 165, 166, 167],
        ("E2", 2035): [1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 27, 28, 29, 30, 31, 32, 33, 34, 41, 42, 47, 55, 63, 64, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 91, 92, 93, 94, 95, 96, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 116, 117, 118, 119, 120, 121, 122, 123, 125, 126, 127, 128, 129, 130, 137, 138, 145, 146, 147, 148, 149, 150, 151, 152, 153, 154, 155, 160, 161, 163, 164, 165, 166, 167],
        ("E3", 2027): [1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 20, 21, 22, 23, 24, 27, 28, 29, 30, 31, 32, 37, 38, 39, 40, 41, 56, 62, 63, 64, 69, 70, 71, 73, 74, 75, 78, 79, 80, 81, 82, 83, 84, 85, 91, 92, 93, 94, 95, 96, 97, 98, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 116, 117, 118, 119, 120, 121, 122, 123, 125, 126, 127, 128, 133, 134, 135, 136, 137, 138, 144, 145, 147, 148, 149, 150, 151, 152, 153, 154, 160, 163, 164, 165, 166, 167],
        ("E3", 2030): [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 38, 39, 40, 41, 42, 55, 62, 63, 64, 71, 72, 73, 74, 76, 77, 78, 79, 80, 81, 82, 83, 84, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 115, 116, 117, 118, 119, 120, 121, 122, 123, 124, 125, 126, 127, 128, 129, 134, 135, 136, 137, 138, 143, 146, 147, 148, 149, 150, 151, 152, 153, 154, 160, 161, 164, 165, 166, 167],
        ("E3", 2035): [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 38, 39, 40, 41, 42, 51, 55, 61, 62, 63, 64, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 89, 93, 94, 95, 96, 97, 98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 114, 116, 117, 118, 119, 120, 121, 122, 123, 124, 125, 126, 127, 128, 129, 135, 136, 137, 138, 145, 146, 147, 148, 149, 150, 151, 152, 153, 154, 156, 160, 161, 165, 166, 167],
        ("E5", 2027): [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 30, 31, 32, 33, 34, 35, 36, 40, 41, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 126, 127, 128, 129, 130, 131, 136, 138, 151, 152, 153, 154, 155, 156, 157, 158, 159],
        ("E5", 2030): [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 61, 63, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 91, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 115, 116, 126, 127, 128, 129, 130, 131, 132, 136, 137, 138, 151, 152, 153, 154, 155, 156, 157, 158, 159, 160],
        ("E5", 2035): [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 55, 58, 60, 61, 62, 63, 64, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 116, 126, 127, 128, 129, 130, 131, 132, 133, 134, 135, 136, 137, 138, 151, 152, 153, 154, 155, 156, 157, 158, 159, 160, 161],
    },
}
# fmt: on


@pytest.mark.parametrize("tid", MICROGRIDS)
def test_every_grid_forming_battery_ships_the_retuned_settings(tid):
    units = T.ISLAND_CONFIG[tid]["units"]
    gfm = {name: u for name, u in units.items() if u.get("control") == "gfm_droop"}
    assert gfm and all(u["kind"] == "bess" for u in gfm.values())
    for u in gfm.values():
        assert u["droop_pct"] == {"value": H.MG_GFM_DROOP_PCT, "source": "assumed"}
        assert u["tau_f_s"] == {"value": H.MG_GFM_TAU_F_S, "source": "assumed"}
    assert (H.MG_GFM_DROOP_PCT, H.MG_GFM_TAU_F_S) == (2.0, 0.3)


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
def test_the_template_fails_the_island_frequency_check_only_where_issue_04_says(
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
    expected = sorted((e, p, h) for (e, p), hours in FAILS[tid].items() for h in hours)
    assert sorted(zip(failing["event"], failing["period"], failing["hour"])) == expected
    assert summary["failing_hours"] == [
        list(x) for x in sorted({(p, h) for _, p, h in expected})
    ]
    assert summary["planned_infeasible_hours"] == []
    # SH40-BRIDGE-2: the subsea tie is open (p_max_pu 0), so there is no
    # islanding step: E1 and the bridge are not judged, never failing.
    assert summary["bridge_failing_hours"] == []
    assert summary["hours_judged"] == summary["hours_total"] == len(n.snapshots)
    assert len(summary["tie_open_hours"]) == summary["hours_total"]
    assert summary["e1_bridge_note"] == "not evaluated (tie open in every hour)"
