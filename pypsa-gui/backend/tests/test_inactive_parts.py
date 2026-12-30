"""Switched-off parts must not shape a solve (e2e-2026-12-22 grid audit).

PyPSA 1.1.2 leaves a branch with ``active=False`` in the Kirchhoff loops of a
network without investment periods, and its ``pf()`` counts a switched-off
shunt or link and lets a switched-off generator hold its bus voltage. Each
test compares the network that keeps the dead part with the one where it is
removed.
"""

from __future__ import annotations

import ast
import functools
import pathlib
import queue
import subprocess
import sys
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest
from pypsa.components.components import Components
from pypsa.optimization import optimize as pypsa_optimize

from services import ac_pf_service
from services.solver import inactive_parts, open_branches
from services.solver.assumptions import resolve_branch_outages
from services.solver.diagnostics import _log_sclopf_post_solve
from services.solver.pf_seed import run_pf
from services.solver_service import SolverConfig, run_simulation
from services.workflow_tools import matching_input_fingerprint, one_input_walk
from tests.test_energization_per_period import _fp_ctx, _fps
from tests.test_link_port_frames import _SOLVE_CALLS, _app_sources

BACKEND = pathlib.Path(__file__).resolve().parents[1]

inactive_parts.install()


# ── the optimisation (issue 01) ───────────────────────────────────


def _ring(snapshots: int = 1) -> pypsa.Network:
    """Four buses in a ring; the cheap unit feeds the load on the far corner."""
    n = pypsa.Network()
    n.set_snapshots(range(snapshots))
    n.add("Bus", list("abcd"), v_nom=110.0)
    n.add("Generator", "cheap", bus="a", p_nom=200.0, marginal_cost=10.0)
    n.add("Generator", "dear", bus="c", p_nom=200.0, marginal_cost=50.0)
    n.add("Load", "load", bus="c", p_set=120.0)
    n.loads_t.p_set["load"] = [120.0 + 10.0 * i for i in range(snapshots)]
    for name, b0, b1, x in (
        ("ab", "a", "b", 1.0),
        ("bc", "b", "c", 2.0),
        ("cd", "c", "d", 1.0),
        ("da", "d", "a", 1.0),
    ):
        n.add("Line", name, bus0=b0, bus1=b1, x=x, r=0.01, s_nom=100.0)
    return n


def _dead_diagonal(n) -> None:
    n.add("Line", "dead", bus0="b", bus1="d", x=1.0, r=0.01, s_nom=100.0, active=False)


def _dead_parallel(n) -> None:
    n.add("Line", "dead", bus0="b", bus1="a", x=1.0, r=0.01, s_nom=100.0, active=False)


def _dead_transformer(n) -> None:
    n.add("Transformer", "dead", bus0="b", bus1="d", x=0.1, s_nom=100.0, active=False)


def _dead_parallel_transformer(n) -> None:
    n.add("Transformer", "live", bus0="b", bus1="d", x=0.1, s_nom=100.0)
    n.add("Transformer", "dead", bus0="b", bus1="d", x=0.1, s_nom=100.0, active=False)


def _dead_bridge(n) -> None:
    """A second island, joined to the ring by two dead lines only."""
    n.add("Bus", ["e", "f"], v_nom=110.0)
    n.add("Generator", "far", bus="e", p_nom=50.0, marginal_cost=30.0)
    n.add("Load", "far load", bus="f", p_set=20.0)
    n.add("Line", "ef", bus0="e", bus1="f", x=1.0, r=0.01, s_nom=100.0)
    n.add(
        "Line",
        ["dead", "dead 2"],
        bus0=["a", "c"],
        bus1=["e", "f"],
        x=1.0,
        r=0.01,
        s_nom=100.0,
        active=False,
    )


def _dead_line_in_a_mixed_ring(n) -> None:
    """The dead line and a live transformer lie in the same two rings."""
    n.remove("Line", "ab")
    n.add("Transformer", "ab t", bus0="a", bus1="b", x=0.1, r=0.001, s_nom=100.0)
    _dead_diagonal(n)


DEAD_PARTS = [
    _dead_diagonal,
    _dead_line_in_a_mixed_ring,
    _dead_parallel,
    _dead_transformer,
    _dead_parallel_transformer,
    _dead_bridge,
]


def _without_dead(n: pypsa.Network) -> pypsa.Network:
    n = n.copy()
    for cls in ("Line", "Transformer"):
        n.remove(cls, list(n.c[cls].inactive_assets))
    return n


def _optimal(result) -> None:
    assert tuple(result) == ("ok", "optimal")


def _solve(n) -> None:
    _optimal(n.optimize(solver_name="highs", log_to_console=False))


def _same_solution(kept, removed) -> None:
    assert removed.objective > 0
    assert kept.objective == pytest.approx(removed.objective)
    np.testing.assert_allclose(kept.generators_t.p, removed.generators_t.p, atol=1e-6)
    for cls in ("Line", "Transformer"):
        want = removed.c[cls].dynamic.p0
        np.testing.assert_allclose(
            kept.c[cls].dynamic.p0[want.columns], want, atol=1e-6
        )


@pytest.mark.parametrize("dead", DEAD_PARTS)
def test_a_dead_branch_solves_as_if_it_were_removed(dead):
    kept = _ring()
    dead(kept)
    removed = _without_dead(kept)
    _solve(kept)
    _solve(removed)
    _same_solution(kept, removed)


def test_the_audit_ring_costs_1200():
    n = _ring()
    _dead_diagonal(n)
    _solve(n)
    assert n.objective == pytest.approx(1200.0)
    # 120 MW from a to c: x is 3 over b and 2 over d, so 48 and 72 MW.
    assert n.lines_t.p0.loc[0, "ab"] == pytest.approx(48.0)
    assert n.lines_t.p0.loc[0, "da"] == pytest.approx(-72.0)


def test_a_dead_branch_and_n_minus_1():
    def solve(n):
        _optimal(
            n.optimize.optimize_security_constrained(
                branch_outages=["ab", "bc", "cd", "da"],
                solver_name="highs",
                log_to_console=False,
            )
        )

    kept = _ring()
    _dead_diagonal(kept)
    removed = _without_dead(kept)
    solve(kept)
    solve(removed)
    _same_solution(kept, removed)
    # The outages bind: without them the cheap unit serves all 120 MW.
    assert removed.objective > 1200.0 + 1.0


def test_a_dead_branch_and_a_rolling_horizon():
    kept = _ring(snapshots=4)
    _dead_diagonal(kept)
    removed = _without_dead(kept)
    for n in (kept, removed):
        n.optimize.optimize_with_rolling_horizon(
            horizon=2, solver_name="highs", log_to_console=False
        )
    _same_solution(kept, removed)


def _run(n) -> None:
    _optimal(
        run_simulation(
            SolverConfig(),
            n,
            threading.Lock(),
            threading.Event(),
            queue.SimpleQueue(),
            state_update=lambda **_: None,
        )
    )


def test_a_branch_switched_off_in_a_saved_plan_with_its_sizes_fixed(tmp_path):
    """The plan is built and saved with the line on; then it goes off and the built sizes are solved again."""
    n = _ring()
    n.add("Line", "dead", bus0="b", bus1="d", x=1.0, r=0.01, s_nom=100.0)
    n.lines["s_nom_extendable"] = n.lines.index == "bc"
    n.lines["s_nom_max"] = 300.0
    n.lines["capital_cost"] = 0.01
    _run(n)
    n.export_to_netcdf(tmp_path / "plan.nc")
    kept = pypsa.Network(tmp_path / "plan.nc")
    kept.lines["s_nom"] = kept.lines.s_nom_opt
    kept.lines["s_nom_extendable"] = False
    kept.lines.loc["dead", "active"] = False
    removed = _without_dead(kept)
    _run(kept)
    _run(removed)
    _same_solution(kept, removed)


#: The ring as a MATPOWER case: 120 MW at bus 3, the cheap unit at bus 1, and a diagonal 2-4 that is out (status 0).
_CASE = """function mpc = ring
mpc.version = '2';
mpc.baseMVA = 100;
mpc.bus = [
 1 3   0 0 0 0 1 1 0 110 1 1.1 0.9;
 2 1   0 0 0 0 1 1 0 110 1 1.1 0.9;
 3 2 120 0 0 0 1 1 0 110 1 1.1 0.9;
 4 1   0 0 0 0 1 1 0 110 1 1.1 0.9;
];
mpc.gen = [
 1 0 0 100 -100 1 100 1 200 0;
 3 0 0 100 -100 1 100 1 200 0;
];
mpc.branch = [
 1 2 0.0001 0.01 0 100 0 0 0 0 1 -360 360;
 2 3 0.0001 0.02 0 100 0 0 0 0 1 -360 360;
 3 4 0.0001 0.01 0 100 0 0 0 0 1 -360 360;
 4 1 0.0001 0.01 0 100 0 0 0 0 1 -360 360;
 2 4 0.0001 0.01 0 100 0 0 {ratio} 0 0 -360 360;
];
"""


@pytest.mark.parametrize("ratio", [0, 1.05], ids=["line", "transformer"])
def test_a_matpower_branch_with_status_0_shapes_no_solve(ratio):
    from routers.io import _parse_matpower

    kept = pypsa.Network()
    _parse_matpower(kept, _CASE.format(ratio=ratio))
    kept.generators["marginal_cost"] = [10.0, 50.0]
    dead = [kept.lines, kept.transformers][ratio > 0]
    assert (~dead.active.astype(bool)).sum() == 1
    removed = _without_dead(kept)
    _run(kept)
    _run(removed)
    _same_solution(kept, removed)
    assert kept.objective == pytest.approx(1200.0)


@pytest.mark.parametrize("unit", ["cheap", "third"])
def test_a_dead_branch_and_a_unit_that_is_out(unit):
    """The unit is out in the second hour, so power comes over the ring from elsewhere."""
    kept = _ring(snapshots=3)
    kept.add("Generator", "third", bus="b", p_nom=60.0, marginal_cost=20.0)
    kept.generators_t.p_max_pu[unit] = [1.0, 0.0, 1.0]
    _dead_diagonal(kept)
    removed = _without_dead(kept)
    _run(kept)
    _run(removed)
    _same_solution(kept, removed)
    assert kept.generators_t.p[unit].iloc[1] == pytest.approx(0.0)


def test_a_dead_branch_and_scenarios():
    kept = _ring()
    _dead_diagonal(kept)
    removed = _without_dead(kept)
    for n in (kept, removed):
        n.set_scenarios({"low": 0.5, "high": 0.5})
        n.c.generators.static.loc[("high", "cheap"), "marginal_cost"] = 20.0
        _solve(n)
    _same_solution(kept, removed)


@pytest.mark.parametrize("dead", DEAD_PARTS)
def test_the_topology_is_the_one_without_the_dead_branch(dead):
    kept = _ring()
    dead(kept)
    removed = _without_dead(kept)
    for skip in (False, True):
        assert kept.determine_network_topology(skip_isolated_buses=skip) is kept
        removed.determine_network_topology(skip_isolated_buses=skip)
        pd.testing.assert_series_equal(
            kept.buses.sub_network, removed.buses.sub_network
        )
        pd.testing.assert_series_equal(kept.buses.control, removed.buses.control)
        for a, b in zip(kept.sub_networks.obj, removed.sub_networks.obj, strict=True):
            assert list(a.branches_i()) == list(b.branches_i())
            np.testing.assert_array_equal(a.C.todense(), b.C.todense())
    assert (kept.lines.sub_network[~kept.lines.active] == "").all()


def test_a_network_with_a_dead_branch_still_saves(tmp_path):
    n = _ring()
    _dead_diagonal(n)
    _solve(n)
    n.export_to_netcdf(tmp_path / "n.nc")
    back = pypsa.Network(tmp_path / "n.nc")
    assert not back.lines.at["dead", "active"]


@pytest.fixture
def find_cycles_calls(monkeypatch):
    calls = []
    for module in (pypsa.networks, inactive_parts):
        real = getattr(module, "find_cycles", None)
        if real is not None:
            monkeypatch.setattr(
                module,
                "find_cycles",
                lambda sub, _real=real: (calls.append(sub.name), _real(sub))[1],
            )
    return calls


def test_a_network_with_nothing_switched_off_runs_pypsa_alone(find_cycles_calls):
    _ring().determine_network_topology()
    assert find_cycles_calls == ["0"]


def test_an_investment_period_passes_straight_through(find_cycles_calls):
    n = _ring()
    _dead_diagonal(n)
    n.set_investment_periods([2030])
    n.determine_network_topology(investment_period=2030)
    assert find_cycles_calls == ["0"]
    assert n.lines.sub_network.isna().tolist() == [False] * 4 + [True]


def test_install_wraps_once():
    wrapped = pypsa.Network.determine_network_topology
    inactive_parts.install()
    assert pypsa.Network.determine_network_topology is wrapped
    assert not hasattr(wrapped.__wrapped__, "hides_inactive_parts")


@pytest.fixture
def install_again(monkeypatch):
    """A second ``install()`` wraps the rest once more: put everything back."""
    for owner, name in (
        (pypsa.Network, "determine_network_topology"),
        (pypsa_optimize, "define_store_constraints"),
        (pypsa_optimize, "define_ramp_limit_constraints"),
        (pypsa_optimize, "define_objective"),
        (Components, "committables"),
        (Components, "modulars"),
    ):
        monkeypatch.setattr(owner, name, getattr(owner, name))


def test_install_wraps_a_method_someone_else_decorated(monkeypatch, install_again):
    original = pypsa.Network.determine_network_topology.__wrapped__

    @functools.wraps(original)
    def decorated(self, *args, **kwargs):
        return original(self, *args, **kwargs)

    monkeypatch.setattr(pypsa.Network, "determine_network_topology", decorated)
    inactive_parts.install()
    n = _ring()
    _dead_diagonal(n)
    _solve(n)
    assert n.objective == pytest.approx(1200.0)


def test_canary_pypsa_alone_still_loops_over_a_dead_branch(monkeypatch):
    """Fails once PyPSA fixes this itself: then delete ``inactive_parts.install``."""
    monkeypatch.setattr(
        pypsa.Network,
        "determine_network_topology",
        pypsa.Network.determine_network_topology.__wrapped__,
    )
    n = _ring()
    _dead_diagonal(n)
    _solve(n)
    assert n.objective == pytest.approx(6000.0)


# One per module that solves or reads the topology. Each is imported alone in a
# fresh interpreter: pytest's own imports would hide a missing install.
SOLVE_SITES = [
    "services.solver_service",
    "services.ac_pf_service",
    "services.gridspine_service",
    "services.solver.diagnostics",
    "services.solver.island",
    "services.solver.myopic",
    "services.solver.operational",
    "services.solver.operational_gap",
    "services.solver.pf_parts",
    "services.solver.pf_seed",
    "services.solver.process_uc",
    "services.adequacy.island_survival",
    "services.adequacy.sizing_loop_runner",
    "services.adequacy.sweep",
    "services.validation_service",
    "services.workflow_tools",
    "routers.clustering",
    "project_templates._build",
]


@pytest.mark.parametrize("module", SOLVE_SITES)
def test_every_solve_site_installs_the_wrapper(module):
    code = (
        f"import {module}, pypsa\n"
        "assert hasattr(pypsa.Network.determine_network_topology, 'hides_inactive_parts')"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr[-2000:]


#: Every function that solves or builds PyPSA's sub-networks. Its module is in
#: SOLVE_SITES, so it runs on the wrapped topology.
SOLVE_FUNCTIONS = {
    ("project_templates/_build.py", "_verify_feasible"),
    ("routers/clustering.py", "_build_busmap"),
    ("services/ac_pf_service.py", "_make_slack"),
    ("services/adequacy/island_survival.py", "_solve"),
    ("services/adequacy/sizing_loop_runner.py", "solve"),
    ("services/solver/diagnostics.py", "_log_sclopf_post_solve"),
    ("services/solver/inactive_parts.py", "install"),
    ("services/solver/inactive_parts.py", "pypsa_topology"),
    ("services/solver/island.py", "_default_solve"),
    ("services/solver/myopic.py", "_run_myopic_foresight"),
    ("services/solver/myopic.py", "secured_solve"),
    ("services/solver/myopic.py", "_solve_once"),
    ("services/solver/open_branches.py", "define_voltage_law"),
    ("services/solver/operational.py", "run_windows"),
    ("services/solver/operational_gap.py", "reference"),
    ("services/solver/pf_parts.py", "_parts"),
    ("services/solver/pf_seed.py", "_seeded_pf"),
    ("services/solver/pf_seed.py", "_supplied"),
    ("services/solver/process_uc.py", "_solve_window"),
    ("services/solver_service.py", "_solve_once"),
    ("services/solver_service.py", "run_simulation"),
    ("services/validation_service.py", "_check_sclopf"),
    ("services/workflow_tools.py", "_walk_digests"),
}
_GUARDED_CALLS = _SOLVE_CALLS | {
    "determine_network_topology",
    "cycle_matrix",
    "calculate_BODF",
}


def _solve_functions(sources) -> set[tuple[str, str]]:
    """``(file, innermost function)`` of every guarded method named, called or not."""
    found = set()

    def walk(node, rel, function):
        for child in ast.iter_child_nodes(node):
            inner = function
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                inner = child.name
            named = getattr(child, "attr", None)
            if isinstance(child, ast.Call) and len(child.args) > 1:
                if getattr(child.func, "id", None) == "getattr":
                    named = getattr(child.args[1], "value", None)
            # ``pypsa.options.params.optimize`` is a settings namespace.
            settings = getattr(getattr(child, "value", None), "attr", "") == "params"
            if named in _GUARDED_CALLS and not settings:
                found.add((rel, function))
            walk(child, rel, inner)

    for rel, text in sources:
        walk(ast.parse(text), rel, "")
    return found


@pytest.mark.parametrize(
    "call", [f"n.{name}()" for name in sorted(_GUARDED_CALLS)] + ["getattr(n, 'pf')()"]
)
def test_the_guard_sees_a_new_solve_function(call):
    planted = ("services/solver_service.py", f"def new(n):\n    {call}\n")
    assert _solve_functions([planted]) == {("services/solver_service.py", "new")}


def test_every_solve_function_is_listed_and_its_module_installs():
    templates = [
        (path.relative_to(BACKEND).as_posix(), path.read_text(encoding="utf-8"))
        for path in (BACKEND / "project_templates").rglob("*.py")
    ]
    found = _solve_functions([*_app_sources(), *templates])
    assert found == SOLVE_FUNCTIONS
    modules = {rel.removesuffix(".py").replace("/", ".") for rel, _ in found}
    # The two that hold the replacement functions; the others install them.
    own = {inactive_parts.__name__, open_branches.__name__}
    assert modules - own <= set(SOLVE_SITES)


# ── the power flow (issue 02) ─────────────────────────────────────


def _pf_case() -> pypsa.Network:
    """A two-bus line, and everything a switched-off part could disturb."""
    n = pypsa.Network()
    n.add("Bus", ["a", "b"], v_nom=110.0)
    n.add("Generator", "slack", bus="a", control="Slack", p_nom=100.0)
    n.add("Load", "load", bus="b", p_set=50.0, q_set=20.0)
    n.add("Line", "ab", bus0="a", bus1="b", x=20.0, r=2.0, s_nom=100.0)
    return n


def _v_at_b(p: float = 50.0, q: float = 20.0) -> complex:
    """V at b by fixed point on the one-line circuit: V = 1 - Z conj(S/V)."""
    z = complex(2.0, 20.0) / (110.0**2 / 100.0)
    s, v = complex(p, q) / 100.0, 1 + 0j
    for _ in range(200):
        v = 1 - z * np.conj(s / v)
    return v


def _assert_v_at_b(n, v: complex) -> None:
    assert n.buses_t.v_mag_pu["b"].iloc[0] == pytest.approx(abs(v), abs=1e-6)
    assert n.buses_t.v_ang["b"].iloc[0] == pytest.approx(np.angle(v), abs=1e-6)


def _add_dead_shunt(n) -> None:
    n.add("ShuntImpedance", "off", bus="b", b=0.01, g=0.001, active=False)


def _add_dead_regulator(n) -> None:
    n.add("Generator", "off", bus="b", control="PV", p_nom=100.0, active=False)


def _add_dead_link(n) -> None:
    n.add("Link", "off", bus0="a", bus1="b", p_nom=30.0, p_set=30.0, active=False)


def _add_dead_link_series(n) -> None:
    n.add("Link", "off", bus0="a", bus1="b", p_nom=30.0, active=False)
    n.links_t.p_set["off"] = 30.0


def _add_dead_battery(n) -> None:
    n.add(
        "StorageUnit",
        "off",
        bus="b",
        control="PV",
        p_nom=30.0,
        p_set=30.0,
        active=False,
    )


DEAD_PF_PARTS = [
    _add_dead_shunt,
    _add_dead_regulator,
    _add_dead_link,
    _add_dead_link_series,
    _add_dead_battery,
]


def _inputs(n) -> dict[str, pd.DataFrame]:
    """The input columns and series ``run_pf`` may touch for the call."""
    return {
        "shunts": n.shunt_impedances[["g", "b"]].copy(),
        "generators": n.generators[["control"]].copy(),
        "links": n.links[["p_set"]].copy(),
        "links_t": n.links_t.p_set.copy(),
        "storage": n.storage_units[["control", "p_set"]].copy(),
    }


def _assert_inputs(n, before) -> None:
    after = _inputs(n)
    for key, frame in before.items():
        pd.testing.assert_frame_equal(after[key], frame)


@pytest.mark.parametrize("add_dead", DEAD_PF_PARTS)
def test_pf_ignores_a_switched_off_part(add_dead):
    n = _pf_case()
    add_dead(n)
    before = _inputs(n)
    result, _ = run_pf(n, snapshots=n.snapshots)
    assert bool(result["converged"].all().all())
    _assert_v_at_b(n, _v_at_b())
    _assert_inputs(n, before)


def test_a_switched_off_shunt_reads_zero():
    n = _pf_case()
    _add_dead_shunt(n)
    n.add("ShuntImpedance", "on", bus="b", b=0.001)
    run_pf(n)
    assert n.shunt_impedances_t.p["off"].iloc[0] == 0.0
    assert n.shunt_impedances_t.q["off"].iloc[0] == 0.0
    v = n.buses_t.v_mag_pu["b"].iloc[0]
    assert abs(n.shunt_impedances_t.q["on"].iloc[0]) == pytest.approx(
        0.001 * 110.0**2 * v**2
    )


@pytest.mark.parametrize("control", ["Slack", "PV", "PQ"])
def test_a_switched_off_unit_is_never_the_slack(control):
    """The dead unit is listed first, where PyPSA looks for a slack."""
    n = pypsa.Network()
    n.add("Bus", ["a", "b"], v_nom=110.0)
    n.add("Generator", "off", bus="b", control=control, p_nom=99.0, active=False)
    n.add("Generator", "on", bus="a", p_nom=100.0, p_set=10.0)
    n.add("Load", "load", bus="b", p_set=50.0, q_set=20.0)
    n.add("Line", "ab", bus0="a", bus1="b", x=20.0, r=2.0, s_nom=100.0)
    before = _inputs(n)
    run_pf(n)
    assert n.sub_networks.at["0", "slack_bus"] == "a"
    _assert_v_at_b(n, _v_at_b())
    assert n.generators_t.p["on"].iloc[0] > 50.0
    assert n.generators_t.p.get("off", pd.Series([0.0])).fillna(0.0).iloc[0] == 0.0
    _assert_inputs(n, before)


def test_the_log_names_no_island_when_each_has_an_active_generator():
    n = _pf_case()
    _add_dead_regulator(n)
    log: list[str] = []
    run_pf(n, log.append)
    assert log == []


def test_the_seeded_flow_ignores_switched_off_parts():
    """``lpf()`` runs inside the same guard as the ``pf()`` it seeds."""

    def case():
        n = _pf_case()
        n.add("Bus", "c", v_nom=20.0)
        n.add(
            "Transformer", "t", bus0="b", bus1="c", x=0.1, s_nom=50.0, phase_shift=30.0
        )
        n.add("Load", "c load", bus="c", p_set=5.0)
        return n

    kept, removed = case(), case()
    for add_dead in (_add_dead_shunt, _add_dead_regulator):
        add_dead(kept)
    kept.add("Link", "dead", bus0="a", bus1="c", p_nom=30, p_set=30, active=False)
    seen = []
    real = kept.lpf
    kept.lpf = lambda **kw: (real(**kw), seen.append(kept.links_t.p0["dead"].iloc[0]))
    for n in (kept, removed):
        _, seeded_by = run_pf(n)
        assert seeded_by == ["t"]
    assert seen == [0.0]
    np.testing.assert_allclose(kept.buses_t.v_mag_pu, removed.buses_t.v_mag_pu)
    np.testing.assert_allclose(kept.buses_t.v_ang, removed.buses_t.v_ang)


def _add_dead_multiport_link(n) -> None:
    n.add("Bus", "c", v_nom=110.0)
    n.add("Line", "ac", bus0="a", bus1="c", x=20.0, r=2.0, s_nom=100.0)
    n.add(
        "Link",
        "off",
        bus0="a",
        bus1="b",
        bus2="c",
        efficiency2=0.5,
        p_nom=30.0,
        p_set=30.0,
        active=False,
    )
    n.links_t.p_set["off"] = 30.0


def test_every_port_of_a_dead_link_reads_zero():
    n = _pf_case()
    _add_dead_multiport_link(n)
    before = _inputs(n)
    run_pf(n)
    _assert_v_at_b(n, _v_at_b())
    for port in ("p0", "p1", "p2"):
        assert n.links_t[port]["off"].iloc[0] == 0.0
    _assert_inputs(n, before)


def test_a_dead_unit_the_optimisation_marked_slack_is_not_the_slack():
    """PyPSA's own topology step wrote ``generators.control`` in older files."""
    kept = pypsa.Network()
    kept.add("Bus", ["a", "b"], v_nom=110.0)
    kept.add("Generator", "off", bus="b", p_nom=99.0, active=False)
    kept.add("Generator", "on", bus="a", p_nom=100.0, control="PV", marginal_cost=1.0)
    kept.add("Load", "load", bus="b", p_set=50.0, q_set=20.0)
    kept.add("Line", "ab", bus0="a", bus1="b", x=20.0, r=2.0, s_nom=100.0)
    _solve(kept)
    assert kept.buses.control.tolist() == ["Slack", "PQ"]
    kept.generators.loc["off", "control"] = "Slack"  # as a file solved earlier
    run_pf(kept)
    assert kept.sub_networks.at["0", "slack_bus"] == "a"
    _assert_v_at_b(kept, _v_at_b())
    assert kept.generators_t.p.at["now", "off"] == 0.0
    assert kept.generators_t.q.at["now", "off"] == 0.0


def _control_case(user: str | None) -> pypsa.Network:
    """The ring, dead units listed first, and an island with only dead ones."""
    n = _ring()
    for cls in ("cheap", "dear"):
        n.remove("Generator", cls)
    n.add("Generator", "dead", bus="b", control="Slack", active=False)
    n.add("Generator", "dead 2", bus="b", control="PV", active=False)
    n.add("Generator", "cheap", bus="a", p_nom=200.0, marginal_cost=10.0)
    n.add("Generator", "dear", bus="c", p_nom=200.0, marginal_cost=50.0)
    n.add("Generator", "third", bus="d", control="Slack", p_nom=1.0, marginal_cost=99.0)
    n.generators.loc["third", "control"] = "PV"
    if user:
        n.generators.loc[user, "control"] = "Slack"
    n.add("Bus", "i", v_nom=110.0)
    n.add("Generator", "alone", bus="i", control="PV", active=False)
    return n


@pytest.mark.parametrize("period", [None, 2030])
@pytest.mark.parametrize("user", [None, "dear"])
def test_an_optimisation_leaves_the_controls_pypsa_would(user, period):
    """W3b: active units as with the dead ones removed, dead ones unchanged."""
    kept, removed = _control_case(user), _control_case(user)
    before = kept.generators.control.copy()
    dead = ["dead", "dead 2", "alone"]
    removed.remove("Generator", dead)
    for n in (kept, removed):
        if period:
            n.set_investment_periods([period])
        _optimal(
            n.optimize(
                solver_name="highs",
                log_to_console=False,
                multi_investment_periods=bool(period),
            )
        )
        n.determine_network_topology(investment_period=period)
    pd.testing.assert_series_equal(
        kept.generators.control.drop(dead), removed.generators.control
    )
    pd.testing.assert_series_equal(kept.generators.control[dead], before[dead])
    assert kept.sub_networks.at["0", "slack_bus"] == ("c" if user else "a")
    # A dead unit still has to be the slack of the island with no other.
    others = kept.buses.index.drop("i")
    pd.testing.assert_series_equal(
        kept.buses.control[others], removed.buses.control[others]
    )


def test_every_scenario_gets_the_slack_pypsa_would_pick():
    """The promoted unit is Slack in each scenario, as with the dead one removed."""
    kept, removed = _control_case(None), _control_case(None)
    dead = ["dead", "dead 2", "alone"]
    removed.remove("Generator", dead)
    for n in (kept, removed):
        # PyPSA alone fails on a PV unit in a network with scenarios.
        n.generators.loc["third", "control"] = "PQ"
        n.set_scenarios({"s1": 0.5, "s2": 0.5})
        _solve(n)
    controls = kept.generators.control
    live = ~controls.index.get_level_values("name").isin(dead)
    pd.testing.assert_series_equal(controls[live], removed.generators.control)
    assert controls["s1", "cheap"] == controls["s2", "cheap"] == "Slack"


def test_a_unit_on_a_bus_of_its_own_has_the_control_pypsa_gives_it():
    """``cycle_matrix`` skips such a bus; the plain topology step does not."""
    kept, removed = _control_case(None), _control_case(None)
    dead = ["dead", "dead 2", "alone", "own dead"]
    for n in (kept, removed):
        n.add("Bus", "own", v_nom=110.0)
        n.add("Generator", "own dead", bus="own", active=False)
        n.add("Generator", "own", bus="own", control="PV", p_nom=1.0)
    removed.remove("Generator", dead)
    for step, control in (
        ("cycle_matrix", "PV"),
        ("determine_network_topology", "Slack"),
    ):
        for n in (kept, removed):
            getattr(n, step)()
        assert kept.generators.control["own"] == control
        pd.testing.assert_series_equal(
            kept.generators.control.drop(dead), removed.generators.control
        )


def test_the_controls_come_back_when_pypsa_raises(monkeypatch, install_again):
    n = _control_case(None)
    before = n.generators.control.copy()

    def boom(*_a, **_k):
        raise RuntimeError("topology failed")

    monkeypatch.setattr(pypsa.Network, "determine_network_topology", boom)
    inactive_parts.install()
    with pytest.raises(RuntimeError, match="topology failed"):
        n.determine_network_topology()
    pd.testing.assert_series_equal(n.generators.control, before)


def test_the_flow_after_an_optimisation_uses_the_users_slack():
    n = _pf_case()
    n.generators.loc["slack", ["control", "marginal_cost"]] = ["PQ", 1.0]
    n.add("Generator", "dead", bus="b", control="Slack", p_nom=9.0, active=False)
    n.add("Generator", "user", bus="b", control="Slack", p_nom=9.0, marginal_cost=9.0)
    _solve(n)
    out = ac_pf_service.run_ac_pf_stage(n, SolverConfig(), queue.Queue())
    assert out["ac_pf_slack_bus_used"] == "b"
    p = out["ac_pf_results"]["generators_t.p"].iloc[0]
    assert p["slack"] == pytest.approx(50.0) and 0.0 < p["user"] < 1.0


def _hours(n, count=2) -> None:
    n.set_snapshots(range(count))


def test_only_the_snapshots_of_the_flow_are_cleared():
    n = _pf_case()
    _hours(n)
    _add_dead_regulator(n)
    n.generators_t.p["off"] = 7.0
    run_pf(n, snapshots=n.snapshots[1:])
    assert n.generators_t.p["off"].tolist() == [7.0, 0.0]


def test_no_switched_off_part_keeps_an_old_flow():
    n = _pf_case()
    n.add("Line", "off", bus0="a", bus1="b", x=9.0, s_nom=9.0, active=False)
    n.add("Transformer", "off", bus0="a", bus1="b", x=0.1, s_nom=9.0, active=False)
    # Without one switched on, PyPSA's pf() fails (grid audit issue 27).
    n.add("Bus", "lv", v_nom=20.0)
    n.add("Transformer", "on", bus0="a", bus1="lv", x=0.1, s_nom=9.0)
    _add_dead_regulator(n)
    _add_dead_shunt(n)
    _add_dead_battery(n)
    n.add("Load", "off", bus="b", p_set=9.0, active=False)
    n.add("Store", "off", bus="b", active=False)
    _add_dead_multiport_link(n)
    dead_link = n.links.index[~n.links.active][0]
    old = [
        (cls, attr, dead_link if cls == "Link" else "off")
        for cls, attrs in {
            "Line": ("p0", "p1", "q0", "q1"),
            "Transformer": ("p0", "p1", "q0", "q1"),
            "Link": ("p0", "p1", "p2"),
            **dict.fromkeys(
                ("Generator", "ShuntImpedance", "StorageUnit", "Load", "Store"),
                ("p", "q"),
            ),
        }.items()
        for attr in attrs
    ]
    for cls, attr, name in old:
        n.c[cls].dynamic[attr][name] = 7.0
    n.storage_units_t.state_of_charge["off"] = 7.0  # no result of a flow
    run_pf(n)
    _assert_v_at_b(n, _v_at_b())
    assert {(c, a, n.c[c].dynamic[a].at["now", i]) for c, a, i in old} == {
        (c, a, 0.0) for c, a, _ in old
    }
    assert n.storage_units_t.state_of_charge.at["now", "off"] == 7.0


def test_a_part_switched_off_after_a_flow_gives_none_in_the_next():
    n = _pf_case()
    n.add("Line", "off", bus0="a", bus1="b", x=20.0, r=2.0, s_nom=100.0)
    n.add("StorageUnit", "off", bus="b", p_nom=30.0, p_set=20.0)
    n.add("Store", "off", bus="b", e_nom=30.0, p_set=7.0)
    n.add("Load", "off", bus="b", p_set=11.0)
    outputs = [("Line", "p0"), ("StorageUnit", "p"), ("Store", "p"), ("Load", "p")]
    run_pf(n)
    assert all(abs(n.c[c].dynamic[a]["off"].iloc[0]) > 5.0 for c, a in outputs)
    for cls, _ in outputs:
        n.c[cls].static.loc["off", "active"] = False
    run_pf(n)
    _assert_v_at_b(n, _v_at_b())
    assert all(n.c[c].dynamic[a]["off"].iloc[0] == 0.0 for c, a in outputs)


def _link_fed_island() -> pypsa.Network:
    n = _pf_case()
    _hours(n)
    n.add("Bus", ["i", "j"], v_nom=110.0)
    n.add("Generator", "dead", bus="i", active=False)
    n.add("Line", "ij", bus0="i", bus1="j", x=20.0, r=2.0, s_nom=100.0)
    n.add("Link", "feed", bus0="a", bus1="i", p_nom=50.0, p_set=20.0)
    n.add("Load", "part", bus="j", p_set=20.0)
    return n


def test_a_link_fed_island_that_leaves_its_losses_to_a_dead_unit_is_refused():
    n = _link_fed_island()
    # The losses by the same fixed point: I²R and I²X of 20 MW at j.
    z = complex(2.0, 20.0) / 121.0
    v = 1 + 0j
    for _ in range(200):
        v = 1 - z * np.conj(0.2 / v)
    loss = abs(0.2 / v) ** 2 * z * 100.0
    with pytest.raises(ValueError, match="would need up to") as refused:
        run_pf(n)
    assert f"{loss.real:.3g} MW and {loss.imag:.3g} Mvar" in str(refused.value)


def test_a_snapshot_that_does_not_converge_is_not_judged():
    n = _link_fed_island()
    n.lines.loc["ij", ["r", "x"]] = [1e-9, 1e-6]
    # Hour 0 is balanced; hour 1 asks for more than the line can carry.
    n.lines.loc["ij", "x"] = 20.0
    n.loads_t.p_set["part"] = [0.0, 1e5]
    n.links_t.p_set["feed"] = [0.0, 20.0]
    result, _ = run_pf(n)
    island = n.buses.at["i", "sub_network"]
    assert result["converged"][island].tolist() == [True, False]
    assert (n.generators_t.p["dead"] == 0.0).all()


@pytest.mark.parametrize("attr", ["p", "q"])
@pytest.mark.parametrize(
    ("value", "x_tol", "refused"),
    [
        (0.9e-3, 1e-6, False),
        (1.1e-3, 1e-6, True),
        (-1.1e-3, 1e-6, True),
        (4e-3, 5e-3, False),
        (5e-3, 5e-3, False),  # the limit itself passes
        (np.nan, 1e-6, True),
        (np.inf, 1e-6, True),
    ],
)
def test_the_limit_on_a_dead_units_output(attr, value, x_tol, refused):
    n = _link_fed_island()
    n.determine_network_topology()
    sub = n.buses.at["i", "sub_network"]
    result = {"converged": pd.DataFrame({sub: [False, True]}, index=n.snapshots)}
    for name in ("p", "q"):
        n.generators_t[name]["dead"] = 0.0
    n.generators_t[attr]["dead"] = [9.0, value]  # hour 0 did not converge
    island = [pd.Index(["i", "j"])]
    if refused:
        with pytest.raises(ValueError, match="switched off"):
            inactive_parts.refuse_unserved(n, island, result, x_tol)
    else:
        inactive_parts.refuse_unserved(n, island, result, x_tol)


@pytest.mark.parametrize(
    "flags", [None, {}, {"converged": pd.DataFrame()}, "text", "nan"]
)
def test_an_unreadable_convergence_is_not_balanced(flags):
    n = _link_fed_island()
    n.determine_network_topology()
    if flags == "nan":
        sub = n.buses.at["i", "sub_network"]
        flags = {"converged": pd.DataFrame({sub: [True, np.nan]}, index=n.snapshots)}
    n.generators_t.p["dead"] = 0.0
    n.generators_t.q["dead"] = 0.0
    with pytest.raises(ValueError, match="an unknown MW and an unknown Mvar"):
        inactive_parts.refuse_unserved(n, [pd.Index(["i", "j"])], flags)


def test_the_pf_mode_keeps_no_refused_flow():
    """``run_simulation`` calls ``run_pf`` without the AC stage's restore."""
    n = _pf_case()
    _hours(n, 1)
    _add_dead_island(n)
    n.add("Load", "part", bus="i", p_set=5.0)
    n.buses.loc["a", "control"] = "Slack"  # the pre-flight check asks for one
    n.buses_t.v_mag_pu = pd.DataFrame(0.5, index=n.snapshots, columns=n.buses.index)
    n.lines_t.p0 = pd.DataFrame(7.0, index=n.snapshots, columns=n.lines.index)
    n.buses_t.v_mag_pu.columns.name = n.lines_t.p0.columns.name = "name"
    log: queue.SimpleQueue = queue.SimpleQueue()
    run = (SolverConfig(mode="pf"), n, threading.RLock(), threading.Event(), log)
    status, condition = run_simulation(*run)
    assert status not in ("ok", "optimal")
    assert (n.buses_t.v_mag_pu == 0.5).all().all()
    assert (n.lines_t.p0 == 7.0).all().all()
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    assert any("Switch a generator on there" in line for line in lines)


def test_a_part_may_have_any_name():
    n = _pf_case()
    n.add("Link", "self", bus0="a", bus1="b", p_nom=30.0, active=False)
    n.links_t.p_set["self"] = 30.0
    run_pf(n)
    _assert_v_at_b(n, _v_at_b())


def test_pypsa_never_reads_a_storage_units_control():
    """Why ``without_inactive`` leaves StorageUnit.control alone."""
    n = _pf_case()
    n.add("StorageUnit", "on", bus="b", control="PV", p_nom=30.0)
    n.determine_network_topology()
    assert n.buses.at["b", "control"] == "PQ"


def _add_dead_island(n) -> None:
    n.add("Bus", ["i", "j"], v_nom=110.0)
    n.add("Generator", "dead", bus="j", p_nom=10.0, active=False)
    n.add("Line", "ij", bus0="i", bus1="j", x=20.0, r=2.0, b=1e-3, s_nom=100.0)


@pytest.mark.parametrize("number", [1, 5, 6])
def test_an_empty_island_without_a_source_gives_nothing_and_is_named(number):
    """Its line charging must not read as output of the switched-off unit."""
    n = _pf_case()
    _add_dead_island(n)
    for i in range(1, number):
        n.add("Bus", f"lone {i}", v_nom=110.0)
        n.add("Generator", f"lone {i}", bus=f"lone {i}", active=False)
    before = _inputs(n)
    log: list[str] = []
    run_pf(n, log.append)
    _assert_v_at_b(n, _v_at_b())
    assert n.generators_t.p.at["now", "dead"] == 0.0
    assert n.generators_t.q.at["now", "dead"] == 0.0
    assert len(log) == 1
    assert f"{number} island(s) have no active generator" in log[0]
    assert "(bus i" in log[0]
    assert ("..." in log[0]) == (number > 5)
    run_pf(n)  # without a phase callback too
    _assert_inputs(n, before)


TO_SERVE = {
    "Load": {"bus": "i", "p_set": 5.0},
    "StorageUnit": {"bus": "i", "p_nom": 5.0, "p_set": -5.0},
    "Store": {"bus": "i", "e_nom": 5.0, "p_set": -5.0},
    "Link": {"bus0": "i", "bus1": "a", "p_nom": 5.0, "p_set": 5.0},
}


@pytest.mark.parametrize("cls", TO_SERVE)
def test_an_island_only_a_dead_unit_could_serve_is_refused_by_name(cls):
    n = _pf_case()
    _add_dead_island(n)
    n.add(cls, "part", **TO_SERVE[cls])
    before = _inputs(n)
    with pytest.raises(ValueError, match="switched off") as refused:
        run_pf(n)
    for word in (
        "'dead'",
        "island of bus 'i'",
        f"{cls} 'part' would need up to 5.",
        "Switch a generator on",
    ):
        assert word in str(refused.value)
    _assert_inputs(n, before)
    # Switching the part off is one of the two ways out the message names.
    n.c[cls].static.loc["part", "active"] = False
    run_pf(n)


def test_the_refusal_counts_neither_old_results_nor_the_seed():
    n = _pf_case()
    n.add("Bus", ["i", "lv"], v_nom=[110.0, 20.0])
    n.add("Transformer", "t", bus0="b", bus1="lv", x=0.1, s_nom=50.0, phase_shift=30.0)
    n.add("Generator", "dead", bus="i", active=False)
    n.add("Load", "part", bus="i", p_set=5.0)
    n.generators_t.p["dead"] = 40.0
    n.generators_t.q["dead"] = 40.0
    with pytest.raises(ValueError, match="need up to 5 MW and 0 Mvar"):
        run_pf(n)
    n.loads.loc["part", "p_set"] = 0.0
    for old in (40.0, np.nan):
        n.generators_t.p["dead"] = old
        n.generators_t.q["dead"] = old
        assert run_pf(n)[1] == ["t"]
        assert n.generators_t.p.at["now", "dead"] == 0.0


@pytest.mark.parametrize("loads", [3, 4])
def test_an_island_that_needs_only_reactive_power_is_refused_too(loads):
    n = _pf_case()
    n.add("Bus", "i", v_nom=110.0)
    n.add("Generator", "dead", bus="i", active=False)
    n.add("Load", [f"l{i + 1}" for i in range(loads)], bus="i", q_set=2.0 / loads)
    more = r"\.\.\." if loads > 3 else ""
    with pytest.raises(ValueError, match=rf"'l3'{more} would .* 0 MW and 2 Mvar"):
        run_pf(n)


@pytest.mark.parametrize("old", [7.0, np.nan])
@pytest.mark.parametrize("load", [0.0, 6.0])
def test_a_heat_bus_a_link_feeds_needs_no_generator(load, old):
    """A switched-off boiler is PyPSA's slack there, but gives nothing."""
    n = _pf_case()
    n.add("Bus", "heat", carrier="heat")
    n.add("Generator", "boiler", bus="heat", p_nom=9.0, active=False)
    n.add("Load", "heat load", bus="heat", p_set=load)
    n.add("Link", "hp", bus0="a", bus1="heat", efficiency=3.0, p_set=load / 3.0)
    # An old result must not count against it; there is no seed to clear it.
    n.generators_t.p["boiler"] = old
    n.generators_t.q["boiler"] = old
    log: list[str] = []
    result, seeded_by = run_pf(n, log.append)
    assert seeded_by == []
    assert bool(result["converged"].all().all())
    _assert_v_at_b(n, _v_at_b())
    assert n.links_t.p1.at["now", "hp"] == pytest.approx(-load)
    assert n.generators_t.p.at["now", "boiler"] == 0.0
    assert "no active generator" in log[0] and "heat" in log[0]


@pytest.mark.parametrize("seeded", [False, True])
def test_pf_restores_the_inputs_when_it_raises(seeded):
    n = _pf_case()
    for add_dead in (
        _add_dead_shunt,
        _add_dead_regulator,
        _add_dead_battery,
        _add_dead_multiport_link,
    ):
        add_dead(n)
    n.generators.loc["slack", "control"] = "PQ"  # promoted for the call
    if seeded:
        n.add("Bus", "d", v_nom=20.0)
        n.add(
            "Transformer", "t", bus0="b", bus1="d", x=0.1, s_nom=50.0, phase_shift=30.0
        )
    before = _inputs(n)

    def boom(*_a, **_k):
        raise RuntimeError("pf failed")

    n.pf = boom
    with pytest.raises(RuntimeError, match="pf failed"):
        run_pf(n)
    _assert_inputs(n, before)


# ── results solved before the fix ─────────────────────────────────

# Input digests (plain, exact) of `_ring()` on master 4ac43655, never by this branch.
MASTER_FP = {
    None: (
        "7bd6919307cf8f586c0daccf6accb25207dd547763c48fd1efdb9475b9a1dd6f",
        "b2f8791a195c717229bde953cc6a0494ee64498fdb21d8c2cd4a455665c6e0c8",
    ),
    _dead_diagonal: (
        "a174d3f22ba80275565de6ef5b01f997ca1397da27f7d314b4427e0f89f3d254",
        "1179937ae5f4b0ef281762037c177078e43ae7e03386aa4f6f050cd54a3ab6d6",
    ),
    _dead_transformer: (
        "64d49148800ee73f198954adf4aa041b048c5dee5f807f8734c070a0c0ed4118",
        "9dccd71bc95aec8ada7a84becaa711aba1e5704708bd17ca040322e49188666b",
    ),
}


@pytest.mark.parametrize("add_dead", MASTER_FP)
def test_only_a_dead_branch_puts_an_earlier_run_out_of_date(add_dead):
    n = _ring()
    if add_dead:
        add_dead(n)
    for now, then in zip(_fps(n), MASTER_FP[add_dead], strict=True):
        assert (now == then) == (add_dead is None)


# `_control_case(None)`'s on the same master, before and after a solve there.
MASTER_FP_DEAD_FIRST = (
    "0e88ff22a23a80bde2f751191c08993d9be2cf79de5af17d872e1520f5a11868",
    "1668a9408bd8f1357d083df309b386750d7de75487bd2c648caefb7cf5be110e",
)


@pytest.mark.parametrize("exact", [False, True])
@pytest.mark.parametrize("control", ["PQ", "Slack"])
def test_a_dead_unit_listed_first_keeps_an_earlier_run_current(control, exact):
    """Master made the dead unit Slack and saved it so; its results were right."""
    n = _control_case(None)
    n.generators.loc["dead", "control"] = control
    recorded = MASTER_FP_DEAD_FIRST[exact]

    def current(value):
        return matching_input_fingerprint(_fp_ctx(n), value, exact=exact)

    assert current(recorded) == recorded
    stamped = _fps(n)[exact]  # a run of this version
    _solve(n)
    assert _fps(n)[exact] == current(stamped) == stamped
    n.loads_t.p_set["load"] += 1.0
    assert current(recorded) != recorded and current(stamped) != stamped


@pytest.mark.parametrize("exact", [False, True])
def test_a_digest_of_one_form_never_vouches_for_the_other(exact):
    """With a dead unit two walks run, for both forms at once where a caller reads both."""
    n = _control_case(None)
    mine = {_fps(n)[exact], MASTER_FP_DEAD_FIRST[exact]}
    for recorded in (*_fps(n), *MASTER_FP_DEAD_FIRST):
        ctx = _fp_ctx(n)
        with one_input_walk():
            known = matching_input_fingerprint(ctx, recorded, exact=exact)
        assert (known == recorded) == (recorded in mine)


# ── the app's own calls ───────────────────────────────────────────


def _sclopf(n, outages) -> None:
    _optimal(
        n.optimize.optimize_security_constrained(
            branch_outages=tuple(outages), solver_name="highs", log_to_console=False
        )
    )


def test_the_apps_outage_list_may_name_a_dead_branch():
    """X4: ``resolve_branch_outages`` lists dead lines too; they are no outage."""
    kept = _ring()
    _dead_diagonal(kept)
    removed = _without_dead(kept)
    config = SolverConfig(sclopf_include_all_lines=True)
    outages = resolve_branch_outages(kept, config)
    assert ("Line", "dead") in outages
    logs = []
    for n in (kept, removed):
        listed = resolve_branch_outages(n, config)
        _sclopf(n, listed)
        logs.append([])
        _log_sclopf_post_solve(n, n.snapshots, 0, listed, logs[-1].append)
    _same_solution(kept, removed)
    assert len(logs[0]) == 5  # a header and the four live outages
    assert sorted(logs[0][1:]) == sorted(logs[1][1:])


def test_a_list_of_dead_outages_only_is_the_plain_solve():
    kept, plain = _ring(), _ring()
    _dead_diagonal(kept)
    _sclopf(kept, [("Line", "dead")])
    _solve(plain)
    _same_solution(kept, plain)


@pytest.mark.parametrize("picked", ["a", "b"])
def test_the_ac_stage_names_the_slack_bus_the_flow_used(picked):
    """The flow's slack is on a, the active unit's bus, whatever was picked."""
    n = pypsa.Network()
    n.add("Bus", ["a", "b"], v_nom=110.0)
    n.add("Generator", "off", bus="b", p_nom=990.0, active=False)
    n.add("Generator", "on", bus="a", p_nom=100.0, marginal_cost=1.0)
    n.add("Load", "load", bus="b", p_set=50.0, q_set=20.0)
    n.add("Line", "ab", bus0="a", bus1="b", x=20.0, r=2.0, s_nom=100.0)
    _solve(n)
    n.buses["control"] = "PQ"
    n.buses.loc[picked, "control"] = "Slack"  # the pick then goes by this mark
    log: queue.Queue = queue.Queue()
    out = ac_pf_service.run_ac_pf_stage(n, SolverConfig(), log)
    lines = [str(line) for line in log.queue]
    assert any(f"Slack bus = '{picked}'" in line for line in lines)
    assert n.buses.index[n.buses["control_solved"] == "Slack"].tolist() == ["a"]
    assert out["ac_pf_slack_bus_used"] == "a"
    said = [line for line in lines if "The flow used slack bus" in line]
    assert len(said) == (picked == "b")
    assert all("slack bus 'a'" in line for line in said)
    v = out["ac_pf_results"]["buses_t.v_mag_pu"]["b"].iloc[0]
    assert v == pytest.approx(abs(_v_at_b()), abs=1e-6)


def test_the_ac_stage_passes_the_refusal_on_and_keeps_the_lp():
    n = _pf_case()
    n.generators.loc["slack", "marginal_cost"] = 1.0
    _solve(n)
    _add_dead_island(n)
    n.add("Load", "part", bus="i", p_set=5.0)
    n.generators_t.p["dead"] = 0.0
    n.loads_t.p["part"] = 5.0
    n.lines_t.p0["ij"] = 0.0
    lp = {
        "p": n.generators_t.p.copy(),
        "p0": n.lines_t.p0.copy(),
        "p_set": n.generators_t.p_set.copy(),
    }
    log: queue.Queue = queue.Queue()
    with pytest.raises(ValueError, match="island of bus 'i'"):
        ac_pf_service.run_ac_pf_stage(n, SolverConfig(), log)
    assert any("Switch a generator on there" in str(line) for line in log.queue)
    pd.testing.assert_frame_equal(n.generators_t.p, lp["p"])
    pd.testing.assert_frame_equal(n.lines_t.p0, lp["p0"])
    pd.testing.assert_frame_equal(n.generators_t.p_set, lp["p_set"])
