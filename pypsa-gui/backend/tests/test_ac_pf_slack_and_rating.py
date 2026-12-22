# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Coherence issue 11: the AC power flow uses the chosen slack bus and the
solved transformer rating.

PyPSA takes the slack from ``generators.control``; the choice was written to
``buses.control``, which it ignores. A transformer the solve grew kept its
per-unit impedance on the size before expansion.
"""

from __future__ import annotations

import queue

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.ac_pf_service import run_ac_pf_stage
from services.solver_service import SolverConfig
from services.validation_service import _check_stage2_ac_pf


def _solve(n):
    assert n.optimize(solver_name="highs", include_objective_constant=False) == ("ok", "optimal")
    return n


def _grid(**gen_c) -> pypsa.Network:
    """A - B - C, a generator on each, the load at B; D has no generator."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030", periods=2, freq="h"))
    n.add("Carrier", "AC")
    for b in "ABCD":
        n.add("Bus", b, v_nom=110, carrier="AC")
    for a, b in ("AB", "BC", "CD"):
        n.add("Line", a + b, bus0=a, bus1=b, x=4, r=1, s_nom=300)
    n.add("Generator", "gA", bus="A", p_nom=150, marginal_cost=10)
    n.add("Generator", "gB", bus="B", p_nom=20, marginal_cost=15)
    n.add("Generator", "gC", bus="C", **{"p_nom": 400, "marginal_cost": 20, **gen_c})
    n.add("Load", "l", bus="B", p_set=200, q_set=60)
    return n


def _run(n, bus=""):
    return run_ac_pf_stage(n, SolverConfig(ac_pf_slack_bus=bus), queue.Queue())


def test_each_chosen_bus_is_the_slack_and_is_the_one_reported():
    flows = {}
    for bus in "ABC":
        n = _solve(_grid())
        lp = n.generators_t.p.copy()
        out = _run(n, bus)
        assert out["ac_pf_converged_count"] == 2
        assert out["ac_pf_slack_bus_used"] == bus
        assert list(n.sub_networks.slack_bus) == [bus]
        moved = (out["ac_pf_results"]["generators_t.p"] - lp).abs().max()
        # The losses land on the chosen generator alone.
        assert moved[f"g{bus}"] > 0.1
        assert moved.drop(f"g{bus}").max() < 1e-6
        flows[bus] = out["ac_pf_results"]["generators_t.p"].iloc[0].round(3).tolist()
    assert len({tuple(f) for f in flows.values()}) == 3


@pytest.mark.parametrize("bus", ["D", "nowhere"])
def test_a_bus_that_cannot_be_the_slack_is_refused(bus):
    n = _solve(_grid())
    before = n.generators.control.copy()
    with pytest.raises(ValueError, match=bus):
        _run(n, bus)
    pd.testing.assert_series_equal(n.generators.control, before)
    issues = _check_stage2_ac_pf(n, SolverConfig(ac_pf_slack_bus=bus))
    assert [i.code for i in issues if i.severity == "error"] == ["stage2_slack_bus_no_generator"]


def test_an_out_of_service_generator_cannot_carry_the_slack():
    n = _grid(active=False)
    n.loads.at["l", "p_set"] = 150
    _solve(n)
    with pytest.raises(ValueError, match="C"):
        _run(n, "C")


def test_the_auto_pick_ranks_on_the_solved_size():
    n = _grid(p_nom=0, p_nom_extendable=True, capital_cost=1)
    _solve(n)
    n.generators["control"] = "PQ"  # the LP marks the first generator Slack
    assert n.generators.p_nom.idxmax() == "gA"
    n.generators.loc["gC", "p_nom_opt"] = 400.0
    out = _run(n)
    assert out["ac_pf_slack_bus_used"] == "C" == n.sub_networks.slack_bus.iloc[0]


def test_a_generator_marked_slack_is_kept_and_reported():
    n = _solve(_grid())
    n.generators["control"] = ["PQ", "Slack", "PQ"]
    assert _run(n)["ac_pf_slack_bus_used"] == "B"


def test_another_island_keeps_its_own_slack():
    n = _grid()
    for b in "XY":
        n.add("Bus", b, v_nom=110, carrier="AC")
    n.add("Line", "XY", bus0="X", bus1="Y", x=4, r=1, s_nom=300)
    n.add("Generator", "gX", bus="X", p_nom=50, marginal_cost=10)
    n.add("Generator", "gY", bus="Y", p_nom=50, marginal_cost=12)
    n.add("Load", "lx", bus="X", p_set=30)
    _solve(n)
    n.generators.loc[["gA", "gB", "gC", "gX", "gY"], "control"] = ["Slack", "PQ", "PQ", "PQ", "Slack"]
    out = _run(n, "C")
    assert out["ac_pf_slack_bus_used"] == "C"
    assert set(n.sub_networks.slack_bus) == {"C", "Y"}


def _trafo(s_nom, extendable, p=95, q=30, **kw) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots([0])
    n.add("Carrier", "AC")
    n.add("Bus", "HV", v_nom=110, carrier="AC")
    n.add("Bus", "MV", v_nom=20, carrier="AC")
    n.add("Generator", "g", bus="HV", p_nom=500, marginal_cost=10, control="Slack")
    n.add("Load", "l", bus="MV", p_set=p, q_set=q)
    n.add("Transformer", "T", bus0="HV", bus1="MV",
          **{"x": 0.12, "r": 0.004, "s_nom": s_nom, "s_nom_extendable": extendable,
             "capital_cost": 1, **kw})
    return n


FLOW = ("buses_t.v_mag_pu", "transformers_t.p0", "transformers_t.p1",
        "transformers_t.q0", "transformers_t.q1")


@pytest.mark.parametrize("before", [0, 30, 60])
def test_a_grown_transformer_equals_the_same_size_as_built(before):
    built = _run(_solve(_trafo(95, False)))
    n = _solve(_trafo(before, True))
    assert n.transformers.s_nom_opt.iloc[0] == pytest.approx(95)
    stored = n.transformers.copy()
    out = _run(n)
    assert out["ac_pf_converged_count"] == 1
    for key in FLOW:
        np.testing.assert_allclose(out["ac_pf_results"][key], built["ac_pf_results"][key], rtol=1e-6)
    pd.testing.assert_frame_equal(n.transformers, stored)


def test_a_grown_transformer_of_a_standard_type_equals_parallel_units():
    kind = "40 MVA 110/20 kV"
    built = _run(_solve(_trafo(40, False, 35, 10, type=kind, num_parallel=3, x=0, r=0)))
    n = _solve(_trafo(40, True, 35, 10, type=kind, num_parallel=1, x=0, r=0, s_nom_min=120))
    assert n.transformers.s_nom_opt.iloc[0] == pytest.approx(120)
    stored = n.transformers.copy()
    out = _run(n)
    for key in FLOW:
        np.testing.assert_allclose(out["ac_pf_results"][key], built["ac_pf_results"][key], rtol=1e-6)
    pd.testing.assert_frame_equal(n.transformers, stored)


def test_a_declined_transformer_is_left_out_of_the_flow():
    n = _trafo(95, False)
    n.add("Transformer", "option", bus0="HV", bus1="MV", x=0.12, s_nom=0,
          s_nom_extendable=True, capital_cost=1e6)
    _solve(n)
    assert n.transformers.s_nom_opt["option"] == pytest.approx(0)
    log = queue.Queue()
    out = run_ac_pf_stage(n, SolverConfig(), log)
    built = _run(_solve(_trafo(95, False)))
    v = "buses_t.v_mag_pu"
    np.testing.assert_allclose(out["ac_pf_results"][v], built["ac_pf_results"][v], rtol=1e-6)
    assert n.transformers.active.all()
    assert any("option" in m for m in log.queue)


def test_the_inputs_are_put_back_when_the_flow_raises(monkeypatch):
    n = _solve(_trafo(30, True))
    stored = {k: getattr(n, k).copy() for k in ("transformers", "generators", "buses")}

    def boom(network, *a, **k):
        assert network.transformers.at["T", "s_nom"] == pytest.approx(95)
        raise RuntimeError("no flow")

    monkeypatch.setattr("services.solver.pf_seed.run_pf", boom)
    with pytest.raises(RuntimeError, match="no flow"):
        _run(n)
    for k, df in stored.items():
        pd.testing.assert_frame_equal(getattr(n, k), df)
