"""E5-22: a sensitivity factor moves the cost it names in the solved result, or is refused. Never a silent zero."""

import queue
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.asset_schema.derive import apply_parts
from services.asset_schema.schema import composite_parts
from services.finance import sensitivity as S
from services.solver_service import SolverConfig, run_simulation
from services.study import system_type_map as M

YEAR = 365.0
CAPITAL = {
    "pv_capital_cost": "pv",
    "battery_capital_cost": "bat",
    "genset_capital_cost": "g",
}


def _net(priced="yearly"):
    """One site day standing for a year; `priced`: how the sized assets carry their purchase cost."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030", periods=24, freq="h"))
    n.snapshot_weightings.loc[:, :] = YEAR
    n.add("Carrier", ["AC", "solar", "wind", "gas", "battery", "grid"])
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=5.0)
    hour = np.arange(24)
    sun = 0.8 * np.clip(np.sin((hour - 6) / 12 * np.pi), 0, 1)

    def cost(eur):
        sized = dict(p_nom_extendable=True, p_nom_max=50.0, lifetime=20.0)
        if priced != "yearly":
            sized |= dict(overnight_cost=eur * 10.0, discount_rate=0.07)
        return sized | (dict(capital_cost=eur) if priced != "upfront" else {})

    n.add("Generator", "pv", bus="b", carrier="solar", p_max_pu=sun, **cost(40_000.0))
    n.add(
        "Generator",
        "wind",
        bus="b",
        carrier="wind",
        p_nom=2.0,
        p_max_pu=0.4 + 0.2 * np.cos(hour / 4),
    )
    n.add(
        "Generator",
        "g",
        bus="b",
        carrier="gas",
        marginal_cost=80.0,
        p_nom_min=1.0,
        **cost(30_000.0),
    )
    n.add("Generator", "grid", bus="b", carrier="grid", p_nom=2.5, marginal_cost=60.0)
    n.add(
        "StorageUnit",
        "bat",
        bus="b",
        carrier="battery",
        max_hours=4.0,
        cyclic_state_of_charge=True,
        p_nom_min=1.0,
        **cost(20_000.0),
    )
    return n


def _curve(n, slope=2.5, price=32.0):
    n.generators["fuel_curve_slope"] = np.nan
    n.generators["fuel_price"] = np.nan
    n.generators.loc["g", ["fuel_curve_slope", "fuel_price"]] = [slope, price]
    return n


def _battery_parts(n):
    n.storage_units["overnight_cost"] = np.nan
    parts = {}
    for spec, upfront in zip(
        composite_parts("StorageUnit"), (150_000.0, 60_000.0), strict=True
    ):
        parts |= {
            spec.column("overnight"): upfront,
            spec.column("lifetime"): 20.0,
            spec.column("fom_share"): 0.02,
        }
    apply_parts(n, "StorageUnit", "bat", parts, discount_rate=0.07)
    return n


def _cost(n):
    status, condition = run_simulation(
        SolverConfig(solver_name="highs"),
        n,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **_kw: None,
    )
    assert status in ("ok", "optimal"), condition
    return float(n.objective) + float(n.objective_constant or 0.0)


def _moved(build, variable_id, factor=1.2):
    n = build()
    assert M.apply_variable(n, M.VARIABLES[variable_id], factor).scaled
    return _cost(n) - _cost(build())


@pytest.mark.parametrize("variable_id", sorted(M.VARIABLES))
def test_every_map_variable_moves_the_solved_cost(variable_id):
    assert abs(_moved(_net, variable_id)) > 1_000.0


def test_the_fuel_price_moves_a_genset_with_a_fuel_curve_as_a_typed_price_does():
    typed = _cost(_curve(_net(), price=32.0 * 1.2)) - _cost(_curve(_net()))
    assert typed > 1_000.0
    assert _moved(lambda: _curve(_net()), "genset_fuel_price") == pytest.approx(
        typed, rel=1e-6
    )


@pytest.mark.parametrize("variable_id", sorted(CAPITAL))
@pytest.mark.parametrize("priced", ["upfront", "both"])
def test_a_capital_cost_moves_an_asset_priced_by_its_upfront_cost(variable_id, priced):
    n = _net(priced)
    name = CAPITAL[variable_id]
    frame = n.storage_units if name == "bat" else n.generators
    before = float(frame.at[name, "overnight_cost"])
    assert M.apply_variable(n, M.VARIABLES[variable_id], 1.2).scaled == 1
    assert float(frame.at[name, "overnight_cost"]) == pytest.approx(1.2 * before)
    assert _moved(lambda: _net(priced), variable_id) > 1_000.0


@pytest.mark.parametrize("variable_id", sorted(CAPITAL))
def test_an_upfront_cost_of_zero_leaves_no_capital_cost_to_move(variable_id):
    n = _net("both")
    name = CAPITAL[variable_id]
    frame = n.storage_units if name == "bat" else n.generators
    frame.at[name, "overnight_cost"] = 0.0
    yearly = float(frame.at[name, "capital_cost"])
    assert M.apply_variable(n, M.VARIABLES[variable_id], 1.2).scaled == 0
    assert float(frame.at[name, "capital_cost"]) == yearly > 0
    said = f"the upfront cost of \u201c{name}\u201d is 0, and the solve then ignores its yearly cost. "
    said += "Enter the upfront cost, or clear it to use the yearly cost"
    assert said in M.no_effect(n, M.VARIABLES[variable_id], 1.2, M.SA.classify(n))
    from services import ic_sensitivity as ICS

    comp = "StorageUnit" if name == "bat" else "Generator"
    with pytest.raises(S.StepRefused, match="clear it to use the yearly cost"):
        ICS.capex_step(n, [(comp, name)], 1.2, 0.07)


def test_a_battery_priced_by_parts_moves_its_purchase_cost_and_not_its_upkeep():
    n = _battery_parts(_net("upfront"))
    upkeep, yearly = (
        float(n.storage_units.at["bat", c]) for c in ("fom_cost", "capital_cost")
    )
    assert M.apply_variable(n, M.VARIABLES["battery_capital_cost"], 1.2).scaled == 1
    assert float(n.storage_units.at["bat", "fom_cost"]) == pytest.approx(upkeep)
    assert float(n.storage_units.at["bat", "capital_cost"]) == pytest.approx(
        1.2 * yearly
    )
    # At least the forced 1 MW pays the step in full.
    assert (
        _moved(lambda: _battery_parts(_net("upfront")), "battery_capital_cost")
        >= 0.2 * yearly - 1.0
    )


def _link_genset(shared=False, supply_cost=30.0):
    n = _net()
    n.remove("Generator", "g")
    n.add("Bus", "fuel", carrier="gas")
    n.add(
        "Generator",
        "supply",
        bus="fuel",
        carrier="gas",
        p_nom=100.0,
        marginal_cost=supply_cost,
    )
    for name in ("g1", "g2"):
        n.add(
            "Link",
            name,
            bus0="fuel",
            bus1="b",
            carrier="OCGT",
            p_nom=10.0,
            efficiency=0.4,
            marginal_cost=5.0,
        )
    if shared:
        n.add("Load", "boiler", bus="fuel", p_set=1.0)
    return n


@pytest.mark.parametrize("shared", [False, True])
def test_the_fuel_price_of_a_genset_link_is_its_supply_once_and_not_its_own_upkeep(
    shared,
):
    n = _link_genset(shared)
    assert M.apply_variable(n, M.VARIABLES["genset_fuel_price"], 1.2).scaled == 1
    assert float(n.generators.at["supply", "marginal_cost"]) == pytest.approx(36.0)
    assert list(n.links.marginal_cost) == [5.0, 5.0]
    notes = M.notes(n, (M.VARIABLES["genset_fuel_price"],), M.SA.classify(n))
    said = "The genset fuel price also changes the fuel cost of \u201cboiler\u201d, which uses the same fuel."
    assert notes == ([said] if shared else [])
    assert M.notes(n, (M.VARIABLES["load"],), M.SA.classify(n)) == []


FUEL = M.VARIABLES["genset_fuel_price"]


def _remote_fuel(price=40.0, carrier="gas", tank=False):
    """The genset links' fuel comes from another bus over a pipe; with `tank`, a store stands on the fuel bus."""
    n = _link_genset()
    n.remove("Generator", "supply")
    n.add("Bus", "market", carrier=carrier)
    n.add(
        "Generator",
        "gas_market",
        bus="market",
        carrier=carrier,
        p_nom=100.0,
        marginal_cost=price,
    )
    n.add(
        "Link", "pipe", bus0="market", bus1="fuel", carrier="gas pipeline", p_nom=100.0
    )
    if tank:
        n.add("Store", "tank", bus="fuel", e_nom=10.0, e_cyclic=True)
    return n


@pytest.mark.parametrize("tank", [False, True])
def test_the_fuel_price_is_found_behind_a_pipe_and_a_tank(tank):
    n = _remote_fuel(tank=tank)
    assert M.apply_variable(n, FUEL, 1.2).scaled == 1
    assert n.generators.at["gas_market", "marginal_cost"] == pytest.approx(48.0)
    assert list(n.links.loc[["g1", "g2"], "marginal_cost"]) == [5.0, 5.0]
    assert M.notes(n, (FUEL,), M.SA.classify(n)) == []  # the pipe is no other user
    n.add("Load", "boiler", bus="market", p_set=1.0)
    assert "boiler" in M.notes(n, (FUEL,), M.SA.classify(n))[0]


def test_the_fuel_price_is_found_over_a_two_way_pipe_drawn_from_the_gensets():
    n = _remote_fuel()
    n.links.loc["pipe", ["bus0", "bus1", "p_min_pu"]] = ["fuel", "market", -1.0]
    assert M.apply_variable(n, FUEL, 1.2).scaled == 1
    assert n.generators.at["gas_market", "marginal_cost"] == pytest.approx(48.0)
    # A pipe that only leads out supplies nothing.
    n = _remote_fuel()
    n.links.loc["pipe", ["bus0", "bus1"]] = ["fuel", "market"]
    with pytest.raises(M.FactorRefused, match="no price at its supply"):
        M.apply_variable(n, FUEL, 1.2)


def test_a_supply_priced_by_the_hour_only_is_a_priced_supply():
    n = _link_genset(supply_cost=0.0)
    n.generators_t.marginal_cost["supply"] = 30.0
    assert M.apply_variable(n, FUEL, 1.2).scaled == 1
    assert n.generators_t.marginal_cost["supply"].tolist() == pytest.approx(
        [36.0] * len(n.snapshots)
    )


@pytest.mark.parametrize(
    "build, words",
    [
        (lambda: _remote_fuel(carrier="AC"), "made on site from electricity"),
        (lambda: _remote_fuel(price=0.0), "no price at its supply"),
        (lambda: _link_genset(supply_cost=0.0), "no price at its supply"),
    ],
)
def test_a_fuel_without_a_price_to_move_is_refused_with_the_reason(build, words):
    n = build()
    before = n.generators.marginal_cost.copy(), n.links.marginal_cost.copy()
    with pytest.raises(M.FactorRefused, match=words):
        M.apply_variable(n, FUEL, 1.2)
    assert n.generators.marginal_cost.equals(before[0])
    assert n.links.marginal_cost.equals(before[1])
    why = M.no_effect(n, FUEL, 1.2, M.SA.classify(n))
    assert why.startswith("Genset fuel price cannot be varied") and words in why


def _second_input(gas=30.0, series=False):
    """A plant with H2 as its main input that also draws the gensets' gas (a negative second efficiency)."""
    n = _link_genset(supply_cost=gas)
    for bus in ("h2", "methanol"):
        n.add("Bus", bus, carrier=bus)
    n.add(
        "Generator", "h2_supply", bus="h2", carrier="h2", p_nom=50.0, marginal_cost=70.0
    )
    draws = pd.Series(-0.2, n.snapshots) if series else -0.2
    n.add(
        "Link",
        "plant",
        bus0="h2",
        bus1="methanol",
        bus2="fuel",
        p_nom=10.0,
        efficiency=0.8,
        efficiency2=draws,
    )
    return n


@pytest.mark.parametrize("series", [False, True])
def test_a_plant_that_draws_the_fuel_as_a_second_input_is_a_user_and_no_supplier(
    series,
):
    n = _second_input(series=series)
    assert M.apply_variable(n, FUEL, 1.2).scaled == 1
    assert n.generators.at["supply", "marginal_cost"] == pytest.approx(36.0)
    assert n.generators.at["h2_supply", "marginal_cost"] == 70.0
    assert "\u201cplant\u201d, which uses" in M.notes(n, (FUEL,), M.SA.classify(n))[0]
    free = _second_input(gas=0.0, series=series)
    with pytest.raises(M.FactorRefused, match="no price at its supply"):
        M.apply_variable(free, FUEL, 1.2)


def test_the_note_names_five_users_of_the_same_fuel_at_most():
    n = _link_genset()
    for i in range(7):
        n.add("Load", f"boiler{i}", bus="fuel", p_set=1.0)
    said = M.notes(n, (FUEL,), M.SA.classify(n))[0]
    assert "\u201cboiler4\u201d and 2 more, which use" in said and "boiler5" not in said


def test_a_shortfall_slack_on_the_fuel_bus_keeps_its_price():
    n = _link_genset()
    n.add(
        "Generator",
        "__voll_fuel",
        bus="fuel",
        carrier="load_shedding",
        p_nom=1e3,
        marginal_cost=9000.0,
    )
    assert "__voll_fuel" in M.SA.slack_names(n)
    assert M.apply_variable(n, FUEL, 1.2).scaled == 1
    assert n.generators.at["__voll_fuel", "marginal_cost"] == 9000.0


def test_the_map_says_that_the_tariffs_energy_charge_stays_fixed():
    from types import SimpleNamespace as NS

    grid, n = M.VARIABLES["grid_energy_price"], _net()
    said = "The energy charge of the import tariff stays as it is."
    for unit, told in (("per_kwh", True), ("per_kw_month", False)):
        com = NS(import_tariff=NS(items=[NS(unit=unit, direction="cost")]))
        assert (
            M.axis_label(grid, com)
            == "Market price, without the tariff's energy charge"
        ) is told
        assert (
            any(said in x for x in M.notes(n, (grid,), M.SA.classify(n), com)) is told
        )
    com = NS(import_tariff=NS(items=[NS(unit="per_kwh", direction="cost")]))
    sales = "What the site earns for power it sells moves with the market price."
    assert sales not in M.notes(n, (grid,), M.SA.classify(n), com)
    n.generators.loc["grid", "p_min_pu"] = -1.0
    assert sales in M.notes(n, (grid,), M.SA.classify(n), com)
    assert M.axis_label(grid, NS(import_tariff=None)) == "Grid energy price"
    assert M.notes(n, (grid,), M.SA.classify(n)) == []


def _ppa(**kw):
    return {
        "contracts": [
            {"type": "ppa", "id": "c", "seller": "owner", "buyer": "site", **kw}
        ]
    }


@pytest.mark.parametrize(
    "contract",
    [
        {"price": 0.0},
        {"price": 50.0, "pricing": "market_plus_premium", "premium_eur_per_mwh": 0.0},
    ],
)
def test_a_ppa_priced_at_zero_is_refused_and_not_shown_as_no_effect(contract):
    with pytest.raises(S.StepRefused) as exc:
        S.ppa_step(_ppa(**contract), "owner", 1.1)
    assert exc.value.code == "no_ppa_contract"
    word = "premium" if "premium_eur_per_mwh" in contract else "price"
    assert (
        str(exc.value)
        == f"the {word} of the owner's PPA is zero, so there is nothing to change"
    )


def test_a_sweep_refuses_a_yearly_cost_the_upfront_cost_overrides():
    from services.workflow_tools import SensitivityChange, cost_the_parts_own_problem

    def problem(priced, attribute="capital_cost"):
        change = SensitivityChange(
            component_class="Generator", names=["pv"], attribute=attribute, value=1.0
        )
        return cost_the_parts_own_problem(_net(priced), change)

    assert "upfront cost" in problem("both") and "pv" in problem("both")
    assert problem("yearly") is None
    assert problem("both", "marginal_cost") is None
    free = _net("both")
    free.generators.at["pv", "overnight_cost"] = 0.0
    change = SensitivityChange(
        component_class="Generator", names=["pv"], attribute="capital_cost", value=1.0
    )
    assert "upfront cost" in cost_the_parts_own_problem(free, change)
