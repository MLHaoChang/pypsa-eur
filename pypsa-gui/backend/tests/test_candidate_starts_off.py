"""E1-38: an on/off candidate is not running before the study, so it is built only where it is worth it."""

from __future__ import annotations

import queue
import threading

import pandas as pd
import pypsa
import pytest

from services.solver import candidate_start, solve_rules
from services.solver_service import SolverConfig, run_simulation

HOURS = 24
#: The year's cost of 1 MW for the 24 hours of the study.
PER_MW = 1000.0 * HOURS / 8760.0


def _net(kind, *, cost, **unit):
    """5 MW for a day; bought power at 20, or a 10 MW module that costs 1,000 per MW and year."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    n.add("Carrier", ["AC", "gas"])
    n.add("Bus", ["b", "fuel"], carrier="AC")
    n.add("Load", "l", bus="b", p_set=5.0)
    n.add("Generator", "buy", bus="b", carrier="gas", p_nom=100.0, marginal_cost=20.0)
    n.add("Generator", "gas", bus="fuel", carrier="gas", p_nom=100.0)
    where = {"bus": "b"} if kind == "Generator" else {"bus0": "fuel", "bus1": "b"}
    given = {
        "carrier": "gas",
        "committable": True,
        "p_nom_extendable": True,
        "p_nom_mod": 10.0,
        "p_nom_max": 20.0,
        "p_min_pu": 0.4,
        "capital_cost": 1000.0,
        "marginal_cost": cost,
    }
    n.add(kind, "u", **where, **{**given, **unit})
    return n


def _run(n, **settings):
    done = run_simulation(
        SolverConfig(**settings),
        n,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )
    assert done == ("ok", "optimal")
    return n.objective


@pytest.mark.parametrize("kind", ["Generator", "Link"])
@pytest.mark.parametrize("min_up", [0, 6])
def test_a_candidate_that_is_not_worth_it_is_not_built(kind, min_up):
    """Its power costs 30: buying 5 MW x 24 h at 20 is 2,400. It was 2,427, and 2,627 with 6 hours at least."""
    n = _net(kind, cost=30.0, min_up_time=min_up)
    assert n.c[kind].static.at["u", "up_time_before"] == 1  # PyPSA's default
    assert _run(n) == pytest.approx(2400.0)
    assert n.c[kind].static.at["u", "p_nom_opt"] == pytest.approx(0.0)
    assert n.c[kind].static.at["u", "up_time_before"] == 1  # the project is as it was


@pytest.mark.parametrize("kind", ["Generator", "Link"])
def test_a_candidate_that_is_worth_it_is_built_and_pays_its_start(kind):
    """Its power costs 10: 1,200 for the day, 10 MW and one start of 50."""
    n = _net(kind, cost=10.0, start_up_cost=50.0)
    assert _run(n) == pytest.approx(1200.0 + 10 * PER_MW + 50.0)
    assert n.c[kind].static.at["u", "p_nom_opt"] == pytest.approx(10.0)


def test_a_plant_that_stands_keeps_its_typed_state():
    n = _net(
        "Generator", cost=10.0, p_nom=10.0, start_up_cost=50.0, p_nom_extendable=False
    )
    n.add(
        "Generator",
        "grows",
        bus="b",
        carrier="gas",
        committable=True,
        p_nom=10.0,
        p_nom_extendable=True,
    )
    assert candidate_start.not_running(n) == []
    assert _run(
        _net(
            "Generator",
            cost=10.0,
            p_nom=10.0,
            p_nom_extendable=False,
            start_up_cost=50.0,
        )
    ) == pytest.approx(1200.0)  # it ran before: no start


def test_the_typed_state_comes_back_when_the_solve_fails():
    n = _net("Generator", cost=10.0)
    n.generators.loc["buy", "p_nom"] = 0.1
    n.loads["p_set"] = 500.0
    done = run_simulation(
        SolverConfig(),
        n,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )
    assert done[0] != "ok"
    assert n.generators.at["u", "up_time_before"] == 1


def test_which_stored_plans_read_out_of_date():
    def reached(**unit):
        return candidate_start.RULE in solve_rules.touching(
            _net("Link", cost=10.0, **unit), None
        )

    assert reached()
    assert not reached(up_time_before=0)
    assert not reached(committable=False)
    assert not reached(p_nom=10.0)
    assert not reached(p_nom=10.0, p_nom_extendable=False)
