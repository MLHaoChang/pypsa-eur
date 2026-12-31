"""
The island frequency check judges every hour of the plan (E3-09).

The ranking picks the worst hours per criterion, and no criterion looks at the
largest unit trip, the PV that can be lost or a charging battery that trips.
Oracle: the study of one hour on its own.
"""

import dataclasses

import pandas as pd
import pytest

from gridspine.drivers import campus_study as D
from gridspine.schema.island import ISLAND_HOURLY_CSV, ISLAND_UNIT_HOURLY_CSV
from gridspine.static import frequency as F
from gridspine.static.every_hour import alike_hours, judged_every_hour
from tests.gridspine.test_campus_island_frequency_driver import write_run
from tests.gridspine.test_open_tie_running import rows_, several

GOOD = rows_(load=11.0, pv=5.0, gen=5.0, bess=1.0)
#: hour 2, which no criterion picks: one running genset unit, and
UNSEEN = {
    "E2": rows_(load=16.7, pv=0.0, gen=1.2, bess=15.5),
    "E5": rows_(load=21.2, pv=20.0, gen=1.2, bess=0.0),
    "charging battery": rows_(load=2.0, pv=19.2, gen=1.2, bess=-18.4),
}


def run_of(path, hours, blocks=2.0):
    """A run of ``hours`` rows, tie open, of which the ranking picked hour 0."""
    run = write_run(path, several(1.25, blocks=blocks), genset_online=0.0)
    hourly = pd.concat([r.assign(period=2030, hour=h) for h, r in enumerate(hours)])
    hourly[["unit_id", "period", "hour", "p_mw", "status"]].to_csv(
        run / D.HOURLY_CSV, index=False
    )
    pcc = pd.read_csv(run / D.PCC_CSV).assign(tie_open=True)
    pcc.to_csv(run / D.PCC_CSV, index=False)
    return run


def failing(events):
    first = events[events["i_max_pu"].isna()]
    return first[first["ok"].map(F.failed)]


@pytest.mark.parametrize("case", list(UNSEEN))
def test_an_hour_no_criterion_picks_still_fails_the_check(tmp_path, case):
    blocks = 6.0 if case == "E2" else 2.0  # MW, the load that comes back at once
    run = run_of(tmp_path / "run", [GOOD, GOOD, UNSEEN[case]], blocks)
    summary = D.island_frequency_campus(run)
    assert D.island_hours(run) == [(2030, 0)]  # the ranking's choice is unchanged
    # every hour fails the trip of the battery, the island's only grid former;
    # hour 2 alone fails the event of its case as well
    assert summary["failing_hours"] == [[2030, 0], [2030, 1], [2030, 2]]
    assert summary["hours_judged"] == summary["hours_total"] == 3
    rows = failing(pd.read_csv(run / D.FREQ_EVENTS_CSV))
    trips = rows[rows["event"] == "E3"]
    assert set(trips["hour"]) == {0, 1, 2}
    assert set(trips.loc[trips["hour"] < 2, "unit"]) == {"BESS1"}
    assert set(rows.loc[rows["event"] != "E3", "hour"]) == {2}
    if case in ("E2", "E5"):
        assert case in set(rows["event"])


def spy_hours(monkeypatch):
    ran, real = [], F._study_hour
    monkeypatch.setattr(F, "_study_hour", lambda c, h: ran.append(h) or real(c, h))
    return ran


def test_an_hour_a_table_leaves_out_is_named_and_not_counted_as_judged(tmp_path):
    run = run_of(tmp_path / "run", [GOOD, GOOD, GOOD])
    hourly = pd.read_csv(run / D.HOURLY_CSV)
    hourly[hourly["hour"] != 1].to_csv(run / D.HOURLY_CSV, index=False)
    units = pd.read_csv(run / ISLAND_UNIT_HOURLY_CSV)
    units[units["hour"] != 2].to_csv(run / ISLAND_UNIT_HOURLY_CSV, index=False)
    summary = D.island_frequency_campus(run)
    assert (summary["hours_judged"], summary["hours_total"]) == (1, 3)
    assert summary["not_judged_hours"] == [
        [2030, 1, D.NO_CAMPUS_ROW],
        [2030, 2, D.NO_ISLAND_ROW],
    ]


def closed_run(path, hours):
    run = run_of(path, hours)
    pcc = pd.read_csv(run / D.PCC_CSV).assign(tie_open=False)
    pcc.to_csv(run / D.PCC_CSV, index=False)
    units = pd.read_csv(run / ISLAND_UNIT_HOURLY_CSV)
    units = units[units["unit_id"] != "BESS1"]
    # the battery's energy is known, so the opening's is judged
    stored = pd.DataFrame(
        {
            "period": 2030,
            "hour": range(len(hours)),
            "unit_id": "BESS1",
            "soc_start_mwh": 20.0,
            "headroom_up_mw": 50.0,
            "headroom_down_mw": 50.0,
        }
    )
    pd.concat([units, stored]).to_csv(run / ISLAND_UNIT_HOURLY_CSV, index=False)
    return run


def test_a_closed_tie_without_an_island_flow_is_not_judged(tmp_path, monkeypatch):
    real = F._island_start

    def start(campus, rows, *a, **k):
        i4, units = real(campus, rows, *a, **k)
        if rows["p_mw"].min() != -10.5:
            return i4, units
        return dataclasses.replace(i4, viable=False, reason="did not settle"), []

    monkeypatch.setattr(F, "_island_start", start)
    other = rows_(load=10.5, pv=5.0, gen=5.0, bess=0.5)
    s = D.island_frequency_campus(closed_run(tmp_path / "run", [GOOD, other, GOOD]))
    assert s["failing_hours"] == []
    assert (s["hours_judged"], s["hours_total"]) == (2, 3)
    ((period, hour, why),) = s["not_judged_hours"]
    assert (period, hour) == (2030, 1) and why.startswith(F.NOT_VIABLE_CLOSED)
    assert not F.out_of_date(s) and not judged_every_hour(s)


def test_an_hour_that_fails_is_judged_also_where_some_events_have_no_result(tmp_path):
    none = rows_(load=60.0, pv=0.0, gen=0.0, bess=0.0)  # beyond every former
    run = closed_run(tmp_path / "run", [GOOD, none, GOOD])
    s = D.island_frequency_campus(run)
    losses = pd.read_csv(run / D.FREQ_LOSSES_CSV)
    assert list(losses["i4_viable"]) == [True, False, True]  # E2, E3 and E5 not run
    assert s["failing_hours"] == [[2030, 1]] and s["not_judged_hours"] == []
    assert s["hours_judged"] == s["hours_total"] == 3


def test_the_summary_carries_both_rules_and_an_older_one_reads_as_out_of_date(tmp_path):
    s = D.island_frequency_campus(run_of(tmp_path / "run", [GOOD] * 3))
    assert not F.out_of_date(s) and judged_every_hour(s)
    for key in ("running_rule", "hours_rule"):
        assert F.out_of_date({k: v for k, v in s.items() if k != key})


def test_the_reruns_also_run_where_an_event_comes_nearest_to_a_limit(tmp_path):
    run = run_of(tmp_path / "run", [GOOD, GOOD, UNSEEN["E2"]], 6.0)
    D.island_frequency_campus(run)
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    reruns = events[events["i_max_pu"].notna()]
    assert set(reruns["hour"]) == {0, 2}  # hour 0 the ranking's, hour 2 the failing one
    assert not reruns.duplicated(["hour", "event", "i_max_pu"]).any()


def test_the_nearest_rows_are_found_per_limit():
    rows = pd.DataFrame(
        {
            "period": 2030,
            "event": "E2",
            "hour": range(6),
            "i_max_pu": [None] * 5 + [1.2],
            "dp_mw": 1.0,
            "binding": None,
            "worst": [0.0, 0.0, 0.0, 0.0, 0.0, 9.0],
            "rocof_window_hz_per_s": [-0.9, 0.1, 0.1, 0.1, 0.1, 9.0],
            "nadir_hz": [-0.1, -0.5, 0.4, -0.1, -0.1, 9.0],
            "df_qss_hz": [0.0, 0.0, 0.0, -0.3, 0.0, 9.0],
        }
    )
    assert F.worst_events(rows)["hour"].tolist() == [0, 1, 2, 3]
    collapsed = rows.assign(worst=[0.0] * 4 + [float("inf"), 9.0])
    assert F.worst_events(collapsed)["hour"].tolist() == [0, 1, 2, 3, 4]


def test_the_same_failing_event_is_cut_once_and_each_hour_has_its_cuts(
    tmp_path, monkeypatch
):
    run = run_of(tmp_path / "run", [GOOD, UNSEEN["E5"], UNSEEN["E5"]])
    steps = pd.read_csv(run / ISLAND_HOURLY_CSV).assign(dp_up_mw=2.0)
    steps.to_csv(run / ISLAND_HOURLY_CSV, index=False)
    D.island_frequency_campus(run)
    ran, real = [], F._event_cuts
    monkeypatch.setattr(
        F, "_event_cuts", lambda c, r: ran.append((r["hour"], r["event"])) or real(c, r)
    )
    cuts = D.cuts_campus(run)
    # hour 0 fails the battery's trip only; hours 1 and 2 are alike and cut once
    assert {h for h, _ in ran} == {0, 1} and {e for h, e in ran if h == 0} == {"E3"}
    one, two = (
        cuts[cuts["hour"] == h].drop(columns="hour").reset_index(drop=True)
        for h in (1, 2)
    )
    pd.testing.assert_frame_equal(one, two)


def test_every_hour_reads_as_it_does_alone(tmp_path):
    hours = [GOOD, *UNSEEN.values()]
    run = write_run(tmp_path / "run", several(1.25), genset_online=0.0)
    campus = D.load_run_campus(run)
    hourly = pd.concat([r.assign(period=2030, hour=h) for h, r in enumerate(hours)])
    keys = [(2030, h) for h in range(len(hours))]
    together = F.campus_frequency_study(campus, hourly, keys, tie_open=keys)
    alone = [F.campus_frequency_study(campus, hourly, [k], tie_open=keys) for k in keys]
    for name in ("events", "losses", "keep_running", "whole_genset"):
        one = [t for t in (getattr(a, name) for a in alone) if len(t)]
        pd.testing.assert_frame_equal(
            getattr(together, name),
            pd.concat(one, ignore_index=True),
            check_dtype=False,
        )


def test_hours_with_the_same_inputs_are_run_once_and_each_has_its_rows(
    tmp_path, monkeypatch
):
    run = run_of(tmp_path / "run", [GOOD, UNSEEN["E2"], UNSEEN["E2"]])
    steps = pd.read_csv(run / ISLAND_HOURLY_CSV).assign(dp_up_mw=2.0)
    steps.to_csv(run / ISLAND_HOURLY_CSV, index=False)
    ran = spy_hours(monkeypatch)
    summary = D.island_frequency_campus(run)
    assert ran == [(2030, 0), (2030, 1)]
    # hour 0 fails the battery's trip; hours 1 and 2 fail the load step as well
    assert summary["failing_hours"] == [[2030, 0], [2030, 1], [2030, 2]]
    assert summary["hours_judged"] == 3
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    one, two = (
        events[events["hour"] == h].drop(columns="hour").reset_index(drop=True)
        for h in (1, 2)
    )
    pd.testing.assert_frame_equal(one, two)


@pytest.mark.parametrize("table", ["hourly", "units"])
def test_every_column_of_an_hours_rows_counts(tmp_path, table):
    run = write_run(tmp_path / "run", several(1.25), genset_online=0.0)
    units = pd.read_csv(run / ISLAND_UNIT_HOURLY_CSV).query("hour < 2")
    hourly = pd.concat([GOOD.assign(period=2030, hour=h) for h in (0, 1)])
    tables = {
        "hourly": hourly.assign(new=1.0).reset_index(drop=True),
        "units": units.assign(new=1.0).reset_index(drop=True),
    }
    keys = [(2030, 0), (2030, 1)]
    assert len(set(alike_hours(keys, tables.values(), set()).values())) == 1
    for column in tables[table].columns.drop(["period", "hour"]):
        other = tables[table].astype(object)
        other.loc[other.index[other["hour"] == 1][0], column] = "other"
        changed = {**tables, table: other}
        alike = alike_hours(keys, changed.values(), set())
        assert len(set(alike.values())) == 2, column
    later = [(2030, 0), (2035, 0)]
    both = [t.query("hour == 0") for t in tables.values()]
    both = [pd.concat([t, t.assign(period=2035)], ignore_index=True) for t in both]
    assert len(set(alike_hours(later, both, set()).values())) == 2


@pytest.mark.parametrize(
    "what", ["dispatch", "stored energy", "critical load", "tie", "rerun"]
)
def test_a_small_difference_makes_two_hours_of_it(tmp_path, monkeypatch, what):
    run = write_run(tmp_path / "run", several(1.25), genset_online=0.0)
    campus = D.load_run_campus(run)
    a, b = GOOD.copy(), GOOD.copy()
    units = pd.read_csv(run / ISLAND_UNIT_HOURLY_CSV)
    island = pd.read_csv(run / ISLAND_HOURLY_CSV).assign(dp_up_mw=2.0)
    tie, rerun = [(2030, 0), (2030, 1)], []
    if what == "dispatch":
        b.loc[b["unit_id"] == "PV1", "p_mw"] += 1e-9
    if what == "stored energy":
        at = (units["hour"] == 1) & (units["unit_id"] == "UPS1")
        units.loc[at, "soc_start_mwh"] += 1e-9
    if what == "critical load":
        island.loc[island["hour"] == 1, "critical_load_mw"] += 1e-9
    if what == "tie":
        tie = [(2030, 0)]
    if what == "rerun":
        rerun = [(2030, 0)]
    hourly = pd.concat([a.assign(period=2030, hour=0), b.assign(period=2030, hour=1)])
    ran = spy_hours(monkeypatch)
    F.campus_frequency_study(
        campus,
        hourly,
        [(2030, 0), (2030, 1)],
        island_unit_hourly=units,
        island_hourly=island,
        tie_open=tie,
        rerun_hours=rerun,
    )
    assert ran == [(2030, 0), (2030, 1)]


def test_the_reruns_at_a_further_hour_add_no_second_row_of_its_events(tmp_path):
    """The ranking picked hour 0; the reruns at the worst hour run its events once more."""
    run = run_of(tmp_path / "run", [GOOD, GOOD, UNSEEN["E2"]], 6.0)
    D.island_frequency_campus(run)
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    assert 2 in set(events.loc[events["i_max_pu"].notna(), "hour"])
    first = events[events["i_max_pu"].isna()]
    assert not first.duplicated().any()
