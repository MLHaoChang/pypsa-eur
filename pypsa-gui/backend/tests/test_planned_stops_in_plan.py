# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Planned stops of process units in the plan (task 83, PR 1b): the mask, its undo and the rows that hold a unit off."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import planned_stops as S
from services.adequacy.ram_inputs import Window


def _site(
    hours: int = 72, start: str = "2030-01-01", freq: str = "h", **unit
) -> pypsa.Network:
    """A mill of 10 MW that makes 10 t/MWh for a contract it can fill at any time from a stock."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range(start, periods=hours, freq=freq))
    n.add("Carrier", ["AC", "ore"])
    n.add("Bus", "site", carrier="AC")
    n.add("Bus", "concentrate", carrier="ore", unit="t")
    n.add("Generator", "supply", bus="site", p_nom=50.0, marginal_cost=10.0)
    n.add("Link", "mill", bus0="site", bus1="concentrate", p_nom=10.0, efficiency=10.0, eh_process=True, **unit)  # fmt: skip
    n.add(
        "Link", "conveyor", bus0="site", bus1="concentrate", p_nom=10.0, efficiency=10.0
    )
    n.links.loc["conveyor", "marginal_cost"] = 500.0
    n.add("Store", "stockpile", bus="concentrate", e_nom=1e6, e_cyclic=True)
    n.add("Load", "contract", bus="concentrate", p_set=50.0)
    return n


def _stopped(n, *windows) -> tuple:
    S.carry(n, [Window(*w) for w in windows])
    return n, S.apply(n)


def test_the_stop_is_on_its_snapshots_and_the_undo_gives_all_back():
    n = _site()
    before = (n.links_t.p_max_pu.copy(), n.links_t.p_min_pu.copy())
    n, undo = _stopped(n, ("mill", 10, 20))
    assert np.flatnonzero(n.links_t.p_max_pu["mill"] == 0.0).tolist() == list(
        range(10, 20)
    )
    assert n.links_t.p_max_pu["mill"].drop(n.snapshots[10:20]).eq(1.0).all()
    assert n.links_t.p_min_pu["mill"].eq(0.0).all()
    assert S.placed(n)["mill"].nonzero()[0].tolist() == list(range(10, 20))
    assert "conveyor" not in n.links_t.p_max_pu.columns
    undo()
    undo()
    pd.testing.assert_frame_equal(n.links_t.p_max_pu, before[0])
    pd.testing.assert_frame_equal(n.links_t.p_min_pu, before[1])
    assert S.placed(n) == {} and S.result_notes(n) == []


def test_a_series_that_is_lower_already_stays_and_comes_back_exactly():
    n = _site(p_min_pu=0.3)
    own = pd.Series(np.linspace(0.2, 0.9, 72), n.snapshots)
    n.links_t.p_max_pu["mill"] = own
    n, undo = _stopped(n, ("mill", 10, 20))
    got = n.links_t.p_max_pu["mill"]
    assert got.iloc[10:20].eq(0.0).all()
    np.testing.assert_array_equal(
        got.drop(n.snapshots[10:20]), own.drop(n.snapshots[10:20])
    )
    low = n.links_t.p_min_pu["mill"]
    assert low.iloc[10:20].eq(0.0).all() and low.drop(n.snapshots[10:20]).eq(0.3).all()
    undo()
    pd.testing.assert_series_equal(n.links_t.p_max_pu["mill"], own, check_names=False)
    assert "mill" not in n.links_t.p_min_pu.columns


def test_only_process_units_are_stopped_and_no_window_changes_nothing():
    n, undo = _stopped(_site(), ("conveyor", 10, 20), ("supply", 0, 5))
    assert n.links_t.p_max_pu.empty and S.placed(n) == {}
    undo()
    n, undo = _stopped(_site())
    assert n.links_t.p_max_pu.empty and S.result_notes(n) == []


def test_the_dates_place_the_stop_not_the_position():
    n, _ = _stopped(_site(start="2030-03-01"), ("mill", 59 * 24 + 5, 59 * 24 + 8))
    assert np.flatnonzero(S.placed(n)["mill"]).tolist() == [5, 6, 7]


def test_a_step_that_the_stop_touches_is_out_in_full_and_the_plan_says_so():
    n = _site(36, freq="2h")
    n.snapshot_weightings.loc[:, :] = 2.0
    n, _ = _stopped(n, ("mill", 11, 13))
    assert np.flatnonzero(S.placed(n)["mill"]).tolist() == [5, 6]
    assert S.result_notes(n) == [S.WHOLE_STEPS]


def test_hours_that_stand_for_the_year_get_no_stop_and_the_plan_says_so():
    n = _site(168)
    n.snapshot_weightings.loc[:, :] = 8760 / 168
    n, undo = _stopped(n, ("mill", 10, 20))
    assert n.links_t.p_max_pu.empty and S.placed(n) == {}
    assert S.result_notes(n) == [S.REPEATED.format("“mill”")]
    undo()
    assert S.result_notes(n) == [S.REPEATED.format("“mill”")]  # it stays with the plan
    S.carry(n, [])
    S.apply(n)
    assert S.result_notes(n) == []  # and goes with the next one that has nothing to say


def test_without_dates_no_stop_is_placed_and_the_plan_says_so():
    n = _site()
    n.set_snapshots(range(72))
    n, _ = _stopped(n, ("mill", 10, 20))
    assert (
        S.placed(n) == {}
        and "no dates" in S.result_notes(n)[0]
        and "“mill”" in S.result_notes(n)[0]
    )


def _solve(n) -> pypsa.Network:
    undo = S.apply(n)
    try:
        status, condition = n.optimize(
            solver_name="highs", extra_functionality=S.wrap_lp(n, None)
        )
    finally:
        undo()
    assert (status, condition) == ("ok", "optimal"), (status, condition)
    return n


def test_240_h_of_a_10_mw_mill_are_2400_mwh_less_from_it():
    """By hand: the mill would run all 480 h; the conveyor, which costs more, makes what the stop takes."""
    n = _site(480)
    n.loads.loc["contract", "p_set"] = 100.0
    base = _solve(n.copy())
    S.carry(n, [Window("mill", 100, 340)])
    with_stop = _solve(n)
    assert base.links_t.p0["mill"].sum() == pytest.approx(4800.0)
    assert with_stop.links_t.p0["mill"].sum() == pytest.approx(2400.0)
    assert with_stop.links_t.p0["mill"].iloc[100:340].abs().max() == pytest.approx(
        0.0, abs=1e-9
    )
    assert with_stop.links_t.p_max_pu.empty  # undone before anything could save it


def test_a_unit_with_on_and_off_is_off_in_the_stop_and_pays_its_start():
    """GK A2 (14) point 1: 72 h, 10 MW, stop of 10 h, minimum load 0.4, 24 h running time, 1,000 EUR a start."""
    limits = dict(committable=True, p_min_pu=0.4, min_up_time=24, start_up_cost=1000.0)
    base = _solve(_site(**limits))
    n = _site(**limits)
    S.carry(n, [Window("mill", 30, 40)])
    n = _solve(n)
    status = n.links_t.status["mill"].round().astype(int)
    assert np.flatnonzero(status == 0).tolist() == list(range(30, 40))
    starts = lambda x: int((x.links_t.status["mill"].round().diff() > 0.5).sum())  # noqa: E731
    assert starts(n) == starts(base) + 1
    paid = lambda x: (
        float(x.links_t.start_up["mill"].round().sum())
        if "mill" in x.links_t.get("start_up", pd.DataFrame()).columns
        else None
    )  # noqa: E731
    if paid(n) is not None:
        assert paid(n) == paid(base) + 1


def test_a_unit_with_ramps_comes_down_before_the_stop_and_starts_again():
    """GK A2 (14) point 2."""
    limits = dict(committable=True, p_min_pu=0.4, min_up_time=4, ramp_limit_up=0.1, ramp_limit_down=0.1,
                  ramp_limit_start_up=0.4, ramp_limit_shut_down=0.4)  # fmt: skip
    n = _site(**limits)
    S.carry(n, [Window("mill", 30, 40)])
    n = _solve(n)
    p = n.links_t.p0["mill"]
    assert p.iloc[30:40].abs().max() == pytest.approx(0.0, abs=1e-9)
    assert p.iloc[29] <= 4.0 + 1e-6 and p.iloc[40] <= 4.0 + 1e-6
    assert p.iloc[:20].max() > 4.0 and p.iloc[50:].max() > 4.0
