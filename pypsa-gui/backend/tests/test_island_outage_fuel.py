"""Issue 50: the fuel for ``fuel_autonomy_h`` as the check after the plan reads it (``solver.island.fuel_check``).
A tank too small fails whatever the plan reserves; a fact nobody knows is not judged; no time asked is said."""

from __future__ import annotations

import pytest

from services.solver.island import fuel_check
from tests.test_island_fuel import _island, _net

pytestmark = pytest.mark.live_solve


def _solved(*tanks, genset_cost=0.0, **kw):
    n = _net(*tanks, **kw)
    if "g0" in n.links.index:
        n.links.loc["g0", "marginal_cost"] = genset_cost
    n.add("Bus", "heat", carrier="heat")
    n.add("Store", "warm water", bus="heat", e_nom=1.0)
    assert n.optimize(solver_name="highs") == ("ok", "optimal")
    return n


@pytest.mark.parametrize("scenario", ["seamless", "planned", "ups_bridged"])
def test_a_tank_of_half_the_time_asked_fails_whatever_the_scenario(scenario):
    n = _solved({"e_nom": 300.0})
    island = _island(n)
    island["requirements"]["scenarios"] = [scenario]
    out = fuel_check(n, island)
    assert out["verdict"] == "fail" and "24" in out["why"], out


def test_a_tank_large_enough_passes():
    # the genset costs more than the grid, so the plan leaves the tank full
    n = _solved(
        {"e_nom": 700.0, "e_cyclic": False, "e_initial": 700.0}, genset_cost=100.0
    )
    assert fuel_check(n, _island(n)) == {"verdict": "pass", "why": None}


def test_no_time_asked_is_said_and_not_a_pass():
    n = _solved({"e_nom": 300.0})
    island = _island(n)
    island["requirements"]["values"]["fuel_autonomy_h"] = None
    assert fuel_check(n, island)["verdict"] == "not asked"


def test_a_tank_the_stored_dispatch_runs_down_fails_though_it_is_large_enough():
    n = _solved({"e_nom": 700.0, "e_cyclic": False, "e_initial": 700.0})
    assert float(n.stores_t.e["tank0"].min()) < 600.0, "the plan burns the free fuel"
    out = fuel_check(n, _island(n))
    assert out["verdict"] == "fail" and "runs its tanks down to" in out["why"], out


def test_a_genset_with_no_fuel_store_is_not_judged():
    n = _solved(supply=100.0)
    out = fuel_check(n, _island(n))
    assert out["verdict"] == "not judged" and out["why"], out


def test_no_genset_in_service_leaves_no_fuel_to_check():
    n = _solved(eta=())
    assert fuel_check(n, _island(n)) == {
        "verdict": "does not apply",
        "why": "No genset is in service, so there is no fuel to check",
    }


def test_gensets_with_no_fuel_bus_name_the_ways_out():
    n = _solved(eta=())
    n.add("Generator", "g0", bus="hub", p_nom=12.0, marginal_cost=50.0)
    island = _island(n)
    island["units"]["g0"] = _island(_net())["units"]["g0"]
    out = fuel_check(n, island)
    assert out["verdict"] == "not judged" and "take the fuel hours out" in out["why"], (
        out
    )
