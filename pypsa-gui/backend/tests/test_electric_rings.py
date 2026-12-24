"""In a ring on electric buses power splits by reactance, whatever the bus carrier is called (E1-53).

By hand: a load at b, power at a, lines a-b, a-c, c-b with x = 1 each and r = 0.1, 0.7, 0.7. By reactance a third
goes over c, so a–b with 10 MW lets 15 MW through. By resistance 0.1 / 1.5 goes over c, and only 10.71 MW pass.
"""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from services.solver import open_branches, solve_rules
from services.solver.adequacy import reserve_margin_facts
from services.solver_service import SolverConfig
from tests.test_margin_import_cap import _cfg, _per

BY_REACTANCE, BY_RESISTANCE = 15.0, 10.0 * 1.5 / 1.4


def _ring(*carriers, hours=2, transformer=False):
    n = pypsa.Network()
    n.set_snapshots(range(hours))
    names = carriers * 3 if len(carriers) == 1 else carriers
    n.add("Bus", ["a", "b", "c"], v_nom=220.0, carrier=list(names))
    n.add("Generator", "cheap", bus="a", carrier="gas", p_nom=100.0, marginal_cost=1.0)
    n.add("Generator", "dear", bus="b", carrier="oil", p_nom=100.0, marginal_cost=90.0)
    n.add("Load", "load", bus="b", p_set=50.0)
    ends = {"ab": ("a", "b", 0.1), "ac": ("a", "c", 0.7), "cb": ("c", "b", 0.7)}
    for name, (bus0, bus1, r) in ends.items():
        n.add("Line", name, bus0=bus0, bus1=bus1, x=1.0, r=r, s_nom=10.0)
    if transformer:
        n.remove("Line", "ab")
        kw = {"model": "pi", "x": 10 / 220**2, "r": 1 / 220**2, "s_nom": 10.0}
        n.add("Transformer", "ab", bus0="a", bus1="b", **kw)
    return n


def _solve(n, **kw):
    status = n.optimize(solver_name="highs", log_to_console=False, **kw)
    assert status[1] == "optimal"
    return float(n.generators_t.p["cheap"].iloc[0])


@pytest.mark.parametrize(
    "name",
    [
        "AC",
        "ac",
        "",
        "electricity",
        "Electricity",
        "el",
        "MV",
        "HV",
        "low voltage",
        "20 kV",
        "grid",
    ],
)
def test_every_name_but_direct_current_splits_by_reactance_as_in_the_load_flow(name):
    n = _ring(name)
    assert _solve(n) == pytest.approx(BY_REACTANCE)
    solved = n.lines_t.p0.copy()
    n.generators_t.p_set = n.generators_t.p.copy()
    n.lpf()
    pd.testing.assert_frame_equal(
        solved, n.lines_t.p0, check_names=False, atol=1e-6, check_exact=False
    )


@pytest.mark.parametrize(
    "name", ["DC", "dc", "HVDC", "UHVDC", "EHVDC", "LVDC", "dc bus"]
)
def test_direct_current_still_splits_by_resistance(name):
    assert _solve(_ring(name)) == pytest.approx(BY_RESISTANCE)


@pytest.mark.parametrize(
    "carriers",
    [
        ("electricity", "AC", ""),
        ("AC", "", "el"),
        ("AC", "MV", "MV"),
        ("MV", "AC", "HV"),
    ],
)
def test_a_ring_that_mixes_the_names(carriers):
    assert _solve(_ring(*carriers)) == pytest.approx(BY_REACTANCE)


def test_a_transformer_in_the_ring():
    assert _solve(_ring("electricity", transformer=True)) == pytest.approx(
        _solve(_ring("AC", transformer=True))
    )


def test_n_1_security_gives_the_same_plan_under_each_name():
    plans = []
    for name in ("AC", "electricity"):
        n = _ring(name)
        n.add("Line", "ab2", bus0="a", bus1="b", x=1.0, r=0.1, s_nom=10.0)
        status = n.optimize.optimize_security_constrained(
            branch_outages=pd.Index(["ab2"]), solver_name="highs", log_to_console=False
        )
        assert status[1] == "optimal"
        plans.append(float(n.generators_t.p["cheap"].iloc[0]))
    assert plans[0] == pytest.approx(BY_REACTANCE) == plans[1]


@pytest.mark.parametrize("name", ["AC", "electricity", ""])
def test_the_reserve_margin_counts_the_same(name):
    n = _ring(name)
    n.remove("Generator", "dear")
    assert _per(reserve_margin_facts(n, _cfg()))["firm_fixed_mw"] == pytest.approx(
        BY_REACTANCE * 0.95  # a plant without outage data counts with 95 %
    )


def test_only_a_plan_with_such_a_ring_reads_out_of_date():
    rule, cfg = "electric_rings_split_by_reactance", SolverConfig()
    assert rule in solve_rules.touching(_ring("electricity"), cfg)
    assert rule in solve_rules.touching(_ring("AC", "AC", ""), cfg)
    assert rule in solve_rules.touching(_ring("MV"), cfg)
    assert rule not in solve_rules.touching(_ring("AC"), cfg)
    assert rule not in solve_rules.touching(_ring("DC"), cfg)
    n = _ring("electricity")
    n.lines.at["cb", "active"] = False
    assert not open_branches.renamed_rings(n, n.snapshots)
