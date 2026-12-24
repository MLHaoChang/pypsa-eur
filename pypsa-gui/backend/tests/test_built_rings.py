# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A line that the solve sizes has the impedance of the size it gets (E1-42)."""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.solver import built_rings
from services.solver.built_rings import Search


def _solver(n, **kw):
    return lambda: n.optimize(
        solver_name="highs", include_objective_constant=False, **kw
    )


def _ring(**ab) -> pypsa.Network:
    """Cheap power at a, 150 MW used at b. A candidate a-b beside a-c-b with 60 MW on each line, all of 10 ohm."""
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", ["a", "b", "c"], v_nom=110.0)
    n.add("Load", "use", bus="b", p_set=[150.0, 90.0])
    n.add("Generator", "unit", bus="a", p_nom=300.0, marginal_cost=1.0)
    n.add("Generator", "dear", bus="b", p_nom=1e4, marginal_cost=100.0)
    size = {"s_nom": 50.0, "s_nom_max": 300.0, "capital_cost": 20.0}
    n.add("Line", "ab", bus0="a", bus1="b", x=10.0, s_nom_extendable=True, **size | ab)
    n.add("Line", ["ac", "cb"], bus0=["a", "c"], bus1=["c", "b"], x=10.0, s_nom=60.0)
    return n


def _by_hand(n, sizes: dict[str, float]) -> float:
    """The cost with these sizes, on a copy in which the lines are typed in as they would be built."""
    if n.is_solved:
        n.model.solver_model = None
    m = n.copy()
    paid = 0.0
    for name, size in sizes.items():
        if size <= 0:
            m.remove("Line", name)
            continue
        today = m.lines.at[name, "s_nom"]
        m.lines.at[name, "x"] *= today / size if today > 0 else 1.0
        m.lines.loc[name, ["s_nom", "s_nom_extendable"]] = [size, False]
        paid += size * m.lines.at[name, "capital_cost"]
    status = m.optimize(solver_name="highs", include_objective_constant=False)
    return m.objective + paid if status[1] == "optimal" else np.inf


def test_the_plan_is_the_cheapest_of_all_sizes_by_hand():
    n = _ring()
    n.optimize(solver_name="highs")
    plain = _by_hand(n, {"ab": n.lines.at["ab", "s_nom_opt"]})
    report = Search(n, n.snapshots, _solver(n)).run()
    cheapest = min(_by_hand(n, {"ab": size}) for size in np.arange(0.0, 301.0, 2.5))
    assert report.cost <= cheapest * (1 + 1e-4) < plain
    assert _by_hand(n, {"ab": n.lines.at["ab", "s_nom_opt"]}) == pytest.approx(
        report.cost, rel=1e-6
    )
    assert report.bound <= report.cost
    assert n.lines.loc["ab", ["s_nom", "s_nom_max", "x"]].tolist() == [50, 300, 10]


def _random(seed: int, count: int, unit: float = 0.0) -> pypsa.Network:
    r = np.random.default_rng(seed)
    n = pypsa.Network()
    n.set_snapshots(range(2))
    buses = [f"b{i}" for i in range(5)]
    n.add("Bus", buses, v_nom=110.0)
    n.add("Load", buses, bus=buses, p_set=r.uniform(10, 60, (2, 5)))
    n.add("Generator", buses, bus=buses, p_nom=r.uniform(20, 200, 5))
    n.generators["marginal_cost"] = r.uniform(1, 60, 5)
    n.add("Generator", [f"dear {b}" for b in buses], bus=buses, p_nom=1e3)
    n.generators.loc[n.generators.marginal_cost == 0, "marginal_cost"] = 300.0
    pairs = [(i, (i + 1) % 5) for i in range(5)] + [(0, 2)]
    for k, (i, j) in enumerate(pairs):
        size = {"s_nom": r.uniform(15, 60), "x": r.uniform(3, 30)}
        n.add("Line", f"L{k}", bus0=buses[i], bus1=buses[j], **size)
    for k in range(count):
        i, j = r.choice(5, 2, replace=False)
        size = {"s_nom": 40.0, "x": r.uniform(3, 30), "s_nom_max": 150.0}
        n.add(
            "Line",
            f"C{k}",
            bus0=buses[i],
            bus1=buses[j],
            s_nom_extendable=True,
            capital_cost=r.uniform(3, 60),
            s_nom_mod=unit,
            **size,
        )
    return n


@pytest.mark.parametrize("seed", range(8))
def test_random_networks_match_a_grid_of_sizes(seed):
    n = _random(seed, 2)
    report = Search(n, n.snapshots, _solver(n)).run()
    grid = [0, 15, 30, 50, 75, 100, 150]
    cheapest = min(
        _by_hand(n, {"C0": a, "C1": b}) for a, b in itertools.product(grid, grid)
    )
    assert report.cost <= cheapest * (1 + 1e-4)
    sizes = n.lines.s_nom_opt[["C0", "C1"]].to_dict()
    assert _by_hand(n, sizes) == pytest.approx(report.cost, rel=1e-5)
    assert not built_rings.misses(
        n, n.snapshots, {("Line", k): v for k, v in sizes.items() if v > 0}
    )


def test_the_prices_are_what_a_little_more_load_costs():
    n = _ring()
    Search(n, n.snapshots, _solver(n)).run()
    price = n.buses_t.marginal_price["b"]
    for hour in n.snapshots:
        cost = []
        for more in (-0.5, 0.5):
            m = _ring()
            m.loads_t.p_set = pd.DataFrame({"use": [150.0, 90.0]}, index=m.snapshots)
            m.loads_t.p_set.loc[hour, "use"] += more
            cost.append(Search(m, m.snapshots, _solver(m)).run().cost)
        assert price[hour] == pytest.approx(cost[1] - cost[0], rel=0.05)


def test_the_report_says_what_todays_kind_of_plan_really_costs():
    n = _ring()
    n.optimize(solver_name="highs", include_objective_constant=False)
    says = n.objective
    real = _by_hand(n, {"ab": n.lines.at["ab", "s_nom_opt"]})
    report = Search(n, n.snapshots, _solver(n)).run()
    assert report.plain_says == pytest.approx(says, rel=1e-6)
    assert report.plain_costs == pytest.approx(real, rel=1e-6)
    assert report.cost < report.plain_costs


def test_out_of_time_keeps_the_best_plan_that_fits():
    n, now = _random(0, 2), iter(range(10**6))
    report = Search(
        n, n.snapshots, _solver(n), seconds=8, clock=lambda: next(now)
    ).run()
    assert report.not_tried > 0
    sizes = n.lines.s_nom_opt[["C0", "C1"]].to_dict()
    assert _by_hand(n, sizes) == pytest.approx(report.cost, rel=1e-5)


def test_whole_units():
    n = _random(3, 2, unit=25.0)
    report = Search(n, n.snapshots, _solver(n)).run()
    grid = range(0, 151, 25)
    cheapest = min(
        _by_hand(n, {"C0": a, "C1": b}) for a, b in itertools.product(grid, grid)
    )
    assert (n.lines.s_nom_opt[["C0", "C1"]] % 25 == 0).all()
    assert report.cost <= cheapest * (1 + 1e-3)
