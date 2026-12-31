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
    n.storage_units_t.state_of_charge["bess"] = (
        300.0  # charged: it can bridge the gensets' start
    )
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


def _generator(carrier):
    """A site whose one genset is drawn as a Generator, as the templates draw them: no fuel bus."""
    n = _solved(eta=())
    n.add("Carrier", carrier)
    n.add("Generator", "g0", bus="hub", carrier=carrier, p_nom=12.0, marginal_cost=50.0)
    island = _island(n)
    island["units"]["g0"] = _island(_net())["units"]["g0"]
    return n, island


def _with(island, **values):
    island["requirements"]["values"].update(values)
    return island


def test_an_oil_genset_with_no_tank_size_entered_is_told_to_enter_it():
    n, island = _generator("diesel")
    out = fuel_check(n, island)
    assert out["verdict"] == "not judged" and "is not entered" in out["why"], out


def test_an_assumed_tank_reads_in_its_own_words_and_an_entered_one_is_judged():
    n, island = _generator("diesel")
    island["requirements"]["sources"] = {"fuel_tank_mwh": "assumed"}
    out = fuel_check(n, _with(island, fuel_tank_mwh=5000.0))
    assert out["verdict"] == "not judged" and out["assumed"], out
    assert out["why"].startswith("Reached, if the tank holds 5,000 MWh (assumed)"), out
    short = fuel_check(n, _with(island, fuel_tank_mwh=50.0))
    assert short["why"].startswith("Not decided: a tank of 50 MWh (assumed)"), short
    island["requirements"]["sources"] = {"fuel_tank_mwh": "stated"}
    assert fuel_check(n, _with(island, fuel_tank_mwh=50.0))["verdict"] == "fail"
    assert fuel_check(n, _with(island, fuel_tank_mwh=5000.0))["verdict"] == "pass"


def test_a_gas_genset_is_open_until_the_pipeline_is_said_to_hold():
    n, island = _generator("gas")
    out = fuel_check(n, island)
    assert out["verdict"] == "not judged" and "pipeline holds" in out["why"], out
    island["requirements"]["fuel_pipeline_holds"] = True
    assert fuel_check(n, island) == {"verdict": "pass", "why": None}


@pytest.mark.parametrize("mw, verdict", [(4.0, "fail"), (12.0, "pass")])
def test_fuel_with_no_limit_has_to_be_burnable_for_all_the_hours_asked(mw, verdict):
    # the pipeline holds, so the fuel lasts; 10 MW of load must be carried for the 24 h asked, not only the 1 h
    n, island = _generator("gas")
    n.generators.loc["g0", "p_nom"] = mw
    n.storage_units_t.state_of_charge["bess"] = (
        20.0  # charged, and far short of 6 MW for 24 h
    )
    island["units"]["g0"]["values"]["unit_mw"] = mw
    island["requirements"]["fuel_pipeline_holds"] = True
    out = fuel_check(n, island)
    assert out["verdict"] == verdict, out
    assert verdict == "pass" or "not carried for the 24 h" in out["why"], out


def test_a_tank_that_starts_below_the_need_fails_though_the_first_hour_refills_it():
    n = _solved({"e_nom": 700.0, "e_cyclic": False, "e_initial": 100.0}, supply=1000.0)
    n.stores_t.e["tank0"] = 700.0  # full at the end of every hour
    out = fuel_check(n, _island(n))
    assert out["verdict"] == "fail" and "100" in out["why"], out


@pytest.mark.parametrize("built, verdict", [(12.0, "pass"), (4.0, "fail")])
def test_a_genset_and_tank_the_plan_sized_are_checked_after_the_model_is_gone(
    built, verdict
):
    # a saved solve is read back with no model: the sizes are the ones the solve chose
    n = _solved({"e_nom": 100_000.0})
    n.links.loc["g0", ["p_nom_extendable", "p_nom_opt"]] = [True, built / 0.4]
    n.stores.loc["tank0", ["e_nom_extendable", "e_nom_opt"]] = [True, 100_000.0]
    n.stores_t.e["tank0"] = 700.0  # held above the 600 MWh needed
    n._model = None
    out = fuel_check(n, _island(n))
    assert out["verdict"] == verdict, out
