"""A run with every Store switched off solves as if they were not there (grid issue 30)."""

import queue
import threading

import pandas as pd
import pypsa
import pytest

from services.solver_service import SolverConfig, run_simulation

MODES = {
    "single": {},
    "rolling": {
        "solve_strategy": "rolling",
        "rolling_horizon": 4,
        "rolling_overlap": 0,
    },
    "staged": {"multi_investment_periods": True},
    "myopic": {"multi_investment_periods": True, "solve_strategy": "myopic"},
}


def _net(
    stores: tuple[bool, ...], staged: bool = False, extendable: bool = False
) -> pypsa.Network:
    n = pypsa.Network()
    if staged:
        n.set_snapshots(
            pd.MultiIndex.from_product(
                [[2030, 2040], range(8)], names=["period", "timestep"]
            )
        )
        n.investment_periods = [2030, 2040]
    else:
        n.set_snapshots(pd.date_range("2030-01-01", periods=8, freq="h"))
    age = {"build_year": 2030, "lifetime": 40.0} if staged else {}
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", p_nom=100.0, marginal_cost=10.0, **age)
    n.add("Load", "d", bus="b", p_set=30.0)
    size = (
        {
            "e_nom_extendable": True,
            "e_nom_min": 1.0,
            "e_nom_max": 9.0,
            "capital_cost": 1.0,
        }
        if extendable
        else {}
    )
    for i, active in enumerate(stores):
        n.add(
            "Store",
            f"s{i}",
            bus="b",
            e_nom=5.0,
            e_initial=5.0,
            active=active,
            **age,
            **size,
        )
    return n


def _run(n, **config):
    log = queue.SimpleQueue()
    status = run_simulation(
        SolverConfig(**config),
        n,
        threading.Lock(),
        threading.Event(),
        log,
        state_update=lambda **_: None,
    )
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    assert tuple(status) == ("ok", "optimal"), [x for x in lines if "ERROR" in x]
    return n


@pytest.mark.parametrize("extendable", [False, True])
@pytest.mark.parametrize("mode", MODES)
def test_the_run_is_the_one_without_stores(mode, extendable):
    config = MODES[mode]
    staged = "multi_investment_periods" in config
    without = _run(_net((), staged), **config)
    all_off = _run(_net((False, False), staged, extendable), **config)
    pd.testing.assert_frame_equal(all_off.generators_t.p, without.generators_t.p)
    assert all_off.objective == pytest.approx(without.objective)
    assert (all_off.generators_t.p["g"] == 30.0).all()


def test_a_store_that_is_on_still_keeps_its_energy_balance():
    n = _run(_net((True, False)))
    # It gives the 5 MWh it starts with, and no more.
    assert n.generators_t.p["g"].sum() == pytest.approx(8 * 30.0 - 5.0)


def test_installing_twice_wraps_once(monkeypatch):
    from pypsa.optimization import optimize

    from services.solver import inactive_parts

    monkeypatch.setattr(
        pypsa.Network,
        "determine_network_topology",
        pypsa.Network.determine_network_topology.pypsa_original,
    )
    before = optimize.define_store_constraints
    inactive_parts.install()
    assert optimize.define_store_constraints is before


def test_pypsa_alone_still_needs_this():
    """Fails once PyPSA solves it itself: then take `_store_constraints` out."""
    from pypsa.optimization import optimize

    wrapped = optimize.define_store_constraints
    optimize.define_store_constraints = wrapped.__wrapped__
    try:
        with pytest.raises(IndexError):
            _net((False,)).optimize(solver_name="highs", log_to_console=False)
    finally:
        optimize.define_store_constraints = wrapped
