"""N-1 security of a plan over investment periods (E3-13).

40 MW of load, two lines of 30 MW from 2030 and a third from 2040. In 2030 each of the two must be able to carry
everything when the other fails, so 30 MW is the most; in 2040 the three can bring 40.
"""

import queue
import threading

import pandas as pd
import pypsa
import pytest

from services.solver import solve_rules
from services.solver.myopic import _sizes_something
from services.solver_service import SolverConfig, run_simulation
from services.validation_service import validate_for_run

N1 = {
    "multi_investment_periods": True,
    "sclopf": True,
    "sclopf_include_all_lines": True,
}


def grid(third=2040, *, lifetime=50, sized=(), years=(10, 10)) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.set_investment_periods([2030, 2040])
    n.investment_period_weightings["years"] = list(years)
    n.add("Carrier", "AC")
    n.add("Bus", ["a", "b"], v_nom=110.0, carrier="AC")
    n.add("Load", "l", bus="b", p_set=40.0, carrier="AC")
    n.add("Generator", "cheap", bus="a", p_nom=100.0, marginal_cost=1.0, carrier="AC")
    n.add("Generator", "dear", bus="b", p_nom=100.0, marginal_cost=9.0, carrier="AC")
    for year in sized:
        n.add(
            "Generator",
            f"new_{year}",
            bus="b",
            p_nom_extendable=True,
            p_nom_max=50.0,
            capital_cost=1.0,
            marginal_cost=9.0,
            build_year=year,
            lifetime=50,
            carrier="AC",
        )
    for name, year, life in (
        ("one", 2030, 50),
        ("two", 2030, 50),
        ("three", third, lifetime),
    ):
        n.add(
            "Line",
            name,
            bus0="a",
            bus1="b",
            x=5.0,
            r=0.5,
            s_nom=30.0,
            build_year=year,
            lifetime=life,
            carrier="AC",
        )
    return n


def _solve(n, **config):
    log = queue.SimpleQueue()
    status = run_simulation(
        SolverConfig(**{**N1, **config}),
        n,
        threading.Lock(),
        threading.Event(),
        log,
        state_update=lambda **_: None,
    )
    assert tuple(status) == ("ok", "optimal")
    return n.lines_t.p0.sum(axis=1).groupby(level=0).max().round(3).to_dict()


def _refusals(n, **config):
    issues = validate_for_run(n, SolverConfig(**{**N1, **config}))
    return [i.code for i in issues if i.severity == "error"]


@pytest.mark.parametrize(
    "sized", [(), (2030,), (2030, 2040)], ids=["nothing to size", "first only", "each"]
)
@pytest.mark.parametrize("years", [(10, 10), (5, 20)])
def test_period_by_period_keeps_to_the_limits_of_each_period(sized, years):
    assert _solve(grid(sized=sized, years=years), solve_strategy="myopic") == {
        2030: 30.0,
        2040: 40.0,
    }


def test_a_period_builds_what_its_limits_ask_for():
    n = grid(sized=(2030,))
    n.remove("Generator", "dear")
    _solve(n, solve_strategy="myopic")
    assert n.generators.at["new_2030", "p_nom_opt"] == pytest.approx(10.0)


def test_a_failed_secured_solve_is_not_repeated_without_the_limits(monkeypatch):
    """With nothing to size a plain solve that fails is tried once more in another form; that form has no limits."""
    from pypsa.optimization.abstract import OptimizationAbstractMixin as Solves

    def broken(self, *args, **kwargs):
        raise RuntimeError("no secured solve")

    monkeypatch.setattr(Solves, "optimize_security_constrained", broken)
    status = run_simulation(
        SolverConfig(**N1, solve_strategy="myopic"),
        grid(),
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **_: None,
    )
    assert tuple(status) == ("error", "no secured solve")


@pytest.mark.parametrize(
    ("build", "life", "sized", "expected"),
    [
        (2030, 10, True, True),
        (2030, 10, False, False),
        (2031, 10, True, False),
        (2020, 10, True, False),
        (2020, 11, True, True),
    ],
)
def test_only_an_asset_in_service_has_a_size_to_decide(build, life, sized, expected):
    n = pypsa.Network()
    n.add("Bus", "a")
    assert not _sizes_something(n, 2030)
    n.add("Generator", "fixed", bus="a", build_year=2030, lifetime=10)
    n.add(
        "Store", "s", bus="a", e_nom_extendable=sized, build_year=build, lifetime=life
    )
    assert _sizes_something(n, 2030) is expected


def test_a_line_that_retires_counts_no_longer():
    n = grid(third=2020, lifetime=15)
    assert _solve(n, solve_strategy="myopic") == {2030: 40.0, 2040: 30.0}


@pytest.mark.parametrize(
    "change",
    [
        {"third": 2040},
        {"third": 2020, "lifetime": 15},
        {"third": 0, "lifetime": 8},
    ],
    ids=["built", "retired", "no year entered, retired"],
)
def test_one_solve_is_refused_when_the_grid_changes(change):
    assert _refusals(grid(**change)) == ["sclopf_grid_changes"]
    assert _refusals(grid(**change), sclopf=False) == []
    assert "sclopf_grid_changes" not in _refusals(
        grid(**change), multi_investment_periods=False
    )


def test_looking_ahead_is_refused_when_the_grid_changes():
    n, ahead = (
        grid(sized=(2030, 2040)),
        {"solve_strategy": "myopic", "lf_aggregate_future": True},
    )
    assert _refusals(n, **ahead) == ["sclopf_grid_changes"]
    assert _refusals(n, **ahead, sclopf_scope="current_period") == []
    assert _solve(n, **ahead, sclopf_scope="current_period") == {2030: 30.0, 2040: 40.0}


def test_a_line_without_a_year_is_there_from_the_first_period():
    n = grid(third=0, lifetime=8)
    assert _solve(n, solve_strategy="myopic") == {2030: 40.0, 2040: 30.0}


def test_the_same_grid_in_every_period_is_solved_at_once():
    n = grid(third=2030)
    assert _refusals(n) == []
    assert _solve(n) == {2030: 40.0, 2040: 40.0}


def test_a_switched_off_line_does_not_change_the_grid():
    n = grid()
    n.lines.loc["three", "active"] = False
    assert _refusals(n) == []
    assert _solve(n) == {2030: 30.0, 2040: 30.0}


@pytest.mark.parametrize(
    "network, config, outdated",
    [
        ({}, {}, True),
        ({"third": 2030}, {}, False),
        ({"sized": (2030, 2040)}, {"solve_strategy": "myopic"}, False),
        ({"sized": (0, 2040)}, {"solve_strategy": "myopic"}, False),
        ({"sized": (2030,)}, {"solve_strategy": "myopic"}, True),
        (
            {"sized": (2030, 2040)},
            {"solve_strategy": "myopic", "lf_aggregate_future": True},
            True,
        ),
        (
            {"sized": (2030, 2040)},
            {
                "solve_strategy": "myopic",
                "lf_aggregate_future": True,
                "sclopf_scope": "current_period",
            },
            False,
        ),
        ({}, {"sclopf": False}, False),
        ({}, {"multi_investment_periods": False}, False),
        (
            {"third": 2030, "sized": (2030, 2040)},
            {"solve_strategy": "myopic", "lf_aggregate_future": True},
            False,
        ),
    ],
)
def test_which_stored_plans_read_out_of_date(network, config, outdated):
    n = grid(**network)
    n.meta[solve_rules.META_KEY] = {}
    assert (
        "n1_with_stages" in solve_rules.outdated(n, SolverConfig(**{**N1, **config}))
    ) is outdated
