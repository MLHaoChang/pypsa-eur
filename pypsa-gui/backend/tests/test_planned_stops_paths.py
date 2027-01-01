# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Planned stops of process units reach the plan on the paths of ``run_simulation`` (task 83, PR 1b)."""

from __future__ import annotations

import queue
import threading

import pandas as pd
import pytest

from services.adequacy import planned_stops as S
from services.adequacy.ram_inputs import Window
from services.solver_service import SolverConfig, run_simulation
from tests.test_planned_stops_in_plan import _site


def _run(n, **cfg) -> tuple:
    _run.log = queue.SimpleQueue()
    return run_simulation(
        SolverConfig(**cfg),
        n,
        threading.Lock(),
        threading.Event(),
        _run.log,
        state_update=lambda **kw: None,
    )


def _causes() -> list[str]:
    """The lines of the last run's log that name a planned stop as a possible cause."""
    out = []
    while not _run.log.empty():
        line = str(_run.log.get())
        if "[PLANNED STOP]" in line:
            out.append(line)
    return out


def _with_stop(hours: int = 72, stop=(20, 30), **unit):
    n = _site(hours, **unit)
    S.carry(n, [Window("mill", *stop)])
    return n


def _restored(n) -> bool:
    return "mill" not in n.links_t.p_max_pu.columns and "mill" not in n.links_t.p_min_pu.columns and S.placed(n) == {}  # fmt: skip


def test_the_full_solve_stops_the_mill_and_leaves_the_series_as_they_were():
    n = _with_stop()
    status, condition = _run(n)
    assert status in ("ok", "optimal"), condition
    p = n.links_t.p0["mill"]
    assert p.iloc[20:30].abs().max() == pytest.approx(0.0, abs=1e-9)
    assert p.drop(n.snapshots[20:30]).max() > 0.0
    assert _restored(n) and S.result_notes(n) == []


def test_without_a_stop_the_plan_is_the_one_it_was():
    plain, same = _site(), _site()
    S.carry(same, [])
    assert _run(plain)[0] in ("ok", "optimal") and _run(same)[0] in ("ok", "optimal")
    pd.testing.assert_series_equal(plain.links_t.p0["mill"], same.links_t.p0["mill"])
    assert plain.objective == pytest.approx(same.objective, rel=1e-12)


def test_a_stop_that_crosses_two_windows_of_a_rolling_solve():
    """Windows of 24 h: the stop runs from hour 20 to hour 30 (GK A2 (14) point 8)."""
    n = _with_stop()
    status, condition = _run(
        n, solve_strategy="rolling", rolling_horizon=24, rolling_overlap=0
    )
    assert status in ("ok", "optimal"), condition
    p = n.links_t.p0["mill"]
    assert p.iloc[20:30].abs().max() == pytest.approx(0.0, abs=1e-9)
    assert p.iloc[:20].max() > 0.0 and p.iloc[30:].max() > 0.0
    assert _restored(n)


def test_a_unit_with_on_and_off_is_off_in_the_stop_on_the_full_solve():
    limits = dict(committable=True, p_min_pu=0.4, min_up_time=24, start_up_cost=1000.0)
    n = _with_stop(stop=(30, 40), **limits)
    status, condition = _run(n)
    assert status in ("ok", "optimal"), condition
    assert n.links_t.status["mill"].iloc[30:40].abs().max() == pytest.approx(
        0.0, abs=1e-9
    )
    assert n.links_t.p0["mill"].iloc[30:40].abs().max() == pytest.approx(0.0, abs=1e-9)
    assert _restored(n)


def test_a_stop_inside_a_running_time_that_has_to_be_kept_cannot_be_solved():
    """The mill runs as the plan begins and has to for 24 h; a stop from hour 20 breaks that. The plan is refused, the
    rows are not relaxed, and the stop is named as the possible cause (GK A2 (14), Q2)."""
    limits = dict(committable=True, p_min_pu=0.4, min_up_time=24, start_up_cost=1000.0)
    n = _with_stop(stop=(20, 30), **limits)
    status, condition = _run(n)
    assert (status, condition) == ("warning", "infeasible")
    assert _restored(n)
    said = _causes()
    assert len(said) == 1 and "“mill”" in said[0]
    assert "2030-01-01 20:00" in said[0] and "2030-01-02 05:00" in said[0]


def test_a_plan_that_is_solved_names_no_stop_as_a_cause():
    assert _run(_with_stop())[0] in ("ok", "optimal")
    assert _causes() == []


def test_the_series_come_back_after_a_solve_that_fails():
    """A contract that nothing can fill while the mill stands: no stock, no other unit."""
    n = _with_stop()
    n.remove("Store", "stockpile")
    n.remove("Link", "conveyor")
    status, _condition = _run(n)
    assert status not in ("ok", "optimal")
    assert _restored(n)
    assert len(_causes()) == 1


def test_the_stop_changes_no_load_series_only_what_the_mill_draws():
    """GK A2 (14) point 6: the demand frame the electricity views read is the loads', and a stop leaves it alone;
    what falls is the mill's own draw in the solved plan."""
    from services.adequacy.demand import demand_frame_for

    plain, n = _site(), _with_stop()
    assert _run(plain)[0] in ("ok", "optimal") and _run(n)[0] in ("ok", "optimal")
    cfg = SolverConfig()
    pd.testing.assert_frame_equal(
        demand_frame_for(n, cfg, demand_scaled_in_place=False),
        demand_frame_for(plain, cfg, demand_scaled_in_place=False),
    )
    draw, before = n.links_t.p0["mill"], plain.links_t.p0["mill"]
    assert draw.iloc[20:30].abs().max() == pytest.approx(0.0, abs=1e-9)
    assert before.iloc[20:30].sum() > 0.0 or before.sum() == pytest.approx(draw.sum())
