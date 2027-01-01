# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E3-03, E3-04, E3-08: an event is judged on its settled frequency and on
what its UPSs were asked for. Every number below is worked by hand.
"""

import dataclasses
import json
import math
import types

import numpy as np
import pandas as pd
import pytest

from gridspine.drivers import campus_study as D
from gridspine.static import frequency as F
from tests.gridspine.test_open_tie_running import driver_run, rows_, spec_

LIMITS = {
    "transition": {"rocof_hz_per_s": 4.0, "f_min_hz": 47.5, "f_max_hz": 52.0},
    "steady_island": {"f_min_hz": 49.0, "f_max_hz": 51.0, "qss_band_hz": 1.0},
}


def genset(p0=5.0, p_n=10.0):
    return F.Unit(
        "G",
        "genset",
        p0,
        p_n,
        p_n / 0.8,
        0.0,
        p_n,
        r=0.04,
        h=1.5,
        t_g=0.3,
        step_mw=p_n,
        ramp_mw_per_s=p_n,
    )


def battery(p0=0.0, p_n=10.0):
    """10 MW at 4 % droop: 10 / (0.04 · 50) = 5 MW/Hz."""
    return F.Unit(
        "B",
        "gfm_droop",
        p0,
        p_n,
        p_n,
        -p_n,
        p_n,
        r=0.04,
        tau_f=0.02,
        i_max_mw=1.2 * p_n,
    )


def ups(it=11.0, rating=20.0, walk_in=15.0, e=10.0):
    return F.Unit(
        "U",
        "ups",
        0.0,
        rating,
        rating,
        ups={
            "it_mw": it,
            "walk_in_s": walk_in,
            "f_window_hz": 3.0,
            "transfers": True,
            "e_mwh": e,
        },
    )


def opening(units, dp, t_end=20.0, dt=1e-3):
    return F.settled_run(
        units, lambda t, h: F.e1_islanding(units, dp, t_end=t, dt=h), t_end, dt
    )


def row(units, dp, **kw):
    return F._event_row({}, "E1", dp, opening(units, dp, **kw), LIMITS, 500.0, [], F.F0)


# ── E3-04: the settled frequency ───────────────────────────────────────────


@pytest.mark.parametrize("walk_in", [15.0, 60.0, 200.0])
def test_the_event_settles_with_the_whole_ups_load_back(walk_in):
    """
    12 MW lost: the genset stops at 10 MW (5 more), the battery gives the
    other 7 MW at 5 MW/Hz, so 1.40 Hz below 50 Hz, however slow the walk-in.
    """
    r = row([genset(), battery(), ups(walk_in=walk_in)], 12.0)
    assert r["df_qss_hz"] == pytest.approx(-1.40, abs=0.005)
    assert r["ok"] is False and r["binding"].startswith("steady island")


def test_a_run_of_20_s_alone_still_missed_4_mw_of_the_load():
    """The shipped horizon: 20 of 60 s walked in, so 7.33 MW are still on the UPS and the island looks 0.47 Hz low."""
    short = F.e1_islanding([genset(), battery(), ups(walk_in=60.0)], 12.0, t_end=20.0)
    assert short.df[-1] > -0.6 and not F._settled(short, [])


def test_an_event_with_a_steady_frequency_still_waits_for_the_ups_load():
    """A load that comes back too slowly to move the frequency: the run is not at its end."""
    units = [genset(), battery(), ups(it=1.0)]
    tr = F.simulate(units, F.step(0.0), t_end=5.0, dt=1e-3, f0=F.F0)
    assert F._steady_tail(tr, tol=F.EVENT_STEADY_HZ_PER_S) and F._settled(tr, units)
    tr.ups["U"].t_online_s = None
    assert not F._settled(tr, units)


def test_an_event_that_settles_at_once_keeps_its_first_run():
    seen = []
    units = [genset(), battery()]
    F.settled_run(
        units,
        lambda t, h: (
            seen.append((t, h)) or F.simulate(units, F.step(1.0), t_end=t, dt=h)
        ),
    )
    assert seen == [(20.0, 1e-3)]


def test_the_run_doubles_on_a_5_ms_step_until_it_settles():
    seen = []
    units = [genset(), battery(), ups(walk_in=60.0)]
    F.settled_run(
        units,
        lambda t, h: seen.append((t, h)) or F.e1_islanding(units, 12.0, t_end=t, dt=h),
    )
    assert seen == [(20.0, 1e-3), (40.0, 5e-3), (80.0, 5e-3)]


def test_a_genset_still_to_join_is_waited_for():
    cold = F.dataclasses.replace(genset(p0=0.0), name="C", join_s=50.0)
    assert opening([battery(), cold], 2.0).t[-1] == 80.0


def test_a_genset_that_joins_after_the_longest_run_is_named_and_the_event_keeps_its_verdict():
    cold = F.dataclasses.replace(genset(p0=0.0), name="C", join_s=700.0)
    r = row([battery(), cold], 2.0, t_end=300.0)
    assert r["ok"] is True
    assert (
        r["note"]
        == "judged for the first 300 s: C joins after 700 s, which was not simulated"
    )
    assert row([battery(), genset()], 2.0)["note"] == ""


def test_an_event_that_never_settles_is_not_checked_and_stops_at_600_s():
    """1,000 s to walk 2 MW back: the load is not back at 600 s, and nothing is broken by then."""
    r = row([genset(), battery(), ups(it=2.0, walk_in=1000.0)], 2.0)
    assert r["ok"] is None and not F.failed(r["ok"]) and not F.passed(r["ok"])
    assert r["binding"] == "not checked: UPS U: its IT load is not back after 600 s"


def test_a_frequency_that_still_moves_at_the_end_is_not_checked():
    trace = F.simulate([genset(), battery()], F.step(1.0))
    trace.settled = False
    r = F._event_row({}, "E2", 1.0, trace, LIMITS, 500.0, [], F.F0)
    assert (r["ok"], r["binding"]) == (
        None,
        "not checked: the frequency is not steady after 20 s",
    )


def test_a_broken_limit_fails_whether_the_event_settled_or_not():
    trace = F.simulate([battery()], F.step(8.0))  # 8 / 5 = 1.6 Hz against 1 Hz
    trace.settled = False
    assert F._event_row({}, "E2", 8.0, trace, LIMITS, 500.0, [], F.F0)["ok"] is False


# ── E3-03: a UPS carries its rating at most ────────────────────────────────


def test_a_ups_gives_its_rating_at_most_when_the_grid_opens():
    """20 MW of import lost, 20 MW of IT load on an 8 MW UPS: 12 MW stay on the island."""
    units = [battery(p_n=40.0), ups(it=20.0, rating=8.0, walk_in=1e4)]
    assert F.e1_islanding(units, 20.0, t_end=5.0).dp["B"][-1] == pytest.approx(
        12.0, abs=0.05
    )


@pytest.mark.parametrize(
    "rating, ok", [(8.0, False), (19.0, False), (20.0, True), (25.0, True)]
)
def test_a_ups_rated_below_its_load_fails_the_opening_by_name(rating, ok):
    r = row([battery(p_n=100.0), ups(it=20.0, rating=rating)], 20.0)
    assert r["ok"] is ok
    assert (
        ok or r["binding"] == f"UPS U: rated {rating:g} MW, below its IT load of 20 MW"
    )


@pytest.mark.parametrize("rating, ok", [(8.0, False), (20.0, True)])
def test_the_bridge_needs_the_rating_and_not_the_energy_alone(rating, ok):
    """10 MWh at 20 MW last 1,800 s, well over 600 s: on 8 MW the load is not carried at all."""
    res = F.e4_ups_bridged(
        [genset(p0=0.0)], [2.0], [("U", 20.0, 10.0, rating)], bridge_s=600.0
    )
    (b,) = res.bridge
    assert (b.autonomy_s, b.ok, b.rating_mw) == (1800.0, ok, rating)


def test_a_ups_that_stays_on_line_is_not_asked_for_its_rating():
    u = ups(it=20.0, rating=8.0)
    u.ups["transfers"] = False
    assert row([genset(), battery(), u], 1.0)["ok"] is True


# ── E3-08: a UPS that runs out ─────────────────────────────────────────────


@pytest.mark.parametrize("e, ok", [(0.0229, False), (0.0231, True)])
def test_a_ups_that_runs_out_of_energy_fails_the_event(e, ok):
    """11 MW walked back over 15 s: 11 · 15 / 2 = 82.5 MWs = 0.0229 MWh (and a step or two)."""
    r = row([battery(p_n=100.0), ups(e=e)], 11.0)
    assert r["ok"] is ok
    assert ok or r["binding"].startswith(
        "UPS U: its battery runs out (0.0229 MWh needed"
    )


def test_a_ups_whose_energy_is_not_known_is_not_checked():
    r = row([battery(p_n=100.0), ups(e=math.nan)], 11.0)
    assert (r["ok"], r["binding"]) == (
        None,
        "not checked: UPS U: its stored energy is not known",
    )


def test_a_broken_limit_and_a_failing_ups_are_both_named():
    r = row([genset(), battery(), ups(e=0.001)], 12.0)
    assert (
        r["binding"].startswith("steady island")
        and "; UPS U: its battery runs out" in r["binding"]
    )


def test_a_lost_island_says_only_that():
    r = row([ups(e=0.001)], 12.0)
    assert r["ok"] is False and "UPS" not in r["binding"]


# ── the whole study: the hours lists and the cuts ──────────────────────────


@pytest.mark.parametrize("lost", [{"collapse": 0.5}, {"trip": (0.5, "x")}])
def test_nothing_is_left_to_happen_after_the_island_is_lost(lost):
    """An undersized UPS still on its battery: not settled, a failure and an open question, unless the island is lost."""
    units = [genset(), battery(), ups(rating=5.0)]
    tr = F.simulate(units, F.step(11.0), t_end=1.0, dt=1e-3, f0=F.F0)
    tr = dataclasses.replace(tr, collapse=None, trip=None)
    tr.ups["U"].energy_mwh, tr.ups["U"].t_online_s = 0.01, None
    assert not F._settled(tr, units) and all(F.ups_findings(tr))
    gone = dataclasses.replace(tr, **lost)
    assert F._settled(gone, units) and F.ups_findings(gone) == ([], [])


def test_the_study_and_its_summary_name_the_ups_and_the_hours_not_checked(
    tmp_path, monkeypatch
):
    run = driver_run(tmp_path / "run", spec_(), rows_())
    real = F.e2_load_step

    def never_steady(units, mw, **kw):
        tr = real(units, mw, **kw)
        tr.df = tr.df + 0.01 * np.sin(tr.t)  # swings for ever, inside every limit
        return tr

    monkeypatch.setattr(F, "EVENT_T_MAX", 40.0)
    monkeypatch.setattr(F, "e2_load_step", never_steady)
    D.island_frequency_campus(run)
    summary = json.loads((run / D.FREQ_SUMMARY_JSON).read_text())
    e2 = pd.read_csv(run / D.FREQ_EVENTS_CSV).query("event == 'E2'")
    assert (
        e2["ok"].isna().any()
        and e2["binding"]
        .str.startswith("not checked: the frequency is not steady after 40 s")
        .any()
    )
    left = {(int(p), int(h)) for p, h in zip(e2["period"], e2["hour"])}
    # the UPS fails these hours anyway; no hour of them is a pass
    named = {(p, h) for p, h, _ in summary["not_judged_hours"]}
    assert left and left <= named | {tuple(h) for h in summary["failing_hours"]}


def test_an_event_not_judged_to_its_end_leaves_its_hour_not_judged_with_the_reason():
    why = f"{F.NOT_CHECKED}: the frequency is not steady after 600 s"
    row = dict.fromkeys(F.EVENT_COLUMNS) | {
        "period": 2030,
        "hour": 0,
        "scenario": "seamless",
        "event": "E2",
        "binding": why,
    }
    none = pd.DataFrame()
    study = types.SimpleNamespace(
        events=pd.DataFrame([row]), bridge=none, ups=none, planned=none, losses=none
    )
    fails, open_ = F.hour_verdicts(study, {(2030, 0)}, ["seamless"], set())
    assert not any(fails.values()) and open_ == {(2030, 0): f"E2 {why}"}


def test_a_ups_failure_gets_a_row_that_says_no_cut_fixes_it(monkeypatch):
    units = [battery(p_n=100.0), ups(e=0.001)]
    monkeypatch.setattr(
        F,
        "_event_run",
        lambda *a: (units, lambda us, t: opening(us, 11.0, t_end=t), (1e-3, 20.0)),
    )
    r = row(units, 11.0)
    c = dict.fromkeys(("hourly", "ih", "iu", "ctx"), None) | {
        "campus": types.SimpleNamespace(branch_years={}),
        "f0": F.F0,
        "limits": LIMITS,
        "window": 500.0,
        "eq": [],
        "study": (1e-3, 20.0),
        "sweep_run": (5e-3, 10.0),
        "tie_open": frozenset(),
    }
    (cut,) = F._event_cuts(c, {**r, "period": 2030, "hour": 5, "scenario": "seamless"})
    assert (cut["outcome"], cut["feasible"], cut["required"]) == (
        "not_fixable",
        False,
        math.inf,
    )
    assert cut["binding"] == r["binding"] and cut["binding"].startswith(
        "UPS U: its battery runs out"
    )


# ── a limit with two values beside what the event itself leaves open ───────

TWO = F.two_values({"frequency_limits.transition.rocof_hz_per_s": (2.0, 1.0)})
MARKED = {
    **LIMITS,
    F.TWO_VALUES: {("transition", "rocof_hz_per_s"): t for t in TWO.values()},
}
SAID = str(next(iter(TWO.values())))


def test_an_open_ups_and_a_limit_with_two_values_are_both_said():
    trace = opening([battery(p_n=100.0), ups(e=math.nan)], 11.0)
    r = F._event_row({}, "E1", 11.0, trace, MARKED, 500.0, [], F.F0)
    assert r["ok"] is None
    assert r["binding"] == f"not checked: UPS U: its stored energy is not known; {SAID}"


def test_a_ups_that_fails_leaves_the_limit_with_two_values_out_of_its_reason():
    trace = opening([battery(p_n=100.0), ups(e=0.0229)], 11.0)
    r = F._event_row({}, "E1", 11.0, trace, MARKED, 500.0, [], F.F0)
    assert r["ok"] is False and r["binding"].startswith("UPS U: its battery runs out")
    assert F.NOT_JUDGED not in r["binding"]
