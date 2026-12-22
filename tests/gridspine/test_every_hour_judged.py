"""The island frequency check judges every hour of the plan (E3-09).

The ranking picks the worst hours per criterion, and no criterion looks at the
largest unit trip, the PV that can be lost or a charging battery that trips.
Oracle: the study of one hour on its own.
"""

import pandas as pd
import pytest

from gridspine.drivers import campus_study as D
from gridspine.schema.island import ISLAND_UNIT_HOURLY_CSV
from gridspine.static import frequency as F
from tests.gridspine.test_campus_island_frequency_driver import write_run
from tests.gridspine.test_open_tie_running import rows_, several

GOOD = rows_(load=11.0, pv=5.0, gen=5.0, bess=1.0)
#: hour 2, which no criterion picks: one running genset unit, and
UNSEEN = {
    "E2": rows_(load=12.0, pv=0.0, gen=1.2, bess=10.8),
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
    blocks = 12.0 if case == "E2" else 2.0  # MW, the load that comes back at once
    run = run_of(tmp_path / "run", [GOOD, GOOD, UNSEEN[case]], blocks)
    summary = D.island_frequency_campus(run)
    assert D.island_hours(run) == [(2030, 0)]  # the ranking's choice is unchanged
    assert summary["failing_hours"] == [[2030, 2]]
    assert summary["hours_judged"] == summary["hours_total"] == 3
    rows = failing(pd.read_csv(run / D.FREQ_EVENTS_CSV))
    assert set(rows["hour"]) == {2}
    if case in ("E2", "E5"):
        assert case in set(rows["event"])


def spy_hours(monkeypatch):
    ran, real = [], F._study_hour
    monkeypatch.setattr(F, "_study_hour", lambda c, h: ran.append(h) or real(c, h))
    return ran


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
    ran = spy_hours(monkeypatch)
    summary = D.island_frequency_campus(run)
    assert ran == [(2030, 0), (2030, 1)]
    assert summary["failing_hours"] == [[2030, 1], [2030, 2]]
    assert summary["hours_judged"] == 3
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    one, two = (
        events[events["hour"] == h].drop(columns="hour").reset_index(drop=True)
        for h in (1, 2)
    )
    pd.testing.assert_frame_equal(one, two)


@pytest.mark.parametrize("what", ["dispatch", "stored energy", "tie", "rerun"])
def test_a_small_difference_makes_two_hours_of_it(tmp_path, monkeypatch, what):
    run = write_run(tmp_path / "run", several(1.25), genset_online=0.0)
    campus = D.load_run_campus(run)
    a, b = GOOD.copy(), GOOD.copy()
    units = pd.read_csv(run / ISLAND_UNIT_HOURLY_CSV)
    tie, rerun = [(2030, 0), (2030, 1)], []
    if what == "dispatch":
        b.loc[b["unit_id"] == "PV1", "p_mw"] += 1e-9
    if what == "stored energy":
        at = (units["hour"] == 1) & (units["unit_id"] == "UPS1")
        units.loc[at, "soc_start_mwh"] += 1e-9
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
        tie_open=tie,
        rerun_hours=rerun,
    )
    assert ran == [(2030, 0), (2030, 1)]
