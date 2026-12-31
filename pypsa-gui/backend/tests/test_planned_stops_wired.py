# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Each place that hands planned stops on is held by a test that calls it (task 83; SP18 on #3667)."""

from __future__ import annotations

import contextlib
import queue
import threading

import pandas as pd
import pytest

from services import solver_service
from services.adequacy import planned_stops as S
from services.adequacy import ram_inputs as R
from services.adequacy.ram_inputs import Window
from services.pypsa_service import PyPSAService
from services.results.asset_economics import compute_asset_economics
from services.solve_capture import capture
from services.workflow_tools import _network_input_fingerprint, _record_solve_inputs
from tests import test_planned_stops_fingerprint as fingerprint
from tests.test_planned_stops_in_plan import _site

COMMIT = dict(committable=True, p_min_pu=0.4)
ctx, _save = fingerprint.ctx, fingerprint._save


def test_a_capture_holds_the_saved_stops(ctx, tmp_path):
    _save(tmp_path, ("mill", 30, 40))
    assert R.MW_FILE in capture(ctx, tmp_path, None)["files"]


def test_a_stop_saved_while_the_solve_ran_is_not_recorded_as_solved(ctx, tmp_path):
    _save(tmp_path, ("mill", 30, 40))
    S.apply(ctx.network)()
    _save(tmp_path, ("mill", 30, 41))
    _record_solve_inputs(ctx.network, ctx.solver_state["solver_config"])
    recorded = ctx.network.meta["assistant_solve_exact_input_fingerprint"]
    assert recorded != _network_input_fingerprint(ctx, exact=True)


def test_a_private_study_solves_and_notes_the_stops_of_its_project(tmp_path):
    from services.adequacy.private_study import enter_private_study
    from services.project_context import ProjectContext

    _save(tmp_path, ("mill", 30, 40))
    n = _site()
    source = ProjectContext(network=n, storage_dir=tmp_path)
    with contextlib.ExitStack() as cleanup:
        private = enter_private_study(
            n, lock=threading.Lock(), source_ctx=source, cleanup=cleanup
        )
        assert S.stops_of(private.ctx.network) == {"mill": [(30, 40)]}
        # A stop of a process unit is in the plan, so no note counts it as left out.
        assert private.maintenance_note is None


def test_the_results_reading_notes_say_a_stop_was_not_placed():
    n = _site()
    n.set_snapshots(range(72))
    S.carry(n, [Window("mill", 30, 40)])
    S.apply(n)()

    def results(net, comp, attr, *_):
        return getattr(getattr(net, comp), attr)

    notes = compute_asset_economics(
        n, solver_service.SolverConfig(), result_df=results
    )["reading_notes"]
    assert set(S.result_notes(n)) <= set(notes) and S.result_notes(n)


def _rows(n, snapshots):
    n.optimize.create_model(snapshots=snapshots)
    S.status_rows(n, snapshots)
    return n.model.constraints[f"{S.ROW}-mill"].labels


def test_a_unit_built_in_steps_is_held_off(monkeypatch):
    n = _site(**COMMIT)
    n.links.rename(index={"mill": "mill@2030"}, inplace=True)
    off = (n.snapshots.hour == 5).astype(bool)
    monkeypatch.setattr(S, "placed", lambda _n: {"mill": off})
    assert _rows(n, n.snapshots).coords["name"].values.tolist() == ["mill@2030"]


def test_a_look_ahead_holds_the_stop_by_its_hours_not_its_positions():
    n = _site(**COMMIT)
    S.carry(n, [Window("mill", 30, 40)])
    undo = S.apply(n)
    try:
        held = _rows(n, n.snapshots[24:]).coords["snapshot"].values
    finally:
        undo()
    assert held.tolist() == n.snapshots[30:40].values.tolist()


def test_a_later_assumption_that_fails_leaves_no_stop_in_the_series(monkeypatch):
    n = _site()
    PyPSAService.set_network(n)
    S.carry(n, [Window("mill", 30, 40)])
    before = n.links_t.p_max_pu.copy()
    held = []

    def fails(network, *a, **kw):
        held.append(not network.links_t.p_max_pu.equals(before))
        raise RuntimeError("probe")

    monkeypatch.setattr(solver_service, "_apply_modelling_assumptions", fails)
    with contextlib.suppress(RuntimeError):
        solver_service.run_simulation(
            solver_service.SolverConfig(),
            n,
            PyPSAService.get_lock(),
            threading.Event(),
            queue.SimpleQueue(),
        )
    assert held == [True]
    assert n.links_t.p_max_pu.equals(before)


def test_the_checks_worker_processes_hold_the_stops_as_one_process_does(monkeypatch):
    from services.solver import process_uc as PU
    from tests.test_process_uc_year_base import _year_net

    n = _year_net()
    n.links.loc["hb", "start_up_cost"] = (
        1000.0  # staying "on" at no output saves a start
    )
    first = PU.YEAR_WINDOW_DAYS[0] * 24
    S.carry(n, [Window("hb", first + 26, first + 32)])
    undo = S.apply(n)
    results = {}
    try:
        relaxed = PU.relax_for_plan(n, solver_service.SolverConfig())
        n.optimize(solver_name="highs")
        relaxed()
        for workers in (1, 3):
            monkeypatch.setattr(PU, "check_workers", lambda w=workers: w)
            check = PU.binary_check(n, solver_service.SolverConfig())
            assert check["workers"] == workers and check["status"] == "ok"
            results[workers] = [r["cost_bin"] for r in check["periods"]]
    finally:
        undo()
    assert results[3] == pytest.approx(results[1], rel=1e-3)


def test_two_periods_are_checked_the_same_in_one_and_in_two_processes(monkeypatch):
    from services.solver import process_uc as PU

    n = _site(24, **COMMIT, start_up_cost=1000.0)
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], n.snapshots]))
    n.investment_periods = [2030, 2040]
    S.carry(n, [Window("mill", 8, 14)])
    undo = S.apply(n)
    results = {}
    try:
        n.optimize(
            solver_name="highs",
            linearized_unit_commitment=True,
            extra_functionality=S.wrap_lp(n, None),
            multi_investment_periods=True,
        )
        for workers in (1, 2):
            monkeypatch.setattr(PU, "check_workers", lambda w=workers: w)
            check = PU.binary_check(n, solver_service.SolverConfig())
            assert check["workers"] == workers
            results[workers] = [(r["status"], r["cost_bin"]) for r in check["periods"]]
    finally:
        undo()
    assert len(results[1]) == 2
    for (s1, c1), (s2, c2) in zip(results[1], results[2]):
        assert s2 == s1
        assert c2 == pytest.approx(c1, rel=1e-3)
