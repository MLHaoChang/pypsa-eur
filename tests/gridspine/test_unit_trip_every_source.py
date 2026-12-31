"""
The unit trip (E3) tries every source and the worst one decides
(offgrid-running-diesels issue 02).

Losing a source that gives little power can be worse than losing the one that
gives most, because its response goes with it. Oracles: each trip run by hand
on the island's units; an order built from made-up outcomes. The campus is
``test_open_tie_running``'s: BESS1 (20 MW droop grid former), PV1, GEN1
(10 MW droop), DC_LOAD.
"""

import dataclasses
import math

import pandas as pd
import pytest

from gridspine.drivers import campus_study as D
from gridspine.static import frequency as F
from gridspine.static import gfm_tuning as T
from tests.gridspine.test_open_tie_running import (
    base,
    bess,
    build_campus,
    driver_run,
    genset,
    rows_,
    spec_,
    study,
    t,
)

#: GEN1 gives 9 MW and BESS1 1 MW. Without GEN1 the battery holds the island;
#: without the battery the frequency rises past the limit.
BATTERY_WORSE = dict(load=20.0, pv=10.0, gen=9.0, bess=1.0)
BOTH_HOLD = dict(load=18.0, pv=10.0, gen=7.0, bess=1.0)


def by_hand(camp, rows):
    """``{source: (ok, how near a limit, MW lost)}``, each trip run alone."""
    limits, req = F._limits(camp)
    window, eq = req["values"]["rocof_window_ms"], F.equipment(camp, 50.0)
    _, isl = F._island_start(
        camp,
        rows,
        F.units_from_campus(camp, rows, online=F.built(rows), cold=set()),
        set(),
        True,
    )
    out = {}
    for u in isl:
        if u.model in ("ups", "none", "fixed"):
            continue
        trip = F.unit_out(u, True)
        us = F._after_trip(isl, trip)
        tr = F.settled_run(
            us,
            lambda t, h, us=us, trip=trip: F.simulate(
                us, F.step(trip.mw), t_end=t, dt=h, f0=50.0
            ),
            20.0,
            1e-3,
        )
        m = F.metrics(tr, window)
        ok = F._judged(tr, m, limits, 50.0, eq)[0]
        out[u.name] = (ok, F.judge(m, limits, 50.0, eq).closest, trip.mw)
    return out


def e3(rows):
    camp, st = study(spec_(), rows)
    return camp, base(st).loc["E3"]


def test_the_loss_of_a_small_battery_fails_the_hour_that_the_largest_loss_passes():
    rows = rows_(**BATTERY_WORSE)
    camp, row = e3(rows)
    hand = by_hand(camp, rows)
    assert hand["GEN1"][0] is True and hand["BESS1"][0] is False  # the case itself
    assert hand["GEN1"][2] > hand["BESS1"][2]  # the genset loses more power
    assert (row["unit"], row["ok"]) == ("BESS1", False)
    assert row["dp_mw"] == pytest.approx(hand["BESS1"][2])
    assert "52 Hz" in row["binding"]  # the frequency rises, as by hand
    assert row["tried"] == "fails for 1 of 2 sources"


def test_where_every_trip_passes_the_one_nearest_a_limit_is_shown():
    rows = rows_(**BOTH_HOLD)
    camp, row = e3(rows)
    hand = by_hand(camp, rows)
    assert {ok for ok, _, _ in hand.values()} == {True}
    nearest = max(hand, key=lambda n: hand[n][1])
    assert row["unit"] == nearest and row["ok"] is True
    assert row["tried"] == "fails for 0 of 2 sources"


def test_a_battery_that_charges_or_gives_nothing_is_tried_too():
    for mw in (0.0, -2.0):
        rows = rows_(load=18.0, pv=10.0, gen=8.0 - mw, bess=mw)
        camp, row = e3(rows)
        assert set(by_hand(camp, rows)) == {"BESS1", "GEN1"}
        assert row["tried"].endswith("of 2 sources")


@pytest.mark.parametrize(
    ("outcomes", "worst"),
    [
        # (name, ok, how near a limit, MW lost)
        ([("A", True, -0.1, 9.0), ("B", None, -0.9, 1.0), ("C", False, 0.2, 1.0)], "C"),
        (
            [("A", True, -0.1, 9.0), ("B", None, -0.9, 1.0)],
            "B",
        ),  # not judged before passed
        (
            [("A", False, 0.2, 9.0), ("B", False, 0.5, 1.0)],
            "B",
        ),  # further past the limit
        ([("A", True, -0.5, 9.0), ("B", True, -0.2, 1.0)], "B"),  # the smaller margin
        ([("A", True, -0.2, 1.0), ("B", True, -0.2, 9.0)], "B"),  # then the larger loss
        ([("B", True, -0.2, 9.0), ("A", True, -0.2, -9.0)], "A"),  # then the name
        ([("A", False, 0.2, 1.0), ("B", False, math.inf, 1.0)], "B"),  # a collapse
    ],
)
def test_the_order_is_failed_then_not_judged_then_passed(outcomes, worst):
    assert min(outcomes, key=lambda o: F.trip_order(*o[1:], o[0]))[0] == worst
    back = list(reversed(outcomes))
    assert min(back, key=lambda o: F.trip_order(*o[1:], o[0]))[0] == worst


def test_how_near_a_limit_counts_every_value_that_is_judged():
    """A rate of change at 90 % of its limit is nearer than a dip at 20 % of the room."""
    limits = {
        "transition": {"rocof_hz_per_s": 1.0, "f_min_hz": 47.5, "f_max_hz": 51.5},
        "steady_island": {"f_min_hz": 49.0, "f_max_hz": 51.0, "qss_band_hz": 0.5},
    }

    def m(rocof, nadir):
        return F.Metrics(
            rocof0_hz_per_s=rocof,
            rocof_window_hz_per_s=rocof,
            nadir_hz=nadir,
            t_nadir_s=1.0,
            df_qss_hz=0.0,
            t_return_s=1.0,
            saturated=set(),
            collapse=None,
            trip=None,
            window_ms=500.0,
        )

    steep, deep = F.judge(m(-0.9, -0.5), limits), F.judge(m(-0.1, -2.0), limits)
    assert (steep.ok, deep.ok) == (True, True)
    assert steep.closest == pytest.approx(-0.1)  # 0.9 against 1 Hz/s
    assert deep.closest == pytest.approx(-0.2)  # 2 of 2.5 Hz
    assert F.judge(m(-1.2, -0.5), limits).closest == pytest.approx(0.2)


def test_sources_that_are_alike_are_run_once_and_counted_each():
    twin = dataclasses.replace(genset(), name="H")
    trips = F.unit_trips([genset(), twin, bess(4.0)], True)
    assert [(t.name, names) for t, names in trips] == [("B", ["B"]), ("G", ["G", "H"])]
    assert F.unit_trips([F.Unit("U", "ups", 9.0, 9.0)], True) == []


def test_the_largest_trip_is_still_the_one_that_loses_most():
    assert F.largest_trip([genset(), bess(4.0)], True).name == "B"


def test_the_settings_search_checks_every_trip(tmp_path, monkeypatch):
    """The search runs on the stored row and on every other source's trip."""
    run = driver_run(tmp_path / "run", spec_(), rows_(**BOTH_HOLD))
    D.island_frequency_campus(run)
    seen = []

    def hold(c, item):
        row = item[0]
        seen.append((row["event"], row["unit"] if row["event"] == "E3" else None))
        return True, 0.0

    def search(cases, *a, **k):
        seen.extend(("case", c.key) for c in cases)
        return real(cases, *a, **k)

    real = T.recommend_gfm_settings
    monkeypatch.setattr(D, "_settings_hold", hold)
    monkeypatch.setattr(T, "recommend_gfm_settings", search)
    D.gfm_settings_campus(run)
    tripped = {u for e, u in seen if e == "E3"} | {
        key.rsplit(" ", 1)[-1] for e, key in seen if e == "case" and " E3 " in key
    }
    assert tripped == {"BESS1", "GEN1"}


def test_the_search_loses_what_each_source_gives_in_the_network_of_the_period():
    """TR2 is built for 2040: the losses, and so the units' output, differ by period."""
    s = spec_()
    s["campus"]["transformers"]["TR2"].update(build_year=t(2040), lifetime=t(50))
    camp = build_campus(s)
    hours = [(2030, 0), (2040, 0)]
    hourly = pd.concat([rows_(**BOTH_HOLD).assign(period=p, hour=h) for p, h in hours])
    st = F.campus_frequency_study(camp, hourly, hours, t_end=3.0, tie_open=hours)
    stored = st.events[st.events["event"] == "E3"]
    out = F.every_trip(camp, hourly, None, stored, {}, frozenset(hours))
    key = ["period", "unit"]
    lost, want = (x.set_index(key)["dp_mw"].sort_index() for x in (out, st.unit_trips))
    assert list(lost.index) == [(p, u) for p, _ in hours for u in ("BESS1", "GEN1")]
    assert want[2030].to_dict() != pytest.approx(want[2040].to_dict(), abs=1e-6)
    assert lost.to_dict() == pytest.approx(want.to_dict(), abs=1e-12)


def test_a_battery_must_last_as_long_as_the_slowest_trip_needs():
    """
    Every trip passes. GEN1's is nearest a limit and settles in 20 s; the
    battery's own needs 40 s, more than the 30 s the plan held.
    """
    s = spec_()
    units = s["campus"]["units"]
    units["GEN1"]["island"]["droop_pct"] = t(2.4)
    units["BESS1"]["island"]["droop_pct"] = t(8.0)
    rows = rows_(load=11.06, pv=1.15, gen=4.79, bess=5.12)
    _, st = study(s, rows)
    needs = st.unit_trips.set_index("unit")["must_last_s"]
    row = base(st).loc["E3"]
    assert row["ok"] is True and row["unit"] == "GEN1"  # the case itself
    assert (row["must_last_s"], needs["BESS1"]) == (20.0, 40.0)
    held = {"seconds": 30.0, "loss_mw": {"None": 1.0}}
    (short,) = F.reserve_short(held, st)
    assert (short["what"], short["needs"], short["enter"]) == (
        "battery_reserve_s",
        40.0,
        40.0,
    )
