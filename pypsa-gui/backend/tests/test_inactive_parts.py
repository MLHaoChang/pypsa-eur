"""Switched-off parts must not shape a solve (e2e-2026-12-22 grid audit).

PyPSA 1.1.2 leaves a branch with ``active=False`` in the Kirchhoff loops of a
network without investment periods, and its ``pf()`` counts a switched-off shunt
and lets a switched-off PV generator hold its bus voltage. Each test compares
the network that keeps the dead part with the one where it is removed.
"""

from __future__ import annotations

import numpy as np
import pypsa
import pytest

from services.solver import inactive_parts
from services.solver.pf_seed import run_pf

inactive_parts.install()


def _ring() -> pypsa.Network:
    """Four buses in a ring, and a dead line across it."""
    n = pypsa.Network()
    n.add("Bus", list("abcd"), v_nom=110.0)
    n.add("Generator", "cheap", bus="a", p_nom=200.0, marginal_cost=10.0)
    n.add("Generator", "dear", bus="c", p_nom=200.0, marginal_cost=50.0)
    n.add("Load", "load", bus="c", p_set=120.0)
    for name, b0, b1, x in (("ab", "a", "b", 1.0), ("bc", "b", "c", 2.0), ("cd", "c", "d", 1.0), ("da", "d", "a", 1.0)):
        n.add("Line", name, bus0=b0, bus1=b1, x=x, r=0.01, s_nom=100.0)
    n.add("Line", "dead", bus0="b", bus1="d", x=1.0, r=0.01, s_nom=100.0, active=False)
    return n


def _solve(n):
    status = n.optimize(solver_name="highs", log_to_console=False)
    assert status == ("ok", "optimal")
    return n


def test_a_dead_line_in_a_ring_does_not_change_the_dispatch():
    kept, removed = _ring(), _ring()
    removed.remove("Line", "dead")
    _solve(kept)
    _solve(removed)
    assert removed.objective == pytest.approx(1200.0)
    assert kept.objective == pytest.approx(removed.objective)
    live = list(removed.lines.index)
    np.testing.assert_allclose(kept.lines_t.p0[live], removed.lines_t.p0[live], atol=1e-6)


@pytest.mark.parametrize("component", ["Line", "Transformer"])
def test_a_dead_parallel_branch_leaves_the_network_solvable(component):
    n = pypsa.Network()
    n.add("Bus", ["a", "b"], v_nom=110.0)
    n.add("Generator", "g", bus="a", p_nom=100.0, marginal_cost=1.0)
    n.add("Load", "load", bus="b", p_set=50.0)
    n.add(component, ["on", "off"], bus0="a", bus1="b", x=1.0, r=0.1, s_nom=100.0, active=[True, False])
    _solve(n)
    assert n.c[component].dynamic.p0["on"].iloc[0] == pytest.approx(50.0)


def test_a_network_with_nothing_switched_off_keeps_pypsas_own_loops():
    n = _ring()
    n.lines.loc["dead", "active"] = True
    ours = n.cycle_matrix()
    wrapped = pypsa.Network.determine_network_topology
    pypsa.Network.determine_network_topology = wrapped.__wrapped__
    try:
        theirs = n.cycle_matrix()
    finally:
        pypsa.Network.determine_network_topology = wrapped
    assert ours.equals(theirs)


def _pf_case() -> pypsa.Network:
    n = pypsa.Network()
    n.add("Bus", ["a", "b"], v_nom=110.0)
    n.add("Generator", "slack", bus="a", control="Slack", p_nom=100.0)
    n.add("Generator", "off", bus="b", control="PV", p_nom=100.0, active=False)
    n.add("ShuntImpedance", "bank", bus="b", b=0.01, active=False)
    n.add("Load", "load", bus="b", p_set=50.0, q_set=20.0)
    n.add("Line", "ab", bus0="a", bus1="b", x=20.0, r=2.0, s_nom=100.0)
    return n


def _newton(n) -> complex:
    """|V| at b by fixed point on the one-line circuit: V = 1 - Z conj(S/V)."""
    z = complex(2.0, 20.0) / (110.0**2 / 100.0)
    s, v = complex(0.5, 0.2), 1 + 0j
    for _ in range(200):
        v = 1 - z * np.conj(s / v)
    return v


def test_pf_ignores_a_switched_off_shunt_and_a_switched_off_regulator():
    n = _pf_case()
    result, _ = run_pf(n, snapshots=n.snapshots)
    assert bool(result["converged"].all().all())
    v = _newton(n)
    assert n.buses_t.v_mag_pu["b"].iloc[0] == pytest.approx(abs(v), abs=1e-6)
    assert n.buses_t.v_ang["b"].iloc[0] == pytest.approx(np.angle(v), abs=1e-6)
    assert n.shunt_impedances_t.q["bank"].iloc[0] == 0.0
    # the inputs come back as they were
    assert n.shunt_impedances.at["bank", "b"] == 0.01
    assert n.generators.at["off", "control"] == "PV"


def test_pf_restores_the_inputs_when_it_raises(monkeypatch):
    n = _pf_case()

    def boom(*_a, **_k):
        raise RuntimeError("pf failed")

    monkeypatch.setattr(n, "pf", boom, raising=False)
    with pytest.raises(RuntimeError):
        run_pf(n)
    assert n.shunt_impedances.at["bank", "b"] == 0.01
    assert n.generators.at["off", "control"] == "PV"
