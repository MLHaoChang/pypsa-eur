"""E1-43: a plant that stood before the study is not reported as built when the solve builds nothing."""

from __future__ import annotations

import copy
import queue
import threading

import pandas as pd
import pypsa
import pytest
from pypsa.optimization.optimize import OptimizationAccessor

from services import vintage_service
from services.solver import solve_rules
from services.solver_service import SolverConfig, run_simulation

SIZE = {"Store": "e_nom"}


def _net(kind, load=8.0, standing=10.0, hours=8, **unit):
    """A plant of 10 MW (10 MWh for a store) with cheap power that may grow by 20 in 2030 and in 2035, beside bought
    power at 100 for what it cannot serve."""
    n = pypsa.Network()
    days = pd.date_range("2030-01-01", periods=hours, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], days]))
    n.investment_periods = [2030, 2035]
    n.add("Carrier", ["AC", "gas"])
    n.add("Bus", ["b", "far"], carrier="AC")
    n.add("Load", "l", bus="b", p_set=load)
    n.add("Generator", "buy", bus="b", carrier="gas", p_nom=100.0, marginal_cost=100.0)
    n.add("Generator", "gas", bus="far", carrier="gas", p_nom=100.0)
    size = SIZE.get(kind, "p_nom")
    given = {size: standing, "capital_cost": 1000.0, "marginal_cost": 5.0}
    given |= {"build_year": 2025, "lifetime": 40.0}
    if not standing:
        given |= {f"{size}_extendable": True, f"{size}_max": 100.0}
    if kind == "Link":
        given |= {"bus0": "far", "bus1": "b"}
    else:
        given |= {"bus": "b", "carrier": "gas"}
    if kind == "StorageUnit":
        given |= {"max_hours": 1.0, "inflow": load}
    if kind == "Store":
        given |= {"e_cyclic": True}
    n.add(kind, "u", **{**given, **unit})
    limits = {str(y): {"p_nom_min": 0.0, "p_nom_max": 20.0} for y in (2030, 2035)}
    n.meta["vintage_bounds"] = {kind: {"u": limits}}
    return n


def _run(n, strategy="full"):
    done = run_simulation(
        SolverConfig(multi_investment_periods=True, solve_strategy=strategy),
        n,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )
    assert done == ("ok", "optimal")
    return n


def _reported(n, kind, name="u"):
    """(the plant's size, what was built in 2030 and in 2035) as the app stores it."""
    held = n.meta["vintage_results"][kind][name]
    size = n.c[kind].static.at[name, f"{SIZE.get(kind, 'p_nom')}_opt"]
    return pytest.approx(size, abs=1e-6), [
        pytest.approx(p["p_nom_opt"], abs=1e-6) for p in held["periods"]
    ]


@pytest.mark.parametrize("kind", ["Generator", "Link", "StorageUnit"])
def test_a_standing_plant_that_is_enough_is_not_reported_as_built(kind):
    """It serves 8 MW at 5: 2 x 8 h x 8 MW x 5 = 640. The app said 18 MW, 8 of them built in 2030."""
    n = _run(_net(kind))
    assert n.objective == pytest.approx(640.0)
    assert _reported(n, kind) == (10.0, [0.0, 0.0])


@pytest.mark.parametrize("kind", ["Generator", "Link"])
def test_what_the_solve_adds_to_a_standing_plant_is_reported_once(kind):
    n = _run(_net(kind, load=25.0))
    assert _reported(n, kind) == (25.0, [15.0, 0.0])


def _swing(n):
    """The load of 8 MW in every second hour, solar of 8 MW in the others: a store of 8 MWh carries it."""
    n.add("Generator", "sun", bus="b", carrier="gas", p_nom=16.0)
    n.generators_t.p_max_pu["sun"] = [1.0, 0.0] * (len(n.snapshots) // 2)
    return n


def test_a_standing_store_that_is_enough_is_not_reported_as_built():
    n = _run(_swing(_net("Store", marginal_cost=0.0)))
    assert _reported(n, "Store") == (10.0, [0.0, 0.0])


def test_a_store_is_measured_by_its_energy_not_by_its_power():
    """8 MW for a quarter of an hour are 2 MWh: a store of 3 MWh is enough."""
    n = _swing(_net("Store", standing=3.0, marginal_cost=0.0))
    n.snapshot_weightings.loc[:, :] = 0.25
    n = _run(n)
    assert _reported(n, "Store") == (3.0, [0.0, 0.0])


def test_a_link_that_only_flows_back_is_measured_by_its_limit_that_way():
    """A cable of 10 MW that may carry 5 towards `far` and 10 back: 8 MW back need no more than the 10."""
    n = _net("Link", p_max_pu=0.5, p_min_pu=-1.0, bus0="b", bus1="far", marginal_cost=0)
    assert _reported(_run(n), "Link") == (10.0, [0.0, 0.0])


def test_the_size_an_output_needs_each_way():
    """4 MW out at a limit of half the size need 8 MW; 9 MW back at the full size need 9."""
    n = _net("Link", p_max_pu=0.5, p_min_pu=-1.0)
    hours = len(n.snapshots)
    for flow, size in ((4.0, 8.0), (-9.0, 9.0), (0.0, 0.0)):
        n.links_t.p0 = pd.DataFrame({"u": [flow] * hours}, index=n.snapshots)
        assert vintage_service._size_its_output_needs(n, "Link", "u") == size
    # The limit of the best hour counts, so the size is never overstated.
    n.links_t.p0["u"] = 4.0
    n.links_t.p_max_pu["u"] = [0.4, 0.8] * (hours // 2)
    assert vintage_service._size_its_output_needs(n, "Link", "u") == 5.0


@pytest.mark.parametrize("strategy", ["full", "myopic"])
@pytest.mark.parametrize("standing", [0.0, 10.0])
def test_a_link_with_two_outputs_has_the_size_of_the_solve(standing, strategy):
    """25 MW, of which at most 20 may be built in a period; the same solved period by period."""
    n = _net("Link", load=25.0, standing=standing)
    n.add("Bus", "heat", carrier="AC")
    n.add("Generator", "vent", bus="heat", carrier="gas", p_nom=100.0, sign=-1.0)
    n.links["bus2"], n.links["efficiency2"] = "heat", 0.5
    assert _reported(_run(n, strategy), "Link") == (
        25.0,
        [15.0, 0.0] if standing else [20.0, 5.0],
    )


def test_solved_period_by_period_a_standing_plant_is_not_reported_as_built():
    n = _run(_net("Generator"), "myopic")
    assert _reported(n, "Generator") == (10.0, [0.0, 0.0])


def test_an_output_above_the_reported_size_is_said_not_repaired(monkeypatch, caplog):
    """If a stage's size went missing, the log says so; the app no longer makes one up."""
    real = OptimizationAccessor.assign_solution

    def loses(self):
        real(self)
        self._n.model.solution["Link-p_nom"][:] = 0.0
        self._n.links.loc[["u@2030", "u@2035"], "p_nom_opt"] = 0.0

    monkeypatch.setattr(OptimizationAccessor, "assign_solution", loses)
    n = _run(_net("Link", load=25.0))
    assert _reported(n, "Link") == (10.0, [0.0, 0.0])
    said = n.meta["vintage_results"]["Link"]["u"]["output_above_size"]
    assert [m.split(" but ")[0] for m in said] == [
        "'u@2030' runs at an output that needs a size of 15,"
    ]
    assert said[0] in caplog.text


KINDS = ["Generator", "Link", "StorageUnit", "Store", "Line", "Transformer"]


def _alike(kind, names):
    """Plants of one kind, each at a site of its own that needs 50 MW, or a store that swaps 50 MW between hours.
    Each costs next to nothing and may grow by 5 in 2030 and in 2035; `free` has no such limits, only 7 in all."""
    n = pypsa.Network()
    days = pd.date_range("2030-01-01", periods=4, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], days]))
    n.investment_periods = [2030, 2035]
    n.add("Carrier", ["AC", "gas"])
    n.add("Bus", "far", carrier="AC", v_nom=110.0)
    n.add("Generator", "gas", bus="far", carrier="gas", p_nom=1000.0)
    size = {"Store": "e_nom", "Line": "s_nom", "Transformer": "s_nom"}.get(
        kind, "p_nom"
    )
    for name in [*names, "free"]:
        at = f"at {name}"
        n.add("Bus", at, carrier="AC", v_nom=110.0)
        n.add("Load", at, bus=at, p_set=50.0)
        n.add(
            "Generator",
            f"buy {name}",
            bus=at,
            carrier="gas",
            p_nom=100.0,
            marginal_cost=100.0,
        )
        given = {
            f"{size}_extendable": True,
            f"{size}_max": 7.0 if name == "free" else 100.0,
        }
        given |= {"capital_cost": 1.0, "build_year": 2030, "lifetime": 40.0}
        if kind in ("Link", "Line", "Transformer"):
            given |= {"bus0": "far", "bus1": at, "carrier": "AC"}
        else:
            given |= {"bus": at, "carrier": "gas"}
        if kind in ("Line", "Transformer"):
            given |= {"x": 0.1, "r": 0.01}
        if kind == "StorageUnit":
            given |= {"max_hours": 1.0, "inflow": 200.0}
        if kind == "Store":
            given |= {"e_cyclic": True}
            n.add("Generator", f"sun {name}", bus=at, carrier="gas", p_nom=200.0)
            n.generators_t.p_max_pu[f"sun {name}"] = [1.0, 0.0] * 4
        n.add(kind, name, **given)
    limits = {str(y): {"p_nom_min": 0.0, "p_nom_max": 5.0} for y in (2030, 2035)}
    n.meta["vintage_bounds"] = {kind: {name: copy.deepcopy(limits) for name in names}}
    return n, size


@pytest.mark.parametrize("strategy", ["full", "myopic"])
@pytest.mark.parametrize("names", [["u", "v"], ["u", "v", "w"]], ids=len)
@pytest.mark.parametrize("kind", KINDS)
def test_every_plant_of_a_kind_keeps_its_limits_not_only_the_first(
    monkeypatch, kind, names, strategy
):
    """10 of each, 5 a period. From the second plant on they grew freely, to 50. `free` keeps its 7."""
    n, size = _alike(kind, names)
    status = n.c[kind].defaults[
        "status"
    ]  # `control` is typed, but the solve sets it for each site
    inputs = [c for c in status.index[status.str.startswith("Input")] if c != "control"]
    inputs = [c for c in inputs if c in n.c[kind].static]
    before = n.c[kind].static[inputs].copy()
    solved = []
    real = OptimizationAccessor.assign_solution

    def look(self):
        real(self)
        solved.append(self._n.c[kind].static.copy())

    monkeypatch.setattr(OptimizationAccessor, "assign_solution", look)
    # A line or transformer has one size for the whole study, so no stages: its limits are added up.
    staged = kind not in ("Line", "Transformer")
    if staged:
        assert vintage_service.BUILT_RULE in solve_rules.touching(n, None)
    _run(n, strategy)
    after = n.c[kind].static
    assert after.loc[names, f"{size}_opt"].to_list() == pytest.approx(
        [10.0] * len(names)
    )
    assert after.at["free", f"{size}_opt"] == pytest.approx(7.0)
    pd.testing.assert_frame_equal(after[inputs], before)
    if staged:
        for frame in solved:
            assert not frame.loc[names, f"{size}_extendable"].any()
            assert (
                frame.loc[frame.index.str.contains("@"), f"{size}_opt"] <= 5.0 + 1e-6
            ).all()
        for name in names:
            held = n.meta["vintage_results"][kind][name]
            assert [p["p_nom_opt"] for p in held["periods"]] == pytest.approx(
                [5.0, 5.0]
            )
            assert "output_above_size" not in held


def test_which_stored_plans_read_out_of_date():
    def reached(n):
        return vintage_service.BUILT_RULE in solve_rules.touching(n, None)

    assert reached(_net("Generator"))
    assert reached(_net("Store"))
    assert not reached(_net("Generator", standing=0.0))
    without = _net("Generator")
    without.meta["vintage_bounds"] = {}
    assert not reached(without)
    two, _ = _alike("Link", ["u", "v"])
    assert reached(two)
    one, _ = _alike("Link", ["u"])
    assert not reached(one)
