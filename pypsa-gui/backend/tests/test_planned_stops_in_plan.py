# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Planned stops of process units in the plan (task 83, PR 1b): the mask, its undo and the rows that hold a unit off."""

from __future__ import annotations

import time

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
    assert _starts(n) == _starts(base) + 1
    # The stock carries the contract through the stop, so the stop costs the start and nothing else.
    assert n.objective == pytest.approx(base.objective + 1000.0, rel=1e-6)


def _starts(n) -> int:
    return int((n.links_t.status["mill"].round().diff() > 0.5).sum())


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


# ── what a plan that holds no stop says, and who reads it ─────────────────


def test_a_design_is_held_back_by_a_stop_that_its_plan_does_not_hold():
    """GK A2 (14) point 4: with something held back no goal reads as reached (``contracts.target_state``)."""
    from services.integrated_design import contracts as C
    from services.integrated_design.engine import stops_not_in_plan

    n = _site(168)
    n.snapshot_weightings.loc[:, :] = 8760 / 168
    n, _ = _stopped(n, ("mill", 10, 20))
    (left,) = stops_not_in_plan(n)
    assert (left.id, left.effect) == ("planned_stops_0", C.WORSE)
    assert left.text == S.REPEATED.format("“mill”").rstrip(".")
    placed, _ = _stopped(_site(), ("mill", 10, 20))
    assert stops_not_in_plan(placed) == []


def test_a_copy_for_a_study_carries_the_stops_of_its_project(tmp_path):
    from services.adequacy import ram_inputs as R

    R.save_windows(tmp_path, 0, [{"component": "mill", "start_h": 10, "end_h": 20}, {"component": "supply", "start_h": 0, "end_h": 5}], lambda _w: None)  # fmt: skip
    copy = _site().copy()
    S.carry_from(copy, tmp_path)
    assert S.stops_of(copy) == {"mill": [(10, 20)]}
    assert (
        R.maintenance_note(tmp_path, R.process_units(copy))
        == "1 maintenance window stored, not modelled here"
    )
    assert (
        R.maintenance_note(tmp_path)
        == "2 maintenance windows stored, not modelled here"
    )
    (tmp_path / R.MW_FILE).write_text("{not json")
    S.carry_from(copy, tmp_path)
    S.apply(copy)
    assert S.result_notes(copy) == [S.UNREADABLE] and S.placed(copy) == {}
    S.carry_from(copy, None)
    assert S.stops_of(copy) == {}


@pytest.mark.parametrize("stop", [(8750, 8760), (0, 10), (59 * 24 - 5, 59 * 24 + 5)])
def test_the_plan_and_the_product_simulation_stop_the_same_hours(stop):
    """An hourly year, a stop at the turn of the year and one over the night to 1 March (GK A2 (14) point 5)."""
    from services.adequacy.product_system import read_system

    n = _site(8760, p_nom_extendable=False)
    n.snapshot_weightings.loc[:, :] = 1.0
    window = Window("mill", *stop)
    system = read_system(n, windows=[window])
    mill = next(f for f in system.flows if f.machine == "link:mill")
    n, _ = _stopped(n, ("mill", *stop))
    assert np.flatnonzero(S.placed(n)["mill"]).tolist() == np.flatnonzero(mill.high == 0.0).tolist() == list(range(*stop))  # fmt: skip


def test_a_leap_year_reads_29_february_as_28_february_in_both():
    from services.adequacy.product_system import read_system

    n = _site(8784, start="2028-01-01")
    n.snapshot_weightings.loc[:, :] = 8760 / 8784
    stop = (58 * 24, 59 * 24)  # 28 February of the 365-day year
    system = read_system(n, windows=[Window("mill", *stop)])
    mill = next(f for f in system.flows if f.machine == "link:mill")
    n, _ = _stopped(n, ("mill", *stop))
    both_days = list(range(58 * 24, 60 * 24))
    assert np.flatnonzero(S.placed(n)["mill"]).tolist() == both_days
    assert np.flatnonzero(mill.high == 0.0).tolist() == both_days


def test_a_design_reads_the_stops_of_its_folder_before_any_solve(tmp_path):
    from services.adequacy import ram_inputs as R
    from services.integrated_design.engine import stops_not_in_plan

    n = _site(168)
    n.snapshot_weightings.loc[:, :] = 8760 / 168
    n.meta[S.NOT_PLACED_KEY] = ["left by an older solve"]
    assert stops_not_in_plan(n, tmp_path) == []
    R.save_windows(tmp_path, 0, [{"component": "mill", "start_h": 10, "end_h": 20}], lambda _w: None)  # fmt: skip
    (left,) = stops_not_in_plan(n, tmp_path)
    assert left.text == S.REPEATED.format("“mill”").rstrip(".")
    assert "mill" not in n.links_t.p_max_pu.columns


def test_a_queued_capture_and_a_study_snapshot_hold_the_stops(tmp_path):
    import shutil

    from services import solve_capture
    from services.adequacy import ram_inputs as R
    from services.adequacy.front_runner import _snapshot_sidecars

    R.save_windows(tmp_path, 0, [{"component": "mill", "start_h": 10, "end_h": 20}], lambda _w: None)  # fmt: skip
    assert R.MW_FILE in solve_capture.solve_inputs()
    snap, digests = _snapshot_sidecars(tmp_path)
    try:
        assert S.fingerprint_part(_site(), snap) == S.fingerprint_part(
            _site(), tmp_path
        )
        assert R.MW_FILE not in digests
    finally:
        shutil.rmtree(snap)


def test_a_solve_records_the_stops_it_read_and_whole_steps_holds_nothing_back(tmp_path):
    from services.adequacy import ram_inputs as R
    from services.integrated_design.engine import stops_not_in_plan

    def save(end):
        R.save_windows(tmp_path, 0, [{"component": "mill", "start_h": 10, "end_h": end}], lambda _w: None)  # fmt: skip

    save(20)
    n = _site(168)
    S.carry_from(n, tmp_path)
    before = S.fingerprint_part(n, tmp_path)
    S.apply(n)()
    (tmp_path / R.MW_FILE).unlink()  # the second save starts a new file
    save(30)  # saved while the solve ran
    with S.as_read(n):
        assert S.fingerprint_part(n, tmp_path) == before
    assert S.fingerprint_part(n, tmp_path) != before
    n.meta[S.NOT_PLACED_KEY] = [S.WHOLE_STEPS]
    assert stops_not_in_plan(n) == []


def test_a_site_without_process_units_has_no_stops_even_where_the_file_was_unreadable():
    n = _site()
    n.links["eh_process"] = False
    n.meta[S._CARRIED_KEY] = "cannot be read"
    assert S.stops_of(n) == {}


def test_without_a_folder_or_carried_windows_there_are_no_stops(monkeypatch):
    monkeypatch.setattr(S, "_folder", lambda: None)
    assert S.stops_of(_site()) == {}


def test_a_file_cannot_bring_a_stop_that_no_page_shows():
    """``n.meta`` is saved with a network and comes in with an imported project."""
    n = _site()
    n.meta["planned_stop_windows"] = [["mill", 10, 40]]
    n.meta["planned_stops_placed"] = {"mill": [str(n.snapshots[0])]}
    assert S.placed(n) == {}
    undo = S.apply(n)
    assert "mill" not in n.links_t.p_max_pu.columns
    undo()
    for odd in ("nope", [["mill", float("inf"), "x"]], {"by": "someone", "value": 1}):
        n.meta["planned_stop_windows"] = odd
        S.apply(n)()


@pytest.mark.parametrize(
    "saved",
    [5, "a text", [5], ["x" * 601], ["a", "b", "c", "d"], [chr(0xD800)], {}, []],
)
def test_a_saved_line_that_apply_did_not_write_still_says_not_placed(saved):
    n = _site()
    n.meta[S.NOT_PLACED_KEY] = saved
    assert S.result_notes(n) == [S.UNREADABLE]


def test_many_stops_over_a_full_year_are_matched_quickly():
    n = _site(8760)
    for i in range(9):
        n.add("Link", f"mill{i}", bus0="site", bus1="concentrate", p_nom=1.0, efficiency=10.0, eh_process=True)  # fmt: skip
    units = ["mill"] + [f"mill{i}" for i in range(9)]
    start = time.perf_counter()
    n, undo = _stopped(n, *((u, 0, 8760) for u in units))
    assert len(S.causes(n)) == 10
    assert time.perf_counter() - start < 5.0  # each with each took over 15 s
    undo()
