# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E3-02: a battery gives and takes only what it has stored. Every number is
worked by hand.
"""

import dataclasses
import json
import math
import sys
import types

import pandas as pd
import pytest
import yaml

from gridspine.drivers import campus_study as D
from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.schema.island import validate_island_unit_hourly
from gridspine.static import frequency as F
from tests.gridspine.test_frequency_events import (
    hourly,
    island_tables,
    ups_campus,
    ups_rows,
)
from tests.gridspine.test_frequency_ups_verdict import LIMITS, battery, genset
from tests.gridspine.test_island_schema import t
from tests.gridspine.test_open_tie_running import HOUR, driver_run, rows_, spec_


def held(out=math.inf, into=math.inf, **kw):
    return dataclasses.replace(battery(**kw), e_out=out, e_in=into)


def event(units, dp, limits=LIMITS):
    tr = F.settled_run(units, lambda t, h: F.simulate(units, F.step(dp), t_end=t, dt=h))
    return tr, F._event_row({}, "E2", dp, tr, limits, 500.0, [], F.F0)


# ── the battery in the event ───────────────────────────────────────────────


def test_an_empty_battery_leaves_the_genset_alone():
    """3 MW on a 10 MW genset at 4 %, 5 MW/Hz: 0.6 Hz with the battery empty, 0.3 Hz with it."""
    _, full = event([genset(), held()], 3.0)
    tr, empty = event([genset(), held(out=0.0)], 3.0)
    assert full["df_qss_hz"] == pytest.approx(-0.3, abs=0.002) and empty[
        "df_qss_hz"
    ] == pytest.approx(-0.6, abs=0.002)
    assert (
        abs(tr.dp["B"]).max() == 0.0
        and tr.batteries == {"B": (0.0, "empty")}
        and tr.saturated == {}
    )


@pytest.mark.parametrize("dp, gives", [(3.0, True), (-3.0, False)])
def test_a_full_battery_gives_power_and_takes_none(dp, gives):
    tr, _ = event([genset(), held(into=0.0)], dp)
    assert bool(abs(tr.dp["B"][-1]) > 1.0) is gives


def test_an_empty_battery_still_takes_power():
    tr, r = event([genset(), held(out=0.0)], -3.0)
    assert tr.dp["B"][-1] == pytest.approx(-1.5, abs=0.02) and r["ok"] is True


def test_an_empty_battery_alone_loses_the_island_and_the_row_says_why():
    _, r = event([held(out=0.0)], 3.0)
    assert (
        r["ok"] is False
        and r["binding"] == f"{F.COLLAPSE}; battery B is empty; {F.ENERGY_MOMENT}"
    )
    assert event([held()], 3.0)[1]["ok"] is True


@pytest.mark.parametrize("mwh", [0.85, 1.0])
def test_a_battery_that_has_to_last_longer_than_is_simulated_leaves_the_event_open(mwh):
    """5 MW from 0.85 MWh last 612 s and from 1 MWh 720 s; the genset joins after 700 s, which is not simulated."""
    late = dataclasses.replace(genset(p0=0.0), name="C", join_s=700.0)
    _, r = event([held(out=mwh), late], 5.0)
    assert r["ok"] is None and r["note"].startswith(
        "judged for the first 20 s: C joins after 700 s"
    )
    assert "battery B is empty before the hour is over" in r["note"]
    assert r["binding"] == (
        "not checked: the battery must last 700 s, until genset C has started and synchronised: longer than the 600 s that are simulated"
    )


# ── how long it has to last (RESERVE-TIME-1) ───────────────────────────────

STEP = 0.1  # s, at 5 MW
EMPTY = "battery B is empty before the hour is over, at the power it settles on"


def outage(seconds, **gensets):
    """The battery alone carries 5 MW for ``seconds``, on a site with ``gensets``."""
    unit = dataclasses.replace(held(out=5.0 * seconds / 3600.0), site_gensets=gensets)
    return event([unit], 5.0)[1]


@pytest.mark.parametrize(
    "gensets, must, what",
    [
        ({}, 20.0, "the event settles"),
        ({"G1": (5.0, 5.0)}, 20.0, "the event settles"),
        (
            {"G1": (10.0, 20.0), "G2": (30.0, 15.0)},
            45.0,
            "genset G2 has started and synchronised",
        ),
    ],
)
def test_a_battery_has_to_last_until_the_slowest_genset_can_have_started(
    gensets, must, what
):
    """No genset counts in the event, as at an open tie; a site without one has the settling time alone."""
    assert F.battery_must_last(gensets) == (must, what)
    short, good = outage(must - STEP, **gensets), outage(must + STEP, **gensets)
    assert short["ok"] is False and "battery B runs empty" in short["binding"]
    assert good["ok"] is True and good["lasts_min"] == pytest.approx(
        (must + STEP) / 60.0, abs=0.02 / 60.0
    )
    assert f"; it must last {must:g} s, until {what}" in good["note"]
    assert F.leaves_open(good["note"]) is bool(gensets)
    assert ("must have started, which is not checked" in good["note"]) is bool(gensets)


@pytest.mark.parametrize("times", [(None, 15.0), (30.0, math.nan)])
def test_a_genset_without_a_time_leaves_what_rests_on_the_battery_open(times):
    r = outage(300.0, G1=times)
    assert r["ok"] is None and r["binding"] == (
        "not checked: how long the battery must last is not known: genset G1 has no start or synchronising time"
    )
    assert outage(4000.0, G1=times)["ok"] is True  # more than the hour


def test_an_event_that_settles_late_asks_for_that_time():
    """The battery has to last 40 s where the event took 40 s to settle, though it is steady with it at 20 s."""
    assert F._must_last([held()], 40.0) == (40.0, "the event settles")


def test_where_the_island_holds_without_the_battery_nothing_has_to_start():
    unit = dataclasses.replace(held(out=0.002), site_gensets={"G1": (30.0, 15.0)})
    _, r = event([genset(), unit], 3.0)
    assert r["ok"] is True and r["note"] == EMPTY and not F.leaves_open(EMPTY)


def test_a_battery_that_runs_empty_stops_holding_the_island():
    """5 MW for 10 s: 50 MWs = 0.01389 MWh."""
    tr, r = event([held(out=50.0 / 3600.0)], 5.0)
    assert (
        tr.collapse == pytest.approx(10.0, abs=0.1) and tr.batteries["B"][1] == "empty"
    )
    assert (
        r["binding"].startswith(F.COLLAPSE)
        and "battery B runs empty after 10 s" in r["binding"]
    )


def test_the_scheduled_power_counts_as_well():
    """4 MW scheduled and 1 MW more: 5 MW, so the same 50 MWs last 10 s, not 50 s."""
    tr, _ = event([held(out=50.0 / 3600.0, p0=4.0)], 1.0)
    assert tr.collapse == pytest.approx(10.0, abs=0.1)


def test_the_other_units_take_over_when_a_battery_runs_empty():
    """The genset carries all 3 MW in the end: 0.6 Hz."""
    tr, r = event([genset(), held(out=0.002)], 3.0)
    assert (
        tr.collapse is None
        and r["df_qss_hz"] == pytest.approx(-0.6, abs=0.005)
        and tr.dp["B"][-1] == 0.0
    )


def test_a_battery_that_ends_after_the_first_horizon_is_run_to_its_end():
    """
    1 MW of the genset is left for 4 MW, so the battery gives 3 MW: 0.03 MWh last 36 s, and the 20 s of the first
    horizon show nothing.
    """
    unit = dataclasses.replace(
        held(out=0.03, p_n=20.0), site_gensets={"G2": (30.0, 15.0)}
    )
    tr, r = event([genset(p0=9.0), unit], 4.0)
    assert tr.batteries["B"] == (pytest.approx(36.0, abs=1.0), "empty")
    assert r["ok"] is False and "battery B runs empty" in r["binding"]


@pytest.mark.parametrize("dp, p0, limit", [(5.0, -5.0, "e_in"), (-5.0, 5.0, "e_out")])
def test_a_battery_at_its_limit_by_the_hours_end_gives_no_free_relief(dp, p0, limit):
    """It charges with 5 MW and is full by the end: stopping at once would cover the 5 MW of lost import."""
    unit = dataclasses.replace(battery(p0=p0), **{limit: 0.0})
    assert F.simulate([genset(), unit], F.step(dp), t_end=5.0).df[-1] == pytest.approx(
        0.0, abs=1e-6
    )
    (kept,) = F._on_schedule([unit], dp)
    df = F.simulate([genset(), kept], F.step(dp), t_end=20.0).df[-1]
    assert (
        abs(df) == pytest.approx(0.5, abs=0.01) and df * dp < 0.0
    )  # 5 MW on 5 + 5 MW/Hz
    assert (kept.lo if p0 < 0.0 else kept.hi) == p0  # and it goes no further that way


@pytest.mark.parametrize(
    "dp, unit",
    [
        (-5.0, held(into=0.0, p0=-5.0)),
        (5.0, held(out=0.0, p0=5.0)),
        (5.0, held(into=1.0, p0=-5.0)),
        (5.0, held(into=0.0, p0=5.0)),
    ],
)
def test_a_limit_that_adds_to_the_loss_or_is_not_reached_stays(dp, unit):
    assert F._on_schedule([unit], dp) == [unit]


def test_minutes_until_the_first_battery_is_empty():
    """5 MW from 2.5 MWh: half an hour."""
    _, r = event([held(out=2.5)], 5.0)
    assert r["ok"] is True and r["lasts_min"] == pytest.approx(30.0, abs=0.05)
    assert r["note"] == f"{EMPTY}; it must last 20 s, until the event settles"
    for u in (held(), held(out=5.1)):  # no limit, and 5 MW for 61 minutes
        r = event([u], 5.0)[1]
        assert math.isnan(r["lasts_min"]) and r["note"] == ""


def test_a_battery_that_charges_lasts_until_it_is_full():
    """5 MW into 2.5 MWh: half an hour."""
    _, r = event([held(into=2.5)], -5.0)
    assert r["lasts_min"] == pytest.approx(30.0, abs=0.05)
    assert r["note"].startswith("battery B is full before the hour is over")


def test_a_battery_whose_energy_is_not_known_is_not_checked():
    _, r = event([genset(), held(out=math.nan, into=math.nan)], 3.0)
    assert (r["ok"], r["binding"]) == (
        None,
        "not checked: battery B: its stored energy is not known",
    )


def test_an_energy_limit_is_no_saturated_converter():
    """Neither a headroom cut nor an EMT flag comes from an empty battery."""
    run = F.simulate
    units = [genset(), held(out=0.0)]
    cuts = F.cuts_for_event(
        units,
        lambda us, t: run(us, F.step(4.0), t_end=t),
        {**LIMITS, "steady_island": {**LIMITS["steady_island"], "qss_band_hz": 0.5}},
    )
    assert cuts and not {c[0] for c in cuts} & {"headroom_up", "headroom_down"}


# ── the energy of the hour ─────────────────────────────────────────────────


def urow(**kw):
    return {
        "unit_id": "B",
        "soc_start_mwh": 10.0,
        "energy_out_mwh": math.nan,
        "energy_in_mwh": math.nan,
        **kw,
    }


class Campus:
    units = pd.DataFrame({"kind": ["bess"], "e_mwh": [20.0]}, index=["B"])


@pytest.mark.parametrize(
    "row, out, into",
    [
        (urow(), 9.5, 10.0 / 0.95),  # assumed: 95 % each way, no floor
        (urow(energy_out_mwh=7.2, energy_in_mwh=11.0), 7.2, 11.0),  # the solve's own
        (urow(soc_start_mwh=0.0), 0.0, 20.0 / 0.95),
        (urow(soc_start_mwh=20.0), 19.0, 0.0),
        (
            urow(energy_out_mwh=0.019, energy_in_mwh=20.0),
            0.0,
            20.0,
        ),  # within 0.1 % of 20 MWh
        (urow(energy_out_mwh=0.021, energy_in_mwh=20.0), 0.021, 20.0),
        (urow(energy_out_mwh=20.0, energy_in_mwh=0.019), 20.0, 0.0),
    ],
)
def test_the_energy_a_battery_can_give_and_take(row, out, into):
    e = F._battery_energy(Campus, "B", row)
    assert (e["e_out"], e["e_in"]) == (pytest.approx(out), pytest.approx(into))


def test_no_row_and_no_stored_energy_are_not_known():
    for row in (None, urow(soc_start_mwh=math.nan)):
        assert all(math.isnan(v) for v in F._battery_energy(Campus, "B", row).values())


@pytest.mark.parametrize("mwh, limited", [(11.9, True), (12.1, False)])
def test_the_every_hour_run_drops_only_a_limit_it_cannot_reach(mwh, limited):
    """12 MW at most (its current limit) for the hour: 12 MWh, either way."""
    u = F._ample(dataclasses.replace(held(out=mwh, into=mwh), p_max=12.0, p_min=-12.0))
    assert (u.e_out, u.e_in) == ((mwh, mwh) if limited else (math.inf, math.inf))


# ── the table ──────────────────────────────────────────────────────────────


def _table(**kw):
    return pd.DataFrame(
        {
            "period": [2030],
            "hour": [0],
            "unit_id": ["B"],
            "soc_start_mwh": [10.0],
            "online": [1.0],
            "headroom_up_mw": [1.0],
            "headroom_down_mw": [1.0],
            "p_ups_it_mw": [math.nan],
            **kw,
        }
    )


def test_a_table_from_before_the_energy_columns_is_read_with_them_empty():
    out = validate_island_unit_hourly(_table())
    assert out["energy_out_mwh"].isna().all() and F.energy_assumed(Campus, out) == ["B"]
    out = validate_island_unit_hourly(_table(energy_out_mwh=[7.0], energy_in_mwh=[8.0]))
    assert (
        out["energy_out_mwh"].tolist() == [7.0] and F.energy_assumed(Campus, out) == []
    )


def test_half_of_the_energy_columns_is_refused():
    with pytest.raises(ContractError, match="missing columns"):
        validate_island_unit_hourly(_table(energy_out_mwh=[7.0]))


@pytest.mark.parametrize("given, e_mwh", [(1.2, 1.2), (math.nan, 1.5 * F.BATTERY_ETA)])
def test_a_ups_gives_its_load_what_the_solve_says_it_can(given, e_mwh):
    """The solve's own discharge loss where the table has it, else 95 %."""
    ups = {
        **urow(energy_out_mwh=given),
        "unit_id": "UPS1",
        "soc_start_mwh": 1.5,
        "p_ups_it_mw": 20.0,
    }
    units, soc = F._units_at(ups_campus(), ups_rows(), pd.DataFrame([ups]), [])
    unit = next(u for u in units if u.name == "UPS1")
    assert (unit.ups["it_mw"], unit.ups["e_mwh"]) == (
        20.0,
        pytest.approx(e_mwh),
    ) and soc["UPS1"] == 1.5


# ── the rules one by one ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "out, into, p, state",
    [
        (0.0, 5.0, 1.0, "empty"),
        (0.0, 5.0, 0.0, "empty"),
        (0.0, 5.0, -1.0, None),  # it charges
        (5.0, 0.0, -1.0, "full"),
        (5.0, 0.0, 0.0, "full"),
        (5.0, 0.0, 1.0, None),  # it discharges
        (5.0, 5.0, 1.0, None),
        (5.0, 5.0, -1.0, None),
    ],
)
def test_a_battery_is_held_only_in_the_direction_it_cannot_go(out, into, p, state):
    assert F._energy_state(held(out=out, into=into, p0=1.0), p - 1.0) == state


def test_an_hour_of_charging_gives_back_what_the_efficiency_leaves():
    """2 MW in for an hour: 2 MWh less room, 2 x 0.95 x 0.95 = 1.805 MWh more to give."""
    left = {"B": [1.0, 3.0]}
    assert not F._use_energy([held(out=1.0, into=3.0)], left, {"B": -2.0}, 3600.0)
    assert left["B"] == pytest.approx([2.805, 1.0], abs=1e-12)
    units = [held(out=1.0, into=2.0)]
    assert F._use_energy(units, {"B": [1.0, 2.0]}, {"B": -2.0}, 3600.0)
    assert (units[0].e_out, units[0].e_in) == (1.0, 0.0)


@pytest.mark.parametrize("lost", [{"collapse": 0.5}, {"trip": (0.5, "x")}])
def test_a_lost_island_names_no_time_until_a_battery_is_empty(lost):
    units = [genset(), held(out=1.0)]
    tr, _ = event(units, 3.0)
    assert F._lasts_min(tr, units, 20.0)[0] == pytest.approx(41.0, abs=2.0)
    gone = dataclasses.replace(tr, **lost)
    assert math.isnan(F._lasts_min(gone, units, 20.0)[0])
    assert F._next_end(gone, units, 20.0) == (math.inf, "")


@pytest.mark.parametrize(
    "limit, viable", [({}, True), ({"e_in": 0.0}, True), ({"e_out": 0.0}, False)]
)
def test_the_island_does_not_start_on_power_an_empty_battery_does_not_have(
    limit, viable
):
    """25 MW of load on 10 MW of PV and a 10 MW genset: the rest is the battery's."""
    camp = ups_campus()
    rows, _, units, _ = F._hour_units(camp, hourly(), None, 2030, 0)
    units = [dataclasses.replace(u, **limit) if u.name == "BESS1" else u for u in units]
    i4, start = F._island_start(camp, rows, units, set(), False)
    assert i4.viable is viable
    assert viable or start == []


@pytest.mark.parametrize(
    "out, into, fails",
    [(5.0, 5.0, False), (0.0, 5.0, True), (5.0, 0.0, True)],
)
def test_an_hour_that_cannot_start_for_lack_of_energy_fails_and_is_no_gap(
    monkeypatch, out, into, fails
):
    lost = types.SimpleNamespace(viable=False, reason="no former")
    monkeypatch.setattr(F, "_island_start", lambda *a, **kw: (lost, []))
    table = _table(unit_id=["BESS1"], energy_out_mwh=[out], energy_in_mwh=[into])
    events = F.campus_frequency_study(
        ups_campus(), hourly(), [(2030, 0)], island_unit_hourly=table
    ).events
    lost_rows = events[events["event"].isin(["E2", "E3", "E5"])]
    assert set(lost_rows["event"]) == ({"E2", "E3", "E5"} if fails else set())
    assert all(F.failed(ok) for ok in lost_rows["ok"])


@pytest.mark.parametrize("source", ["I3a lossless", "island table"])
def test_a_cut_is_tried_on_the_schedule_the_opening_was_judged_on(monkeypatch, source):
    seen, real = [], F._on_schedule
    monkeypatch.setattr(
        F, "_on_schedule", lambda us, dp: seen.append(dp) or real(us, dp)
    )
    row = {"period": 2030, "hour": 0, "event": "E1", "dp_mw": 2.0, "dp_source": source}
    units, run, _ = F._event_run(
        ups_campus(), hourly(), None, row, {}, (0.002, 2.0), (0.002, 2.0)
    )
    run(units, 2.0)
    assert seen == [2.0]


# ── the whole study ────────────────────────────────────────────────────────


def _study(tmp_path, soc):
    """The driver's own run with ``BESS1`` at ``soc`` MWh at every hour."""
    run = driver_run(tmp_path / f"run{soc}", spec_(), rows_())
    path = run / "island_unit_hourly.csv"
    iu = pd.read_csv(path)
    iu = iu[iu["unit_id"] != "BESS1"]
    keys = iu[["period", "hour"]].drop_duplicates()
    bess = keys.assign(
        unit_id="BESS1",
        soc_start_mwh=soc,
        online=1.0,
        headroom_up_mw=0.0,
        headroom_down_mw=0.0,
    )
    pd.concat([iu, bess]).to_csv(path, index=False)
    D.island_frequency_campus(run)
    return pd.read_csv(run / D.FREQ_EVENTS_CSV), json.loads(
        (run / D.FREQ_SUMMARY_JSON).read_text()
    )


def test_at_an_open_tie_the_battery_knows_the_gensets_that_do_not_run(tmp_path):
    """GEN1 stands still at the hour and counts nowhere, but the battery has to last until it could have started."""
    events, _ = _study(tmp_path, 3.0)
    at = events[(events["hour"] == HOUR[1]) & events["event"].isin(["E2", "E3", "E5"])]
    noted = at["note"].dropna()
    assert noted.str.contains("must have started, which is not checked").any()


def test_the_study_and_the_lossless_e1_both_keep_the_schedule_at_the_opening(
    tmp_path, monkeypatch
):
    seen, real = [], F._on_schedule
    monkeypatch.setattr(
        F,
        "_on_schedule",
        lambda us, dp: seen.append(sys._getframe(1).f_code.co_name) or real(us, dp),
    )
    _study(tmp_path, 10.0)
    F.campus_frequency_study(ups_campus(), hourly(), [(2030, 0)])
    assert set(seen) == {"e1"}
    F.e1_every_hour(ups_campus(), hourly(), *island_tables())
    assert set(seen) == {"e1", "e1_every_hour"}


def test_an_empty_battery_turns_the_hours_events_into_named_failures(tmp_path):
    good, _ = _study(tmp_path, 10.0)
    bad, summary = _study(tmp_path, 0.0)
    at = {
        n: d[(d["hour"] == HOUR[1]) & (d["event"] == "E2") & d["i_max_pu"].isna()].iloc[
            0
        ]
        for n, d in (("good", good), ("bad", bad))
    }
    assert not F.failed(at["good"]["ok"]) and F.failed(at["bad"]["ok"])
    assert "BESS1" in at["bad"]["binding"] or F.NOT_VIABLE in at["bad"]["binding"]
    assert (
        summary["energy_assumed"] == ["BESS1", "UPS1"]
        and list(HOUR) in summary["failing_hours"]
    )


@pytest.mark.parametrize(
    "soc, says",
    [
        (
            0.0,
            "battery BESS1 is empty",
        ),  # the hour has no island to start the events from
        (0.05, "battery BESS1 runs empty after"),
    ],
)  # it starts, and is lost once the battery is empty
def test_what_an_empty_battery_fails_gets_no_cut(tmp_path, soc, says):
    """A cut counts a battery's rated power, so it cannot mend an empty one."""
    _study(tmp_path, soc)
    cuts = D.cuts_campus(tmp_path / f"run{soc}")
    e2 = cuts[(cuts["event"] == "E2") & (cuts["hour"] == HOUR[1])]
    assert (
        len(e2) and set(e2["outcome"]) == {"not_fixable"} and not e2["feasible"].any()
    )
    assert (
        e2["note"].str.startswith(says).all()
        and e2["note"].str.contains("more stored energy").all()
    )


def test_the_reason_without_a_cut_takes_the_campus_of_the_hours_period(tmp_path):
    """Build years that change nothing leave the reason of an empty battery as it is."""
    _study(tmp_path, 0.0)
    path = tmp_path / "run0.0" / D.CAMPUS_YAML
    plain = D.cuts_campus(path.parent)
    spec = yaml.safe_load(path.read_text())
    for unit in spec["campus"]["transformers"].values():
        unit["build_year"] = {"value": 0, "source": "project"}
    path.write_text(yaml.safe_dump(spec))
    assert len(plain) and D.cuts_campus(path.parent).equals(plain)


@pytest.mark.parametrize("mwh, ok", [(0.02, False), (0.03, True)])
def test_the_bridge_row_and_the_run_use_the_same_energy(mwh, ok):
    """
    5 MW until the cold genset joins at 20 s: 100 MWs = 0.0278 MWh. The
    genset takes over from there, and the row says what the run did.
    """
    units = [held(out=mwh), dataclasses.replace(genset(), p0=0.0, join_s=20.0)]
    tr = F.settled_run(
        units, lambda t, h: F.simulate(units, F.step(5.0), t_end=t, dt=h)
    )
    row = F._gfm_bridge({}, units, tr)[0]
    assert (row["ok"], row["e_mwh"], row["join_s"]) == (ok, mwh, 20.0)
    assert (tr.collapse is None) is ok


# ── what the plan held against what the check needs (E3-10) ─────────────────


@pytest.mark.parametrize("settles_s", [20.0, 40.0])
def test_a_row_records_how_long_its_battery_must_last(monkeypatch, settles_s):
    """An event that is steady only in the run of 40 s asks the battery for 40 s."""
    real = F._settled
    monkeypatch.setattr(
        F, "_settled", lambda tr, us: tr.t[-1] >= settles_s - 1e-6 and real(tr, us)
    )
    r = event([held(out=100.0)], 5.0)[1]
    assert r["ok"] is True and r["must_last_s"] == settles_s


def _found(losses, times, trips=()):
    from types import SimpleNamespace

    return SimpleNamespace(
        losses=pd.DataFrame(losses, columns=["period", "hour", "losses_mw"]),
        events=pd.DataFrame(times, columns=["event", "i_max_pu", "must_last_s"]),
        unit_trips=pd.DataFrame(
            trips, columns=["event", "i_max_pu", "must_last_s"], dtype=object
        ),
    )


HELD = {"seconds": 20.0, "loss_mw": {"None": 0.02}}


def test_a_plan_that_held_enough_is_short_of_nothing():
    found = _found([(2030, 0, 0.02), (2030, 1, math.nan)], [("E1", math.nan, 20.0)])
    assert F.reserve_short(HELD, found) == []
    assert F.reserve_short(None, _found([(2030, 0, 9.0)], [])) == []


def test_the_largest_losses_of_any_hour_are_what_the_plan_must_hold():
    """Rounded up to two figures, so the next run does not miss by a hair."""
    found = _found([(2030, 0, 0.0201), (2030, 7, 0.02412), (2030, 9, 0.01)], [])
    (short,) = F.reserve_short(HELD, found)
    assert (short["what"], short["held"], short["enter"]) == (
        "island_loss_mw",
        0.02,
        0.025,
    )
    assert short["text"] == (
        "the island's losses reach 0.0241 MW at hour 7 of 2030, the plan held 0.02 MW: "
        "enter 0.025 in “Losses of the island (MW)” in Assets & sizing, then solve again"
    )


def test_the_longest_time_of_any_event_is_what_a_battery_must_hold():
    """The reruns at another current limit decide nothing, here neither."""
    found = _found(
        [], [("E1", math.nan, 20.0), ("E5", math.nan, 40.0), ("E2", 1.2, 80.0)]
    )
    (short,) = F.reserve_short(HELD, found)
    assert (short["what"], short["needs"], short["enter"]) == (
        "battery_reserve_s",
        40.0,
        40.0,
    )
    assert (
        "must last 40 s until" in short["text"]
        and "the plan held 20 s: enter 40 in “Battery must last after an outage (s)” in Assets & sizing, "
        "then solve again"
        in short["text"]
    )


def test_a_need_just_above_what_the_plan_held_never_prints_the_same():
    held_ = {"seconds": 20.0, "loss_mw": {"None": 0.5}}
    (short,) = F.reserve_short(held_, _found([(2030, 0, 0.5004)], []))
    assert "reach 0.5004 MW" in short["text"] and "held 0.5 MW" in short["text"]
    assert "enter 0.51 in" in short["text"]


@pytest.mark.parametrize(
    "hours, said",
    [
        ([(2030, 3)], "hour 3 of 2030"),
        ([(2030, 3), (2030, 4), (2035, 7)], "hours 3, 4 of 2030 and hour 7 of 2035"),
        ([(2030, h) for h in range(5)], "hours 0, 1, 2, 3, 4 of 2030"),
        ([(2030, h) for h in range(7)], "hours 0, 1, 2, 3, 4 of 2030, and 2 more"),
    ],
)
def test_the_hours_are_named_five_at_most(hours, said):
    assert F._named_hours(hours) == said


@pytest.mark.parametrize("per", [{"2030": 0.03, "2040": 0.01}])
def test_each_period_is_compared_with_its_own_losses(per):
    held_ = {"seconds": 20.0, "loss_mw": per}
    found = _found([(2030, 0, 0.02), (2040, 3, 0.02)], [])
    assert [s["text"][:55] for s in F.reserve_short(held_, found)] == [
        "the island's losses reach 0.02 MW at hour 3 of 2040, th"
    ]


@pytest.mark.parametrize(
    "x, up", [(0.02, 0.02), (0.0201, 0.021), (1.0, 1.0), (13.2, 14.0)]
)
def test_the_value_to_enter_is_never_below_the_need(x, up):
    assert F._enter(x) == up


def test_a_period_without_a_grid_forming_battery_is_compared_by_its_losses_alone():
    """Gensets only in 2030, the battery comes in 2035: the rows hold 0.5 MW in both."""
    found = _found([(2030, 0, 0.3), (2035, 0, 0.3)], [])
    held_ = {"seconds": 20.0, "loss_mw": {"2030": 0.5, "2035": 0.5}}
    assert F.reserve_short(held_, found) == []
    (gone,) = F.reserve_short({**held_, "loss_mw": {"2035": 0.5}}, found)
    assert (
        gone["held"] is None and "in 2030 is not recorded: solve again" in gone["text"]
    )
    none = {"seconds": None, "needed_s": None, "for": "", "loss_mw": {"None": 0.5}}
    assert F.reserve_short(none, _found([], [("E1", math.nan, 40.0)])) == []
    assert F.after_the_battery(None, None, none) == []


def test_the_run_compares_the_plan_and_refuses_a_file_it_cannot_read(tmp_path):
    from gridspine.schema.contracts import ContractError
    from gridspine.schema.island import ISLAND_RESERVE_JSON

    run = driver_run(tmp_path / "run", spec_(), rows_())
    held_ = {**HELD, "needed_s": 20.0, "for": "the event settles", "loss_assumed": True}
    held_["loss_mw"] = {"None": 0.0}
    (run / ISLAND_RESERVE_JSON).write_text(json.dumps(held_))
    said = D.island_frequency_campus(run)
    assert said["plan_reserve"] == held_
    assert "island_loss_mw" in {s["what"] for s in said["reserve_short"]}
    for bad in ("{", "[]", '{"seconds": NaN, "needed_s": 1, "for": "", "loss_mw": {}}'):
        (run / ISLAND_RESERVE_JSON).write_text(bad)
        with pytest.raises(ContractError, match="cannot be read"):
            D.island_frequency_campus(run)
    (run / ISLAND_RESERVE_JSON).unlink()
    said = D.island_frequency_campus(run)
    assert said["plan_reserve"] is None and said["reserve_short"] == []
    # a site without "seamless" needs no such reserve, and says so
    spec = spec_()
    spec["campus"]["island"]["scenarios"] = ["ups_bridged"]
    bridged = D.island_frequency_campus(driver_run(tmp_path / "bridged", spec, rows_()))
    assert bridged["plan_reserve"] == {"needed": False}


def _site(gensets, k=0, control="gfl_fw"):
    from types import SimpleNamespace

    units = {
        "L": {"kind": "load", "critical": True},
        "other": {"kind": "load", "critical": False},
    }
    units["PV"] = {"kind": "pv", "control": control}
    for name, (_, unit_mw) in gensets.items():
        units[name] = {
            "kind": "genset",
            "values": {"unit_mw": unit_mw} if unit_mw else {},
        }
    table = pd.DataFrame(
        {"p_mw": {name: p for name, (p, _) in gensets.items()}}, dtype=float
    )
    island = {"units": units, "requirements": {"values": {"genset_redundancy_n": k}}}
    rows = [(2030, h, "L", -p, 1) for h, p in enumerate((4.0, 5.0, 6.0))]
    rows += [(2030, h, "other", -9.0, 1) for h in range(3)]
    rows += [(2030, h, g, 0.0, 0) for h in range(3) for g in gensets]
    hourly_ = pd.DataFrame(
        rows, columns=["period", "hour", "unit_id", "p_mw", "status"]
    )
    return SimpleNamespace(units=table, island=island), hourly_


@pytest.mark.parametrize(
    "gensets, k, says",
    [
        ({"G": (6.02, None)}, 0, []),  # 6 MW and 0.02 MW of losses
        (
            {"G": (6.0, None)},
            0,
            ["1 hour (hour 2 of 2030), because the gensets do not carry"],
        ),
        ({"G": (8.04, 2.01)}, 1, []),
        (
            {"G": (6.02, 3.01)},
            1,
            [
                "3 hours (hours 0, 1, 2 of 2030), because the gensets without the largest unit"
            ],
        ),
        (
            {"G": (9.0, None)},
            1,
            [
                "3 hours (hours 0, 1, 2 of 2030), because the gensets without the largest unit"
            ],
        ),
        ({}, 0, ["3 hours (hours 0, 1, 2 of 2030), because the site has no genset"]),
    ],
)
def test_the_hours_where_nothing_takes_over_from_the_battery_are_said(
    monkeypatch, gensets, k, says
):
    """The critical load alone, 4, 5 and 6 MW, on the gensets that are built."""
    monkeypatch.setattr(F, "built", lambda rows: set(rows["unit_id"]))
    said = F.after_the_battery(*_site(gensets, k), HELD)
    assert len(said) == len(says) and all(s in t for s, t in zip(says, said))


def test_a_genset_that_starts_after_the_batterys_time_does_not_take_over(monkeypatch):
    """G carries the 6 MW but takes 40 s; the plan held 20 s. In hour 1 it runs already."""
    monkeypatch.setattr(F, "built", lambda rows: set(rows["unit_id"]))
    site, hourly_ = _site({"G": (9.0, None)})
    site.island["units"]["G"]["values"] = {"start_s": 30.0, "sync_s": 10.0}
    hourly_.loc[(hourly_["unit_id"] == "G") & (hourly_["hour"] == 1), "p_mw"] = 2.0
    (said,) = F.after_the_battery(site, hourly_, HELD)
    assert (
        "2 hours (hours 0, 2 of 2030), because the gensets that have started by then do not"
        in said
    )
    assert F.after_the_battery(site, hourly_, {**HELD, "seconds": 40.0}) == []


def test_a_reserve_from_an_imported_network_is_refused_in_words_or_made_safe(tmp_path):
    from gridspine.schema.contracts import ContractError
    from gridspine.schema.island import ISLAND_RESERVE_JSON

    good = {
        "seconds": 20,
        "needed_s": 20,
        "for": "x",
        "loss_mw": {"2030": 1},
        "loss_assumed": True,
    }

    def read(**changed):
        (tmp_path / ISLAND_RESERVE_JSON).write_text(json.dumps({**good, **changed}))
        return D._plan_reserve(tmp_path, [2030])

    for bad in (
        {"seconds": 10**400},
        {"needed_s": 10**400},
        {"loss_mw": {"2030": 10**400}},
        {"loss_mw": {"2030": -1}},
        {"loss_mw": 3},
        {"seconds": None},
    ):
        with pytest.raises(ContractError, match="solve the plan again"):
            read(**bad)
    assert read(seconds=None, needed_s=None)["seconds"] is None
    many = {str(y): 1.0 for y in range(100_000)} | {"\ud800": 1.0}
    assert read(loss_mw=many)["loss_mw"] == {"2030": 1.0}
    said = read(**{"for": "genset \ud800" + "x" * 5000})["for"]
    assert said.startswith("genset ?x") and len(said) == D.RESERVE_FOR_CHARS
    said.encode("utf-8")


def test_a_site_where_nothing_takes_a_surplus_away_says_so(monkeypatch):
    monkeypatch.setattr(F, "built", lambda rows: set(rows["unit_id"]))
    (said,) = F.after_the_battery(*_site({"G": (9.0, None)}, control="gfl"), HELD)
    assert "the surplus must be switched off within the 20 s" in said
    assert F.after_the_battery(*_site({}), None) == []


def test_an_energy_the_results_do_not_hold_is_not_judged_and_never_read_as_empty():
    camp = ups_campus()
    table = pd.concat(
        [
            _table(unit_id=["BESS1"], soc_start_mwh=[math.nan]),
            _table(unit_id=["UPS1"], soc_start_mwh=[math.nan], p_ups_it_mw=[25.0]),
        ],
        ignore_index=True,
    ).assign(energy_out_mwh=math.nan, energy_in_mwh=math.nan)
    study = F.campus_frequency_study(
        camp, hourly(), [(2030, 0)], island_unit_hourly=table
    )
    said = " ".join(study.events["binding"].dropna().astype(str))
    assert "battery BESS1: its stored energy is not known" in said
    assert "empty" not in said and "runs out" not in said
    used = study.ups.set_index("event")
    assert used["e_mwh"].isna().all()
    assert used.at["E1", "autonomy_ok"] is None and used.at["E2", "autonomy_ok"]
    ups = study.bridge[study.bridge["kind"] == "ups"]
    assert len(ups) and ups["ok"].isna().all()
    assert F.energy_assumed(camp, table) == []


# ── batteries that follow the grid ─────────────────────────────────────────


FW = {
    "k_mw_per_hz": 5.0,
    "deadband_hz": 0.1,
    "delay_s": 0.1,
    "ramp_mw_per_s": 10.0,
    "p_limit_mw": 5.0,
}


def follower(p0, model="fixed", out=math.inf, into=math.inf):
    fw = {"fw": FW} if model == "gfl_fw" else {}
    lo, hi = (-10.0, 10.0) if fw else (min(p0, 0.0), max(p0, 0.0))
    return F.Unit("Q", model, p0, 10.0, 11.0, lo, hi, e_out=out, e_in=into, **fw)


def pq_campus(control="gfl_pq"):
    """BESS1 follows the grid; GEN1 alone forms the island."""
    s = spec_(former=False)
    if control == "gfl_pf":
        s["campus"]["units"]["BESS1"]["island"]["control"] = control
        s["campus"]["units"]["BESS1"]["island"]["cos_phi"] = t(1.0)
    return build_campus(s)


@pytest.mark.parametrize(
    "p0, kw, state", [(6.0, {"out": 0.02}, "empty"), (-6.0, {"into": 0.02}, "full")]
)
def test_a_battery_on_a_fixed_power_stops_when_its_energy_ends(p0, kw, state):
    """0.02 MWh at 6 MW last 12 s. Then 6 MW are lost on 2 x 5 MW/Hz: 0.6 Hz."""
    units = [genset(), held(), follower(p0, **kw)]
    tr, row = event(units, 0.0)
    at, what = tr.batteries["Q"]
    assert what == state and at == pytest.approx(12.0, abs=0.01)
    assert tr.lasts_min == pytest.approx(0.2, abs=0.001)
    assert tr.dp["Q"][-1] == -p0
    assert tr.df[-1] == pytest.approx(-math.copysign(0.6, p0), abs=0.01)
    assert "battery Q" in str(row["note"]) + str(row["binding"])


@pytest.mark.parametrize("p0", [6.0, -6.0])
def test_a_fixed_power_the_energy_covers_changes_nothing(p0):
    with_, _ = event([genset(), held(), follower(p0, out=50.0, into=50.0)], 1.0)
    without, _ = event([genset(), held()], 1.0)
    assert with_.batteries == {} and math.isnan(with_.lasts_min)
    assert with_.df[-1] == pytest.approx(without.df[-1], abs=1e-12)


def test_a_fixed_power_that_ends_within_the_hour_is_named_with_its_minutes():
    """3 MWh at 6 MW: 30 minutes, after the event has settled."""
    tr, row = event([genset(), held(), follower(6.0, out=3.0)], 1.0)
    assert tr.batteries == {} and tr.lasts_min == pytest.approx(30.0, abs=0.1)
    assert F._ends("Q", "empty") in row["note"]


@pytest.mark.parametrize(
    "p0, kw", [(6.0, {"out": math.nan}), (-6.0, {"into": math.nan})]
)
def test_a_fixed_power_of_unknown_energy_is_not_checked(p0, kw):
    _, row = event([genset(), held(), follower(p0, **kw)], 1.0)
    assert (
        row["ok"] is None
        and "battery Q: its stored energy is not known" in row["binding"]
    )


def test_a_frequency_watt_battery_that_runs_empty_is_named_and_gets_no_cut():
    """
    6 MW from 0.02 MWh: under 12 s, since it gives more as the frequency falls.
    Its 6 MW and the event's 1 MW are more than the genset's 5 MW of room.
    """
    tr, row = event([genset(), follower(6.0, "gfl_fw", out=0.02)], 1.0)
    at, what = tr.batteries["Q"]
    assert what == "empty" and 5.0 < at < 12.0
    assert tr.lasts_min == pytest.approx(at / 60.0)
    assert F.failed(row["ok"]) and "battery Q runs empty" in row["binding"]
    no_cut, done = F.no_cut_for(tr, "x")
    assert done and F.ENERGY_NOT_A_CUT in no_cut[0][2]


@pytest.mark.parametrize(
    "dp, kw, state",
    [
        (3.0, {"out": 0.0}, "empty"),
        (-3.0, {"into": 0.0}, "full"),
        (-3.0, {"out": 0.0}, None),  # it may charge
        (3.0, {"into": 0.0}, None),  # it may give
        (0.5, {"out": 0.0}, None),  # 0.05 Hz, within its deadband: not asked
    ],
)
def test_a_frequency_watt_battery_is_named_only_when_asked_for_what_it_lacks(
    dp, kw, state
):
    tr, _ = event([genset(), held(), follower(0.0, "gfl_fw", **kw)], dp)
    assert tr.batteries.get("Q", (0.0, None))[1] == state


@pytest.mark.parametrize("control", ["gfl_pq", "gfl_pf"])
def test_the_campus_counts_a_battery_on_a_fixed_power(control):
    """7.5 MW of load, GEN1 at 4 MW, BESS1 at 3.5 MW with 18 s of energy; it must last 20 s."""
    camp = pq_campus(control)
    camp.units.at["BESS1", "e_mwh"] = 1.0
    hourly_ = rows_(load=7.5, pv=0.0, gen=4.0, bess=3.5).assign(period=2030, hour=0)
    iu = _table(unit_id=["BESS1"], energy_out_mwh=[0.0175], energy_in_mwh=[5.0])
    rows, urows, units, _ = F._hour_units(camp, hourly_, iu, 2030, 0)
    u = next(u for u in units if u.name == "BESS1")
    assert (u.model, u.p0, u.e_out, u.e_in) == ("fixed", 3.5, 0.0175, math.inf)
    assert "BESS1" in {u.name for u in F._sweep_units(camp, rows, urows)}
    ev = F.campus_frequency_study(
        camp, hourly_, [(2030, 0)], island_unit_hourly=iu
    ).events
    e2 = ev[ev["event"] == "E2"].iloc[0]
    assert F.failed(e2["ok"]) and "battery BESS1 runs empty after 18 s" in e2["binding"]


def test_a_battery_on_a_fixed_power_that_stands_still_is_no_unit():
    hourly_ = rows_(load=12.0, pv=6.0, gen=6.0, bess=0.0).assign(period=2030, hour=0)
    iu = _table(unit_id=["BESS1"], soc_start_mwh=[math.nan])
    _, _, units, _ = F._hour_units(pq_campus(), hourly_, iu, 2030, 0)
    assert "BESS1" not in {u.name for u in units}


def test_the_island_does_not_start_on_a_fixed_power_an_empty_battery_does_not_have():
    """GEN1 (10 MW) takes over the 6 MW: 12 MW is more than it has; with energy it carries 6."""
    camp = pq_campus()
    rows = rows_(load=12.0, pv=0.0, gen=6.0, bess=6.0)
    _, _, units, _ = F._hour_units(
        camp, rows.assign(period=2030, hour=0), None, 2030, 0
    )
    assert F._island_start(camp, rows, units, set(), False)[0].viable
    none = [
        dataclasses.replace(u, e_out=0.0) if u.name == "BESS1" else u for u in units
    ]
    assert not F._island_start(camp, rows, none, set(), False)[0].viable
