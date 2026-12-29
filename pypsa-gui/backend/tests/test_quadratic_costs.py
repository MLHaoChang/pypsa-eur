"""A model with a quadratic cost is solved, at its lowest cost, and only such a model has the setting."""

import gzip
import queue
import threading
from pathlib import Path
from types import SimpleNamespace

import highspy
import pandas as pd
import pypsa
import pytest
from linopy import solvers

from services.solver import quadratic_costs
from services.solver_service import SolverConfig, run_simulation

DATA = Path(__file__).parent / "data" / "quadratic_costs"
#: The lowest costs, each between a plan and a linear lower bound that are 1e-6 apart.
NETWORKS = {"network_08": 3216.74861, "network_20": 734.61832}
#: These end with an error at the first try.
SECOND_TRY = {"second_try_25": 21270.52471, "second_try_135": -4510.74971}


@pytest.fixture
def values(monkeypatch):
    """What HiGHS runs with, read just before each run."""
    seen = []
    plain = highspy.Highs.run

    def run(self):
        seen.append(self.getOptionValue(quadratic_costs.OPTION)[1])
        return plain(self)

    monkeypatch.setattr(highspy.Highs, "run", run)
    return seen


def _two_units(quadratic: float = 0.1) -> pypsa.Network:
    """Load 30: with 0.1 the marginal costs 5 + 0.2 p and 7 + 0.2 q meet at p = 20 and q = 10."""
    n = pypsa.Network(snapshots=range(2))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=30.0)
    for name, cost in (("p", 5.0), ("q", 7.0)):
        n.add("Generator", name, bus="b", p_nom=100.0, marginal_cost=cost)
    n.generators["marginal_cost_quadratic"] = quadratic
    return n


@pytest.mark.parametrize("io_api", ["direct", "lp", "mps"])
def test_the_plan_is_the_one_by_hand(io_api, values):
    n = _two_units()
    assert n.optimize(solver_name="highs", io_api=io_api) == ("ok", "optimal")
    assert set(values) == {0.0}
    assert n.objective == pytest.approx(2 * (100 + 70 + 0.1 * (400 + 100)), rel=1e-6)
    assert n.generators_t.p["p"].tolist() == pytest.approx([20.0, 20.0], abs=1e-3)


def _solved(name: str, tmp_path, **options):
    path = tmp_path / f"{name}.lp"
    path.write_bytes(gzip.decompress((DATA / f"{name}.lp.gz").read_bytes()))
    solver = solvers.Highs(options={"output_flag": False, **options})
    return solver.solve_problem(problem_fn=path)


@pytest.mark.parametrize("name", [*NETWORKS, *SECOND_TRY])
def test_a_network_is_solved_at_its_lowest_cost(name, tmp_path, values):
    got = _solved(name, tmp_path)
    assert got.status.is_ok
    cost = {**NETWORKS, **SECOND_TRY}[name]
    assert got.solution.objective == pytest.approx(cost, rel=1e-6)
    assert values == ([0.0, quadratic_costs.DEFAULT] if name in SECOND_TRY else [0.0])


def test_the_second_try_has_the_time_that_is_left(tmp_path, monkeypatch):
    now, limits = [0.0], []
    plain = solvers._run_highs_with_keyboard_interrupt

    def run(h):
        limits.append(h.getOptionValue("time_limit")[1])
        now[0] += 20.0
        plain(h)

    monkeypatch.setattr(solvers, "_run_highs_with_keyboard_interrupt", run)
    clock = SimpleNamespace(monotonic=lambda: now[0])
    monkeypatch.setattr(quadratic_costs, "time", clock)
    assert _solved("second_try_25", tmp_path, time_limit=60.0).status.is_ok
    assert limits == [60.0, 40.0]


def test_a_value_of_the_user_has_no_second_try(tmp_path, values):
    got = _solved("second_try_25", tmp_path, **{quadratic_costs.OPTION: 0.0})
    assert not got.status.is_ok
    assert values == [0.0]


def _sized(load: float, quadratic: float) -> pypsa.Network:
    """A generator with a size to choose, whose cost per MWh rises with its output, behind a line and a link."""
    n = pypsa.Network(snapshots=pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Carrier", ["AC", "gas"])
    n.add("Bus", ["a", "b"], carrier="AC", v_nom=110.0)
    n.add("Load", "l", bus="b", p_set=load)
    plant = {"marginal_cost": 5.0, "marginal_cost_quadratic": quadratic}
    size = {"p_nom_extendable": True, "p_nom_max": 200.0, "capital_cost": 3.0}
    n.add("Generator", "g", bus="a", carrier="gas", **plant, **size)
    n.add("Line", "ln", bus0="a", bus1="b", x=0.1, r=0.01, s_nom=100.0)
    n.add("Link", "lk", bus0="a", bus1="b", p_nom=10.0)
    n.add("Store", "st", bus="b", e_nom=1.0, marginal_cost=1.0)
    return n


@pytest.mark.parametrize("load", [8.0, 9.0, 10.0, 20.0])
@pytest.mark.parametrize("quadratic", [0.01, 0.1, 0.2])
def test_the_app_solves_a_plan_with_sizes_and_a_quadratic_cost(load, quadratic):
    n = _sized(load, quadratic)
    log = queue.SimpleQueue()
    status = run_simulation(SolverConfig(), n, threading.Lock(), threading.Event(), log)
    assert status == ("ok", "optimal")
    # Nothing else can supply, so the cost is that of the load, but for the store's empty round trips.
    assert n.generators_t.p["g"].sum() == pytest.approx(2 * load, abs=1e-3)
    running = 2 * (5.0 * load + quadratic * load**2)
    built = 3.0 * load * n.snapshot_weightings.objective.sum() / 8760
    assert n.objective == pytest.approx(running + built, rel=1e-4)


@pytest.mark.parametrize("value", [1e-7, 1e-3])
def test_a_value_of_the_user_stays(value, values):
    options = {quadratic_costs.OPTION: value}
    _two_units().optimize(solver_name="highs", solver_options=options)
    assert set(values) == {value}


@pytest.mark.parametrize("quadratic, values", [(0.0, []), (0.1, [0.0])])
def test_only_a_quadratic_cost_changes_an_option(quadratic, values, monkeypatch):
    changed, solving = [], []
    plain_set = highspy.Highs.setOptionValue
    plain = solvers._run_highs_with_keyboard_interrupt

    def set_option(self, key, value):
        changed.append((key, value))
        return plain_set(self, key, value)

    def run(h):
        solving.append([x for x in changed if x[0] != "log_file"])
        plain(h)

    monkeypatch.setattr(highspy.Highs, "setOptionValue", set_option)
    monkeypatch.setattr(solvers, "_run_highs_with_keyboard_interrupt", run)
    _two_units(quadratic).optimize(solver_name="highs")
    assert solving == [[(quadratic_costs.OPTION, v) for v in values]]


def test_the_setting_is_wrapped_once():
    now = solvers.Highs._solve
    quadratic_costs.install()
    assert solvers.Highs._solve is now
