"""UX review N8 (decision C, landing 1): the island rows' missing-MW hint reaches a Guided user.

`_diagnose_infeasibility` already says "the largest load step is 10.00 MW … 3.00 MW is missing" on
an infeasible island-rows solve, but only in the solver log. The hub study's failed ens_solve reason
(which Goal prints as "The last study failed: …") did not carry it. One pure helper,
`island_shortfalls(facts)`, is the single source for both the log line and the reason.
"""
from __future__ import annotations

import queue
import threading

import pandas as pd
import pytest

from services.adequacy import eh_study as S
from services.adequacy.island_survival import FAILS, SURVIVES, survival
from services.solver import island as isl
from services.solver.diagnostics import _diagnose_infeasibility
from services.solver_service import SolverConfig
from tests.test_island_rows import _a, _genset, _hub, _seamless, _units


def _short_hub():
    """10 MW load, the BESS capped at 7 MW, a cold 6 MW genset: E2 (the 10 MW step) is 3 MW short."""
    n = _hub(load=10.0, gensets=[("g", 6.0)])
    n.storage_units.at["bess", "p_nom_max"] = 7.0
    return n


def _island():
    return _seamless(_units(gensets={"g": _genset(p_min_pu=_a(0.3))}))


def test_island_shortfalls_is_pure_and_lists_only_the_rows_that_are_short():
    facts = {"events": [
        {"row": "Island-e2-up", "step_mw": 10.0, "gfm_mw": 7.0, "genset_mw": 0.0},
        {"row": "Island-n1-up", "step_mw": 4.0, "gfm_mw": 7.0, "genset_mw": 0.0}]}
    assert isl.island_shortfalls(facts) == [
        {"row": "Island-e2-up", "step_mw": 10.0, "reach_mw": 7.0, "missing_mw": 3.0,
         "gfm_mw": 7.0, "genset_mw": 0.0}]
    assert isl.island_shortfalls({"events": [{"row": "r", "step_mw": 1.0, "gfm_mw": 5.0, "genset_mw": 0.0}]}) == []
    assert isl.island_shortfalls({}) == [] and isl.island_shortfalls(None) == []


def _step_hub(step):
    """A battery of 7 MW and 20 MW of supply on the site, no import: ``step`` MW of load at hour 1, 1 MW at the others."""
    n = _hub(load=1.0)
    n.add("Generator", "own", bus="site", p_nom=20.0)
    n.loads_t.p_set["load"] = pd.Series([1.0, step, 1.0, 1.0], index=n.snapshots)
    n.storage_units.loc["bess", ["p_nom_min", "p_nom_max"]] = 7.0
    n.loads.loc["crit", "p_set"] = 0.001      # without critical load the survival check checks nothing
    return n


def _built(n):
    """``n`` solved without the island rows, so that the survival check has a plan to judge."""
    assert n.optimize(solver_name="highs") == ("ok", "optimal")
    return n


def test_a_charging_battery_reaches_from_its_charging_to_its_full_output():
    """Issue 07: 7 MW that charge at 3 MW pick up the 10 MW step, which the solve proves; at p_min_pu -1 the most
    is 14 MW. The survival check may not call that plan short."""
    n = _step_hub(10.0)
    status = n.optimize(solver_name="highs", extra_functionality=isl.island_extra_functionality(_seamless(_units())))
    assert status == ("ok", "optimal")
    assert n.storage_units_t.p["bess"].iloc[1] <= -3.0 + 1e-6
    assert n._island_facts["events"][0]["gfm_mw"] == pytest.approx(14.0)
    assert isl.island_shortfalls(n._island_facts) == []
    out = survival(n, _seamless(_units()))
    assert out["state"] == SURVIVES and out["shortfalls"] == []


def test_one_mw_over_the_reach_fails_and_says_how_far_the_battery_reaches():
    out = survival(_built(_step_hub(15.0)), _seamless(_units()))
    assert out["state"] == FAILS
    (sh,) = out["shortfalls"]
    assert sh["sentence"] == (
        "the largest load step is 15.00 MW, but the units that can form the island can pick up at most 14.00 MW at "
        "once: grid-forming batteries 14.00 MW (from full charging to full output), running generators 0.00 MW. 1.00 MW is "
        "missing.")


def test_the_reach_takes_the_lowest_p_min_pu_of_the_period():
    n = _step_hub(10.0)
    n.storage_units_t.p_min_pu["bess"] = pd.Series([-0.2, -0.5, -0.2, -0.2], index=n.snapshots)
    n.optimize(solver_name="highs", extra_functionality=isl.island_extra_functionality(_seamless(_units())))
    assert n._island_facts["events"][0]["gfm_mw"] == pytest.approx(10.5)


def test_an_infeasible_plan_between_idle_and_full_charging_names_the_hour_it_misses():
    """10 MW in every hour: the 7 MW battery cannot charge all day, so the plan fails, and the reason still says what
    is missing."""
    n = _step_hub(10.0)
    n.loads_t.p_set["load"] = pd.Series(10.0, index=n.snapshots)
    out = survival(_built(n), _seamless(_units()))
    assert out["state"] == FAILS
    assert "works only in hours when the batteries charge at 3.00 MW or more in total" in out["reason"]


def test_the_log_line_comes_from_the_helper():
    """7 MW idle is short of the 10 MW step; charging, the battery can give up to 14 MW, which the line does not deny."""
    n = _short_hub()
    status, cond = n.optimize(solver_name="highs",
                              extra_functionality=isl.island_extra_functionality(_island()))
    assert "infeasible" in str(cond).lower()
    log: queue.SimpleQueue = queue.SimpleQueue()
    _diagnose_infeasibility(n, None, log)
    text = " ".join(log.get() for _ in range(log.qsize()))
    assert ("[INFEASIBLE]   • Island-e2-up: the largest load step is 10.00 MW, but the units that can "
            "form the island pick up only 7.00 MW at once while the batteries are idle: grid-forming batteries 7.00 MW, "
            "running generators 0.00 MW. The plan works only in hours when the batteries charge at 3.00 MW or more in "
            "total. Raise the “Largest size” of a grid-forming battery, "
            "or commit or add a generator.") in text


def test_a_failed_ens_solve_names_the_missing_mw_in_its_reason(monkeypatch):
    """The study path: `_stage_ens_solve` -> `run_simulation` solves `st.network` with the island rows,
    and the failure reason says which row is short and by how much (appended, the ENS wording stays)."""
    monkeypatch.setattr(isl, "load_project_island", lambda *a, **k: _island())
    n = _short_hub()
    st = S._Study(cfg=SolverConfig(island_constraints=True), network=n, lock=threading.RLock(),
                  stop_event=threading.Event(), log_queue=queue.SimpleQueue(), solves=0, records=[],
                  sections={}, failed_reason=None)
    S._stage_ens_solve(st)
    reason = st.failed_reason
    assert reason and "infeasible" in reason
    assert "the pack's ENS target cannot be met" in reason                       # the old wording stays
    assert "Island-e2-up: the largest load step is 10.00 MW" in reason
    assert "only 7.00 MW" in reason and "charge at 3.00 MW or more" in reason


def test_without_island_facts_the_reason_is_unchanged_byte_for_byte():
    """A plain infeasible study (no island rows): exactly the old reason."""
    n = _hub(load=10.0)
    n.links.at["imp", "p_nom"] = 1.0                  # 1 MW of supply for a 10 MW load: infeasible
    n.storage_units.at["bess", "p_nom_max"] = 1.0
    st = S._Study(cfg=SolverConfig(), network=n, lock=threading.RLock(), stop_event=threading.Event(),
                  log_queue=queue.SimpleQueue(), solves=0, records=[], sections={}, failed_reason=None)
    S._stage_ens_solve(st)
    assert st.failed_reason == ("ens_solve warning:infeasible — the pack's ENS target cannot be met "
                                "by this network under the pack overlay")


def test_an_idle_battery_short_of_droop_is_told_that_its_power_would_do():
    """Charging, the battery holds the step; idle, its 10 MW are enough, but not what it gives within the band."""
    event = {"row": "Island-e2-up", "step_mw": 8.0, "gfm_mw": 9.0, "gfm_idle_mw": 5.0, "genset_mw": 0.0,
             "band_hz": 1.0, "power_mw": {"most": 20.0, "idle": 10.0}}
    assert isl.island_shortfalls({"events": [event]}) == []
    (short,) = isl.island_shortfalls({"events": [event]}, idle=True)
    assert short["idle"] and short["band_hz"] == 1.0
    text = isl.shortfall_line(short)
    assert "and the batteries are idle: grid-forming batteries 5.00 MW, running generators 0.00 MW" in text
    assert "Their rating would do; their droop is too large." in text and "Lower the “Frequency droop”" in text
