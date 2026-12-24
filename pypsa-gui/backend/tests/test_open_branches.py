"""E1-41: a line or transformer that can carry nothing in an hour opens its ring in that hour.

The rings are checked against the same network without the branch, and against the voltage angles: flows that
come from one angle per bus are the flows the impedances give.
"""

from __future__ import annotations

import queue
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import pandas as pd
import pypsa
import pytest

from services import solver_service as ss
from services.ac_pf_service import run_ac_pf_stage
from services.solver import diagnostics, open_branches, pf_seed, solve_rules
from services.solver.operational import run_windows
from services.validation_service import _check_sclopf

BACKEND = Path(__file__).resolve().parents[1]
QUIET = {"solver_name": "highs", "log_to_console": False}
LOAD = 300.0


def _ring(hours: int = 4, transformer: bool = False, **ab) -> pypsa.Network:
    """200 MW at a, 300 MW used at b; a-b (10 MW) beside a-c-b (100 MW), the same impedance on each line.
    With a-b closed the ring carries 15 MW, without it 100 MW."""
    n = pypsa.Network()
    n.set_snapshots(range(hours))
    n.add("Bus", ["a", "b", "c"], v_nom=110.0)
    n.add("Load", "use", bus="b", p_set=LOAD, q_set=1.0)
    n.add("Generator", "unit", bus="a", p_nom=200.0, marginal_cost=1.0, control="Slack")
    n.add("Generator", "dear", bus="b", p_nom=1e4, marginal_cost=1000.0)
    if transformer:
        # x is per unit of its own size: x / s_nom = 0.1 / 110^2 per MVA, as the lines.
        size = ab.pop("s_nom", 10.0)
        n.add(
            "Transformer",
            "ab",
            bus0="a",
            bus1="b",
            **({"s_nom": size, "x": 0.1 * size / 110.0**2, "r": 0.0} | ab),
        )
    else:
        n.add("Line", "ab", bus0="a", bus1="b", **({"s_nom": 10.0, "x": 0.1} | ab))
    n.add("Line", "ac", bus0="a", bus1="c", s_nom=100.0, x=0.1, r=0.01)
    n.add("Line", "cb", bus0="c", bus1="b", s_nom=100.0, x=0.1, r=0.01)
    return n


def _unit(n, **kw) -> list[float]:
    status = n.optimize(**QUIET, **kw)
    assert status == ("ok", "optimal")
    return n.generators_t.p["unit"].round(4).tolist()


def test_a_closed_ring_keeps_pypsas_own_rows(monkeypatch):
    called = []
    own = open_branches.define_voltage_law.pypsa_original
    monkeypatch.setattr(
        open_branches.define_voltage_law,
        "pypsa_original",
        lambda n, sns: called.append(1) or own(n, sns),
    )
    assert _unit(_ring()) == [15.0] * 4
    assert called == [1]


@pytest.mark.parametrize("transformer", [False, True])
@pytest.mark.parametrize("shut", [{"s_max_pu": 0.0}, {"s_nom": 0.0}])
def test_a_branch_shut_in_every_hour_opens_its_ring(transformer, shut):
    n = _ring(transformer=transformer, **shut)
    n.determine_network_topology()  # as a solve before the branch was shut
    assert _unit(n) == [100.0] * 4
    assert n.c["Transformer" if transformer else "Line"].static.sub_network["ab"] == ""


@pytest.mark.parametrize("transformer", [False, True])
def test_a_branch_shut_by_the_hour_opens_its_ring_in_those_hours(transformer):
    n = _ring(transformer=transformer)
    n.c["Transformer" if transformer else "Line"].dynamic.s_max_pu["ab"] = [0, 1, 0, 1]
    assert _unit(n) == [100.0, 15.0, 100.0, 15.0]


def test_a_dc_ring_splits_by_resistance_in_the_hours_it_is_closed():
    """a-b has the resistance of a-c-b and carries at most 10 MW, so 20 MW arrive. By reactance it would be 110 MW."""
    n = _ring()
    n.buses["carrier"] = "DC"
    n.lines["r"] = [0.2, 0.1, 0.1]
    n.lines["x"] = [2.0, 0.1, 0.1]
    n.lines_t.s_max_pu["ab"] = [0, 1, 0, 1]
    assert _unit(n) == [100.0, 20.0, 100.0, 20.0]


def test_a_line_that_may_not_be_sized_above_0_opens_its_ring():
    n = _ring(s_nom_extendable=True, s_nom=5.0, s_nom_max=0.0, capital_cost=1.0)
    assert _unit(n) == [100.0] * 4


def test_a_sizeable_line_with_no_size_today_is_not_open():
    """Its impedance counts once it is built (E1-42 is about a candidate that is not)."""
    n = _ring(s_nom_extendable=True, s_nom=0.0, s_nom_min=10.0, s_nom_max=10.0)
    assert open_branches.in_a_ring(n, n.snapshots) == {}
    assert _unit(n) == [15.0] * 4


def test_a_transformer_without_a_size_today_closes_no_ring():
    """As in PyPSA: its impedance is per its own size, so it has none yet."""
    size = {"s_nom": 0.0, "x": 0.1, "s_nom_extendable": True, "s_nom_max": 10.0}
    n = _ring(transformer=True, **size)
    n.add("Line", "cb2", bus0="c", bus1="b", s_nom=100.0, x=0.1)
    without = n.copy()
    without.remove("Line", "cb2")
    n.lines_t.s_max_pu["cb2"] = [0.0] * 4
    assert _unit(n) == _unit(without) == [110.0] * 4


def _periods(n: pypsa.Network) -> pypsa.Network:
    n.set_investment_periods([2030, 2040])
    for cls in ("Generator", "Line", "Transformer"):
        n.c[cls].static["build_year"] = 2020
        n.c[cls].static["lifetime"] = 99.0
    return n


def test_periods_open_and_close_the_ring_by_period_and_hour():
    n = _periods(_ring())
    n.lines_t.s_max_pu["ab"] = [1, 1, 1, 1, 0, 1, 0, 1]
    got = _unit(n, multi_investment_periods=True)
    assert got == [15.0] * 4 + [100.0, 15.0, 100.0, 15.0]


def test_a_line_not_built_yet_stays_out_of_a_ring_that_another_shut_line_opens():
    """One of two lines c-b is shut in the first hour of each period and brings the module's own rows in; a-b arrives in 2040."""
    n = _periods(_ring(s_nom=50.0))
    n.lines.at["ab", "build_year"] = 2040
    n.add("Line", "cb2", bus0="c", bus1="b", s_nom=100.0, x=0.1, build_year=2020)
    n.lines_t.s_max_pu["cb2"] = [0, 1, 1, 1, 0, 1, 1, 1]
    n.lines.loc[["ac", "cb", "cb2"], "s_nom"] = 60.0
    got = _unit(n, multi_investment_periods=True)
    # 2030: a-c alone limits at 60 MW. 2040: a-b takes 50 MW and a-c-b its share by impedance.
    assert (
        got == [60.0] * 4 + [75.0] + [pytest.approx(50 * (1 + 1 / 1.5), abs=1e-3)] * 3
    )


def test_a_line_switched_off_stays_out_of_the_rows(monkeypatch):
    """With periods PyPSA leaves it out itself; without them the module's own rows do."""
    n = _ring(hours=2)
    n.lines.at["ab", "active"] = False
    n.add("Line", "cb2", bus0="c", bus1="b", s_nom=100.0, x=0.1)
    n.lines_t.s_max_pu["cb2"] = [0.0, 1.0]
    assert _unit(n) == [100.0, 100.0]


def test_rolling_windows_open_the_ring():
    n = _ring()
    n.lines_t.s_max_pu["ab"] = [0, 1, 0, 1]
    run_windows(n, horizon=2, overlap=0, **QUIET)
    assert n.generators_t.p["unit"].round(4).tolist() == [100.0, 15.0, 100.0, 15.0]


def _sized_periods() -> pypsa.Network:
    """The ring in two periods, with one unit to size: the period-by-period solve needs one."""
    n = _periods(_ring())
    size = {"p_nom_extendable": True, "p_nom_max": 1.0, "capital_cost": 1e9}
    n.add("Generator", "new", bus="b", build_year=2030, lifetime=99.0, **size)
    return n


def _config(strategy: str = "full", **config) -> ss.SolverConfig:
    return ss.SolverConfig(
        mode="lopf",
        voll=0.0,
        multi_investment_periods=strategy == "myopic",
        solve_strategy=strategy,
        **config,
    )


@pytest.mark.parametrize("strategy", ["full", "myopic"])
def test_the_app_solves_it(strategy):
    n = _ring() if strategy == "full" else _sized_periods()
    n.lines_t.s_max_pu["ab"] = [0, 1, 0, 1] * (len(n.snapshots) // 4)
    status, log, _state = _solve(n, _config(strategy))
    assert status == "ok", log[-3000:]
    half, whole = len(n.snapshots) // 2, len(n.snapshots)
    assert f"line “ab” in {half} of {whole} snapshots" in log
    done = n.generators_t.p["unit"].round(4).tolist()
    assert done == [100.0, 15.0, 100.0, 15.0] * (len(n.snapshots) // 4)


def _solve(n, config) -> tuple[str, str, dict]:
    """``(status, the run's log, what it reported)`` of the app's own solve."""
    log: queue.Queue = queue.Queue()
    state: dict = {}
    status, _condition = ss.run_simulation(
        config,
        n,
        threading.RLock(),
        threading.Event(),
        log,
        lambda **kw: state.update(kw),
    )
    return status, "\n".join(map(str, log.queue)), state


def _random(seed: int) -> pypsa.Network:
    rng = np.random.default_rng(seed)
    n = pypsa.Network()
    n.set_snapshots(range(5))
    buses = [f"b{i}" for i in range(7)]
    n.add("Bus", buses, v_nom=110.0)
    for i, bus in enumerate(buses):
        n.add("Load", f"l{i}", bus=bus, p_set=rng.uniform(5, 40, 5))
        n.add("Generator", f"dear{i}", bus=bus, p_nom=500, marginal_cost=900.0 + i)
        n.add("Generator", f"g{i}", bus=bus, p_nom=90, marginal_cost=rng.uniform(1, 99))
    pairs = [(i, i + 1) for i in range(6)] + [
        tuple(rng.choice(7, 2, replace=False)) for _ in range(5)
    ]
    for k, (i, j) in enumerate(pairs):
        ends = {"bus0": buses[i], "bus1": buses[j], "s_nom": rng.uniform(5, 40)}
        if k % 4 == 3:
            n.add("Transformer", f"t{k}", x=rng.uniform(0.01, 0.2), **ends)
        else:
            n.add("Line", f"b{k}", x=rng.uniform(1, 20), r=0.1, **ends)
    for cls in open_branches.LINES:
        names = n.c[cls].static.index
        shut = pd.DataFrame(rng.random((5, len(names))) > 0.3, columns=names)
        n.c[cls].dynamic.s_max_pu = shut.astype(float).set_index(n.snapshots)
    return n


@pytest.mark.parametrize("seed", range(12))
def test_random_networks_match_a_solve_per_hour_and_the_angles(seed):
    """With 30 % of the branches out in each hour the network also falls apart, differently each hour."""
    n = _random(seed)
    status = n.optimize(**QUIET)
    assert status == ("ok", "optimal")
    n._model = None  # PyPSA copies no network with its solver model
    each = 0.0
    n.calculate_dependent_values()
    for hour in n.snapshots:
        alone = n.copy()
        alone.set_snapshots([hour])
        live = []
        for cls in open_branches.LINES:
            limit = n.c[cls].dynamic.s_max_pu.loc[hour]
            alone.remove(cls, limit.index[limit == 0])
            live += [(cls, name) for name in limit.index[limit > 0]]
        assert open_branches.in_a_ring(alone, alone.snapshots) == {}
        assert alone.optimize(**QUIET) == ("ok", "optimal")
        each += alone.objective
        # One angle per bus gives every flow: x * flow = angle0 - angle1.
        rows = np.zeros((len(live), len(n.buses)))
        drop = np.zeros(len(live))
        for k, (cls, name) in enumerate(live):
            branch = n.c[cls].static.loc[name]
            rows[k, n.buses.index.get_loc(branch.bus0)] += 1
            rows[k, n.buses.index.get_loc(branch.bus1)] -= 1
            drop[k] = branch.x_pu_eff * n.c[cls].dynamic.p0.at[hour, name]
        angles = np.linalg.lstsq(rows, drop, rcond=None)[0]
        assert rows @ angles == pytest.approx(drop, abs=1e-6)
    assert n.objective == pytest.approx(each, rel=1e-7)


def test_a_candidate_that_was_not_built_is_named_in_the_log():
    n = _ring(s_nom_extendable=True, s_nom=0.0, s_nom_max=50.0, capital_cost=1e9)
    said: list[str] = []
    assert _unit(n) == [0.0] * 4
    diagnostics._log_unbuilt_ring_lines_post_solve(n, said.append)
    assert len(said) == 1 and "“ab”" in said[0]
    n.lines.at["ab", "s_nom_opt"] = 10.0
    diagnostics._log_unbuilt_ring_lines_post_solve(n, said.append)
    n.remove("Line", "ab")
    diagnostics._log_unbuilt_ring_lines_post_solve(n, said.append)
    assert len(said) == 1


def test_a_long_list_of_names_is_cut_after_five():
    names = [("Line", str(k)) for k in range(7)]
    assert open_branches.named(names).endswith("line “4” and 2 more")
    assert open_branches.named(names[:5]).endswith("line “4”")
    text = open_branches.hourly_opening_text(names[:2])
    assert "line “0”, line “1” can carry power in some hours only: their" in text


# ── N-1 ───────────────────────────────────────────────────────────


def _n_minus_1(n) -> list[float]:
    outages = [("Line", "ab2"), ("Line", "ac")]
    status = n.optimize.optimize_security_constrained(
        branch_outages=tuple(outages), **QUIET
    )
    assert status == ("ok", "optimal")
    return n.generators_t.p["unit"].round(4).tolist()


def test_n_1_counts_a_ring_without_the_line_that_is_shut():
    n = _ring(s_max_pu=0.0)
    n.add("Line", "ab2", bus0="a", bus1="b", s_nom=50.0, x=0.1, r=0.01)
    without = n.copy()
    without.remove("Line", "ab")
    assert _n_minus_1(n) == _n_minus_1(without) == [50.0] * 4


def test_n_1_is_refused_when_a_ring_opens_in_some_hours():
    n = _ring()
    n.lines_t.s_max_pu["ab"] = [0, 1, 0, 1]
    config = ss.SolverConfig(sclopf=True, sclopf_include_all_lines=True)
    codes = {issue.code: issue for issue in _check_sclopf(n, config)}
    assert "“ab”" in codes["sclopf_shut_by_the_hour"].message
    n.lines_t.s_max_pu["ab"] = 0.0
    assert "sclopf_shut_by_the_hour" not in {i.code for i in _check_sclopf(n, config)}


@pytest.mark.parametrize("strategy", ["full", "myopic"])
def test_the_app_stops_an_n_1_solve_of_a_ring_that_opens_in_some_hours(strategy):
    n = _ring() if strategy == "full" else _sized_periods()
    n.lines_t.s_max_pu["ab"] = [0, 1, 0, 1] * (len(n.snapshots) // 4)
    status, log, _state = _solve(
        n, _config(strategy, sclopf=True, sclopf_include_all_lines=True)
    )
    assert status != "ok" and "“ab” can carry power in some hours only" in log


def test_n_1_runs_with_a_line_outside_any_ring_shut_in_some_hours():
    n = _ring()
    n.add("Bus", "d", v_nom=110.0)
    n.add("Line", "bd", bus0="b", bus1="d", s_nom=10.0, x=0.1)
    n.lines_t.s_max_pu["bd"] = [0, 1, 0, 1]
    assert open_branches.shut_by_the_hour(n, n.snapshots) == []


# ── the load flow after the solve ─────────────────────────────────


def _flow(n, **kw):
    said: list[str] = []
    result, _ = pf_seed.run_pf(n, said.append, after_solve=True, **kw)
    return result, said


def _set_dispatch(n) -> None:
    n.generators_t.p_set = n.generators_t.p.copy()


def test_the_load_flow_leaves_a_shut_line_out_in_its_hours():
    n = _ring()
    n.lines_t.s_max_pu["ab"] = [0, 1, 0, 1]
    _unit(n)
    _set_dispatch(n)
    control = n.generators.control.copy()
    result, said = _flow(n)
    assert result["converged"].to_numpy().all() and "line “ab”" in said[0]
    ab, ac = n.lines_t.p0["ab"], n.lines_t.p0["ac"]
    assert ab.iloc[[0, 2]].tolist() == [0.0, 0.0]
    assert ab.iloc[[1, 3]].to_numpy() == pytest.approx(10.0, abs=0.1)
    assert ac.to_numpy() == pytest.approx([100.0, 5.0, 100.0, 5.0], abs=0.2)
    assert list(n.lines_t.p0.columns) == list(n.lines.index)
    pd.testing.assert_series_equal(n.generators.control, control)
    # The hours with the most branches come last, so the network keeps that topology.
    assert n.lines.sub_network["ab"] == n.lines.sub_network["ac"]


def test_the_load_flow_keeps_every_hour_when_other_lines_open_in_each():
    n = _ring()
    n.lines_t.s_max_pu["ab"] = [0, 1, 1, 1]
    n.lines_t.s_max_pu["ac"] = [1, 1, 0, 1]
    _unit(n)
    _set_dispatch(n)
    _flow(n)
    assert n.lines_t.p0["ab"].to_numpy() == pytest.approx([0, 10, 10, 10], abs=0.2)
    assert n.lines_t.p0["ac"].to_numpy() == pytest.approx([100, 5, 0, 5], abs=0.2)


def test_the_apps_load_flow_after_the_solve_leaves_it_out_too():
    n = _ring()
    n.lines_t.s_max_pu["ab"] = [0, 1, 0, 1]
    status, log, state = _solve(n, _config(run_ac_pf_after_lopf=True))
    assert status == "ok" and state["ac_pf_converged_count"] == 4, log[-3000:]
    flow = state["ac_pf_results"]["lines_t.p0"]["ab"]
    assert flow.to_numpy() == pytest.approx([0, 10, 0, 10], abs=0.2)


def test_a_flow_of_its_own_reads_no_limits():
    n = _ring(s_nom=0.0)
    n.generators_t.p_set["unit"] = [15.0] * 4
    n.generators_t.p_set["dear"] = [285.0] * 4
    pf_seed.run_pf(n)
    assert n.lines_t.p0["ab"].to_numpy() == pytest.approx(10.0, abs=0.1)


def test_a_part_cut_off_from_every_generator_does_not_converge():
    n = _ring()
    n.add("Bus", "d", v_nom=110.0)
    n.add("Load", "far", bus="d", p_set=5.0)
    n.add("Line", "bd", bus0="b", bus1="d", s_nom=10.0, x=0.1, r=0.01)
    n.lines_t.s_max_pu["bd"] = [0, 1, 1, 1]
    n.generators_t.p_set["dear"] = [305.0] * 4
    result, said = _flow(n)
    assert result["converged"].all(axis=1).tolist() == [False, True, True, True]
    assert any("bus “d”" in line and "5 MW" in line for line in said)


def test_a_cut_off_part_with_its_own_battery_converges():
    n = _ring()
    n.add("Bus", "d", v_nom=110.0)
    n.add("Load", "far", bus="d", p_set=5.0)
    n.add("StorageUnit", "cell", bus="d", p_nom=10.0, p_set=5.0)
    n.add("Line", "bd", bus0="b", bus1="d", s_nom=10.0, x=0.1, r=0.01)
    n.lines_t.s_max_pu["bd"] = [0, 1, 1, 1]
    n.generators_t.p_set["dear"] = [300.0] * 4
    units = list(n.generators.index)
    result, _ = _flow(n)
    assert result["converged"].to_numpy().all()
    assert list(n.generators.index) == list(n.generators_t.p.columns) == units


def test_a_cut_off_part_that_a_link_feeds_converges():
    n = _ring()
    n.add("Bus", "d", v_nom=110.0)
    n.add("Load", "far", bus="d", p_set=5.0)
    n.add("Link", "feed", bus0="a", bus1="d", p_nom=10.0, p_set=5.0)
    n.add("Line", "bd", bus0="b", bus1="d", s_nom=10.0, x=0.1, r=0.01)
    n.lines_t.s_max_pu["bd"] = [0, 1, 1, 1]
    n.generators_t.p_set["dear"] = [300.0] * 4
    result, _ = _flow(n)
    assert result["converged"].to_numpy().all()


# ── stored plans, and where the module is installed ───────────────


def _touched(n, **config) -> bool:
    rules = solve_rules.touching(n, ss.SolverConfig(**config))
    return "shut_branch_opens_its_ring" in rules


def test_a_stored_plan_reads_out_of_date_where_its_result_changes():
    assert not _touched(_ring())
    assert _touched(_ring(s_max_pu=0.0)) and _touched(_ring(s_nom=0.0))
    n = _ring()
    n.add("Bus", "d", v_nom=110.0)
    n.add("Line", "bd", bus0="b", bus1="d", s_nom=10.0, x=0.1)
    n.lines_t.s_max_pu["bd"] = [0, 1, 0, 1]
    assert not _touched(n)
    assert _touched(n, run_ac_pf_after_lopf=True)
    solve_rules.record(n, ss.SolverConfig())
    assert solve_rules.outdated(n, ss.SolverConfig()) == ()


def test_a_candidate_not_built_is_named_by_the_apps_solve():
    n = _ring(s_nom_extendable=True, s_nom=0.0, s_nom_max=50.0, capital_cost=1e9)
    status, log, _state = _solve(n, _config())
    assert status == "ok" and "“ab” was not built (size 0)" in log


def test_the_solve_leaves_the_generators_controls():
    """A slack marked in a part that only an open line makes would read as a changed input."""
    n = _ring(s_max_pu=0.0)
    n.add("Bus", "d", v_nom=110.0)
    n.add("Line", "bd", bus0="b", bus1="d", s_nom=10.0, x=0.1)
    n.lines.at["cb", "s_max_pu"] = 0.0
    n.generators["control"] = "PQ"
    assert _unit(n) == [0.0] * 4
    assert (n.generators.control == "Slack").sum() <= 1


SOLVERS = [
    "services.ac_pf_service",
    "services.adequacy.island_survival",
    "services.adequacy.sizing_loop_runner",
    "services.gridspine_service",
    "services.solver.island",
    "services.solver.myopic",
    "services.solver.operational",
    "services.solver.operational_gap",
    "services.solver.pf_seed",
    "services.solver.process_uc",
    "services.solver_service",
]


@pytest.mark.parametrize("module", SOLVERS)
def test_every_module_that_solves_installs_it(module):
    code = (
        f"import {module}\n"
        "from pypsa.optimization import optimize\n"
        "assert hasattr(optimize.define_kirchhoff_voltage_constraints, 'pypsa_original')"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr[-2000:]


def test_a_period_without_lines_has_no_rings():
    n = _ring(s_nom=0.0)
    n.lines["build_year"], n.lines["lifetime"] = 2040, 100
    n.set_investment_periods([2030, 2040])
    n.add("Generator", ["at a", "at b", "at c"], bus=["a", "b", "c"], p_nom=1e3)
    n.generators["marginal_cost"] = n.generators.marginal_cost.clip(lower=1.0)
    out = n.optimize(solver_name="highs", multi_investment_periods=True)
    assert out == ("ok", "optimal")


@pytest.mark.parametrize("cut", ["Line", "Transformer"])
def test_the_parts_of_a_flow_may_have_one_class_each(cut):
    """b-c is shut in one hour and leaves lines on one side, transformers on the other."""
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", ["a", "b", "c", "d"], v_nom=110.0)
    n.add("Generator", ["g", "h"], bus=["a", "c"], p_nom=100.0, p_set=20.0)
    n.add("Load", ["at b", "at d"], bus=["b", "d"], p_set=20.0)
    n.add("Line", "ab", bus0="a", bus1="b", s_nom=50.0, x=10.0, r=1.0)
    n.add("Transformer", "cd", bus0="c", bus1="d", s_nom=50.0, x=0.1, r=0.01)
    size = {"x": 10.0, "r": 1.0} if cut == "Line" else {"x": 0.1, "r": 0.01}
    n.add(cut, "bc", bus0="b", bus1="c", s_nom=50.0, **size)
    n.c[cut].dynamic["s_max_pu"]["bc"] = [0.0, 1.0]
    result, _ = _flow(n)
    assert result["converged"].to_numpy().all()
    assert list(n.buses.index) == list(n.buses_t.v_mag_pu.columns) == list("abcd")
    assert set(n.lines.index) | set(n.transformers.index) == {"ab", "bc", "cd"}
    assert n.c[cut].dynamic["p0"].at[0, "bc"] == 0.0
    # Each side feeds its own load, and the losses are the current's.
    assert 20.0 < n.lines_t.p0.at[0, "ab"] < 20.1
    assert 20.0 < n.transformers_t.p0.at[0, "cd"] < 20.1


def test_a_switched_off_line_of_size_0_is_not_out_of_the_flow():
    n = _ring(s_nom=0.0, active=False)
    assert open_branches.by_opening(n, n.snapshots)[0][1] == []
    assert not _touched(n, run_ac_pf_after_lopf=True)


# ── beside switched-off units ─────────────────────────────────────


def _cut_off() -> pypsa.Network:
    """A bus d behind a line that is shut in the first hour, with a unit of its own that is switched off."""
    n = _ring()
    n.add("Bus", "d", v_nom=110.0)
    n.add("Load", "far", bus="d", p_set=5.0)
    n.add("Generator", "off", bus="d", p_nom=50.0, active=False)
    n.add("Line", "bd", bus0="b", bus1="d", s_nom=10.0, x=0.1, r=0.01)
    n.lines_t.s_max_pu["bd"] = [0, 1, 1, 1]
    n.generators_t.p_set["dear"] = [300.0] * 4
    return n


def test_a_part_cut_off_with_a_switched_off_unit_flows_as_without_the_unit():
    off, deleted = _cut_off(), _cut_off()
    deleted.remove("Generator", "off")
    (a, said), (b, _) = _flow(off), _flow(deleted)
    assert a["converged"].all(axis=1).tolist() == [False, True, True, True]
    assert b["converged"].all(axis=1).tolist() == [False, True, True, True]
    assert any("bus “d”" in line for line in said)
    pd.testing.assert_frame_equal(off.lines_t.p0, deleted.lines_t.p0, atol=1e-6)
    pd.testing.assert_frame_equal(off.buses_t.v_mag_pu, deleted.buses_t.v_mag_pu)


def _dead_part_that_splits(load: float) -> pypsa.Network:
    """Elsewhere d–e, shut in the first hour, with one unit that is switched off, at d. Then e has none at all."""
    n = _ring()
    n.add("Bus", ["d", "e"], v_nom=110.0)
    n.add("Generator", "off", bus="d", p_nom=50.0, active=False)
    n.add("Load", "own", bus="e", p_set=load)
    n.add("Line", "de", bus0="d", bus1="e", s_nom=10.0, x=0.1, r=0.01)
    n.lines_t.s_max_pu["de"] = [0, 1, 1, 1]
    n.generators_t.p_set["dear"] = [300.0] * 4
    return n


def test_a_dead_part_that_an_open_line_splits_converges():
    n = _dead_part_that_splits(load=0.0)
    units = list(n.generators.index)
    result, _ = _flow(n)
    assert result["converged"].to_numpy().all()
    assert list(n.generators.index) == units


def test_a_dead_part_with_a_load_that_an_open_line_splits_is_refused():
    with pytest.raises(ValueError, match="'off'.*switched off"):
        _flow(_dead_part_that_splits(load=5.0))


def test_a_dead_part_elsewhere_is_refused_with_an_open_line_too():
    n = _ring(s_max_pu=0.0)
    n.add("Bus", "alone", v_nom=110.0)
    n.add("Generator", "off", bus="alone", p_nom=50.0, active=False)
    n.add("Load", "own", bus="alone", p_set=5.0)
    with pytest.raises(ValueError, match="'off'.*switched off"):
        _flow(n)


def test_the_slack_bus_shown_is_the_one_of_the_picked_side():
    """b-c is always shut and splits the part. Elsewhere a site fed by a link makes the flow run on a copy."""
    n = pypsa.Network()
    n.set_snapshots(range(1))
    n.add("Bus", ["a", "b", "c", "d", "site"], v_nom=110.0)
    n.add("Generator", ["g", "h"], bus=["a", "d"], p_nom=100.0, marginal_cost=1.0)
    n.add("Load", ["at b", "at c", "at site"], bus=["b", "c", "site"], p_set=20.0)
    ends = {"ab": "ab", "cd": "cd", "bc": "bc"}
    for name, (bus0, bus1) in ends.items():
        n.add("Line", name, bus0=bus0, bus1=bus1, s_nom=50.0, x=10.0, r=1.0)
    n.lines.at["bc", "s_max_pu"] = 0.0
    n.add("Link", "feed", bus0="a", bus1="site", p_nom=50.0)
    n.optimize(solver_name="highs")
    config = ss.SolverConfig(ac_pf_slack_bus="c")
    out = run_ac_pf_stage(n, config, queue.Queue())
    assert out["ac_pf_slack_bus_used"] == "d"
