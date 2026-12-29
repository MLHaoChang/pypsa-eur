"""After a run, a switched-off part shows no results (e2e-2026-12-22 grid audit, issue 28).

PyPSA writes only the results of the active parts, so a part that was on in an earlier run kept its old
values. It also writes the demand of a load that is off.
"""

from __future__ import annotations

import queue
import threading

import pandas as pd
import pypsa
import pytest

from services.solver import inactive_parts
from services.solver_service import SolverConfig, run_simulation

OFF = [
    ("Line", "l2"),
    ("Transformer", "t2"),
    ("Link", "k2"),
    ("Load", "d2"),
    ("Generator", "g2"),
    ("StorageUnit", "s2"),
    ("Store", "e2"),
]


def _network(periods=None) -> pypsa.Network:
    """Every kind of part twice; the second of each is the one switched off later."""
    n = pypsa.Network()
    if periods:
        hours = pd.MultiIndex.from_product(
            [periods, range(4)], names=["period", "timestep"]
        )
        n.set_snapshots(hours)
        n.investment_periods = periods
    else:
        n.set_snapshots(range(4))
    n.add("Bus", ["a", "b"], v_nom=110.0)
    n.add("Bus", "c", v_nom=20.0)
    span = {"build_year": 2030, "lifetime": 40.0} if periods else {}
    n.add("Generator", "g1", bus="a", p_nom=300.0, marginal_cost=10.0, **span)
    n.add(
        "Generator",
        "g2",
        bus="a",
        p_nom=60.0,
        marginal_cost=1.0,
        p_max_pu=[1.0, 0.0] * (len(n.snapshots) // 2),
        **span,
    )
    n.add("Load", ["d1", "d2"], bus="c", p_set=[50.0, 20.0])
    n.add("Line", ["l1", "l2"], bus0="a", bus1="b", x=1.0, r=0.01, s_nom=200.0, **span)
    n.add(
        "Transformer",
        ["t1", "t2"],
        bus0="b",
        bus1="c",
        x=0.1,
        r=0.01,
        s_nom=200.0,
        **span,
    )
    n.add(
        "Link", ["k1", "k2"], bus0="a", bus1="c", p_nom=[1.0, 5.0], p_min_pu=0.5, **span
    )
    n.add("StorageUnit", ["s1", "s2"], bus="c", p_nom=5.0, max_hours=2.0, **span)
    n.add("Store", ["e1", "e2"], bus="c", e_nom=10.0, **span)
    return n


def _run(n, **config):
    return tuple(
        run_simulation(
            SolverConfig(**config),
            n,
            threading.Lock(),
            threading.Event(),
            queue.SimpleQueue(),
            state_update=lambda **_: None,
        )
    )


def _outputs(n, component, name) -> dict[str, pd.Series]:
    c = n.c[component]
    kinds = c.defaults
    names = kinds.index[
        kinds["status"].str.startswith("Output") & kinds["varying"].astype(bool)
    ]
    return {a: c.dynamic[a][name] for a in names if name in c.dynamic[a]}


MODES = {
    "single": (None, {}),
    "rolling": (
        None,
        {"solve_strategy": "rolling", "rolling_horizon": 2, "rolling_overlap": 0},
    ),
    "staged": ([2030, 2040], {"multi_investment_periods": True}),
    "myopic": (
        [2030, 2040],
        {"multi_investment_periods": True, "solve_strategy": "myopic"},
    ),
    "sclopf": (None, {"sclopf": True, "sclopf_extra_lines": ["l1"]}),
}


@pytest.mark.parametrize("mode", MODES)
def test_a_part_switched_off_after_a_run_shows_nothing_after_the_next(mode):
    periods, config = MODES[mode]
    n = _network(periods)
    assert _run(n, **config)[0] == "ok"
    for component, name in OFF:
        for attribute in _outputs(n, component, name):  # an old value everywhere
            n.c[component].dynamic[attribute][name] = 7.0
    for component, name in OFF:
        n.c[component].static.loc[name, "active"] = False
    assert _run(n, **config)[0] == "ok"
    for component, name in OFF:
        for attribute, values in _outputs(n, component, name).items():
            assert (values == 0).all(), (component, attribute)
    assert n.loads_t.p["d1"].tolist() == [50.0] * len(n.snapshots)
    assert n.generators_t.p["g1"].min() > 40


@pytest.mark.parametrize("mode", MODES)
def test_the_size_a_run_gave_a_part_is_gone_after_the_next(mode):
    periods, config = MODES[mode]
    n = _network(periods)
    sized = [(c, x) for c, x in OFF if c != "Load"]
    for component, name in sized:
        c = n.c[component]
        size = c._operational_attrs["nom"]
        c.static.loc[
            name, [f"{size}_extendable", f"{size}_max", "capital_cost", f"{size}_opt"]
        ] = [True, 100.0, 5.0, 77.0]
        c.static.loc[name, "active"] = False
    n.generators.loc["g1", "p_nom_opt"] = 77.0
    assert _run(n, **config)[0] == "ok"
    for component, name in sized:
        c = n.c[component]
        assert c.static.at[name, c._operational_attrs["nom"] + "_opt"] == 0, component
        assert c.static.at[name, c._operational_attrs["nom_extendable"]], component
    assert n.generators.at["g1", "p_nom_opt"] == 300


def test_a_failed_run_keeps_the_results_of_the_last_one():
    n = _network()
    assert _run(n)[0] == "ok"
    kept = n.lines_t.p0["l2"].copy()
    n.lines.loc["l2", "active"] = False
    n.loads.loc["d1", "p_set"] = 9000.0
    assert _run(n)[0] != "ok"
    pd.testing.assert_series_equal(n.lines_t.p0["l2"], kept)


def test_fixed_sizes_and_inputs_of_a_switched_off_part_stay():
    n = _network()
    assert _run(n)[0] == "ok"
    n.generators.loc["g2", "active"] = False
    static, series = n.generators.loc["g2"].copy(), n.generators_t.p_max_pu["g2"].copy()
    inactive_parts.zero_inactive_results(n)
    pd.testing.assert_series_equal(n.generators.loc["g2"], static)
    pd.testing.assert_series_equal(n.generators_t.p_max_pu["g2"], series)
