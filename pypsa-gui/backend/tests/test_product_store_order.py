# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Product stores that stand one behind the other before a delivery: the nearest one fills first (issue 16)."""

from __future__ import annotations

import numpy as np
import pypsa
import pytest
from tests.test_product_dispatch import _out
from tests.test_product_system import _network

from services.adequacy import product_dispatch as P
from services.adequacy.product_system import read_system


def _mine(hours: int = 240, shipments=((0, 10), (40, 50)), **mill) -> pypsa.Network:
    """Mine 100 t/h, ore stock 500 t, mill 150 t/h, shed 2,000 t, shipments of 200 t/h."""
    n = _network(hours)
    n.add("Bus", ["ore", "product"], carrier=["ore", "concentrate"], unit="t")
    n.add("Generator", "mine", bus="ore", p_nom=100.0)
    n.add("Link", "mill", bus0="ore", bus1="product", **{"p_nom": 150.0} | mill)
    n.add("Store", "stock", bus="ore", e_nom=500.0)
    n.add("Store", "shed", bus="product", e_nom=2000.0)
    load = _out(hours, *shipments) * 200.0
    n.add("Load", "shipment", bus="product", p_set=1.0)
    n.loads_t.p_set["shipment"] = load
    return n


def _steps(n, system=None) -> dict:
    system = system or read_system(n)
    steps = P._steps_to_the_last(system)
    return {system.buses[s.bus]: k for s, k in zip(system.stores, steps)}


def _as_before(monkeypatch) -> None:
    """Every full store is worth the same, and no product store gives more than the losses ask for."""
    monkeypatch.setattr(P, "_steps_to_the_last", lambda s: [0] * len(s.stores))


@pytest.mark.parametrize("window", [48, 96, 168])
def test_the_store_nearest_to_the_delivery_fills_first(window):
    """By hand. The first shipment takes 2,000 t in 10 h: the mill gives 1,500 t, 100 t/h from the mine and 50 t/h from
    the stock, which is empty then; the shed ends at 1,500 t. Two more hours at 100 t/h, and the mill fails with
    1,700 t in the shed. The second shipment misses 300 t, which come in once the mill is back."""
    system = read_system(_mine())
    down = {"link:mill": _out(240, (12, 60))}
    found = P.Dispatch(system, window=window).run(down, system.year[:240])
    assert found.short["product"].sum() == pytest.approx(300.0, abs=1e-3)
    assert found.made_up["product"].sum() == pytest.approx(300.0, abs=1e-3)
    np.testing.assert_allclose(found.levels[[9, 11]], [[0, 1500], [0, 1700]], atol=1e-3)


def _battery_and_two_tanks(efficiency: float) -> pypsa.Network:
    """GK A2's case: 4 MW of supply for 2 MW of critical load and an ammonia chain with room for more."""
    n = _network(240)
    n.add("Bus", ["hub", "h2", "nh3"], carrier=["AC", "H2", "NH3"])
    n.add("Generator", "supply", bus="hub", p_nom=4.0)
    n.add("Load", "critical", bus="hub", p_set=2.0)
    n.add("StorageUnit", "battery", bus="hub", p_nom=5.0, max_hours=8.0)
    n.storage_units[["efficiency_store", "efficiency_dispatch"]] = efficiency
    n.add("Link", "electrolyser", bus0="hub", bus1="h2", p_nom=6.0, efficiency=0.7)
    n.add("Link", "synthesis", bus0="h2", bus1="nh3", p_nom=6.0, efficiency=0.8)
    n.add("Store", "h2 tank", bus="h2", e_nom=20.0)
    n.add("Store", "nh3 tank", bus="nh3", e_nom=400.0)
    n.add("Load", "sales", bus="nh3", p_set=0.5)
    return n


def _critical_missed(efficiency: float = 0.95) -> float:
    system = read_system(_battery_and_two_tanks(efficiency))
    down = {"supply": _out(240, (120, 150))}
    found = P.Dispatch(system).run(down, system.year[:240], full=0.5)
    return float(found.short["hub"].sum())


@pytest.mark.parametrize("efficiency, missed", [(0.95, 41.0), (0.97, 40.6)])
def test_no_battery_pays_for_a_product_store(efficiency, missed):
    """The stores start half full. 30 h without supply ask for 60 MWh, and the battery's 20 MWh give 19 MWh."""
    assert _steps(_battery_and_two_tanks(efficiency)) == {"hub": 0, "h2": 1, "nh3": 0}
    assert _critical_missed(efficiency) == pytest.approx(missed, abs=1e-3)


def test_a_last_store_worth_more_than_a_battery_would_empty_it(monkeypatch):
    """Why the last store is worth 1 and the earlier ones less, not the last one more: at 1.1 the battery's content
    becomes ammonia before the outage, and all 60 MWh are missed."""
    init = P.Dispatch.__init__

    def worth_more(self, system, **kw):
        init(self, system, **kw)
        self.worth = [
            w if s.battery else w + 0.1 for w, s in zip(self.worth, system.stores)
        ]

    monkeypatch.setattr(P.Dispatch, "__init__", worth_more)
    assert _critical_missed() == pytest.approx(60.0, abs=1e-3)


def _two_ways_to_the_quay() -> pypsa.Network:
    """GK A2's case: ore gets to the quay through a mill, the shed and a belt of 50 t/h, or through a second mill."""
    n = _network(240)
    buses = ["ore", "milled", "quay"]
    n.add("Bus", buses, carrier=["ore", "milled", "concentrate"], unit="t")
    n.add("Generator", "mine", bus="ore", p_nom=60.0)
    n.add("Link", "mill", bus0="ore", bus1="milled", p_nom=200.0)
    n.add("Link", "belt", bus0="milled", bus1="quay", p_nom=50.0)
    n.add("Link", "second mill", bus0="ore", bus1="quay", p_nom=150.0)
    n.add("Store", "stock", bus="ore", e_nom=2000.0)
    n.add("Store", "shed", bus="milled", e_nom=2000.0)
    n.add("Load", "shipment", bus="quay", p_set=1.0)
    n.loads_t.p_set["shipment"] = _out(240, (50, 70)) * 200.0
    return n


def _shipment_missed() -> float:
    system = read_system(_two_ways_to_the_quay())
    found = P.Dispatch(system).run({}, system.year[:240], full=0.0)
    return float(found.short["quay"].sum())


def test_content_stays_where_it_has_a_second_way_to_the_delivery():
    """The shed isn't on every way from the stock to the quay, so the stock keeps its ore for the second mill: the
    belt carries a quarter of the shipment only."""
    assert _steps(_two_ways_to_the_quay()) == {"ore": 0, "milled": 0}
    assert _shipment_missed() == pytest.approx(0.0, abs=1e-3)


def test_serving_the_same_loads_is_not_enough_to_take_over(monkeypatch):
    """The rule as it was first written: a later store that serves the same loads takes over. The ore then waits in the
    shed behind the belt, and the second mill runs short."""
    reached = P._reached

    def same_loads(system, start, without=None):
        gone = set() if without is None else reached(system, without)
        return reached(system, start) - gone

    monkeypatch.setattr(P, "_reached", same_loads)
    assert _steps(_two_ways_to_the_quay()) == {"ore": 1, "milled": 0}
    assert _shipment_missed() == pytest.approx(240.0, abs=1e-2)


def _in_the_shed_after_150_hours() -> float:
    """GK A2's case: 500 t in the stock, hardly a mine, a mill of 20 t/h and one of 100 t/h that gives 97 %."""
    n = _mine(shipments=((200, 210),), p_nom=20.0)
    n.generators.loc["mine", "p_nom"] = 0.001
    n.stores.loc["stock", "e_nom"] = 1000.0
    n.add(
        "Link", "worse mill", bus0="ore", bus1="product", p_nom=100.0, efficiency=0.97
    )
    system = read_system(n)
    found = P.Dispatch(system).run({}, system.year[:240], full=0.5)
    return float(found.levels[150, 1])


def test_ore_waits_for_the_better_mill():
    """No shipment is near, so nothing is in a hurry: the 500 t arrive in the shed, on top of its 1,000 t."""
    assert _in_the_shed_after_150_hours() == pytest.approx(1500.0, abs=0.2)


def test_a_nearer_store_worth_a_tenth_more_would_cost_yield(monkeypatch):
    """At 10 % a step part of the ore goes through the worse mill only to be nearer, and 3 % of that is lost: 4.7 t
    with the first patch, 5.3 t here."""
    monkeypatch.setattr(P, "_NEARER", 0.1)
    assert _in_the_shed_after_150_hours() < 1500.0 - 4.0


def test_which_store_takes_over():
    assert _steps(_mine()) == {"ore": 1, "product": 0}
    # A later store that leaks more doesn't take over.
    leaks = _mine()
    leaks.stores.loc["shed", "standing_loss"] = 0.001
    assert _steps(leaks) == {"ore": 0, "product": 0}
    leaks.stores.loc["stock", "standing_loss"] = 0.001
    assert _steps(leaks) == {"ore": 1, "product": 0}
    # Two stores that lead to each other: neither does.
    back = _mine()
    back.add("Link", "back", bus0="product", bus1="ore", p_nom=10.0)
    assert _steps(back) == {"ore": 0, "product": 0}
    both = _mine(p_min_pu=-0.5)
    assert _steps(both) == {"ore": 0, "product": 0}
    # Two stores at one bus: neither is the later one.
    twice = _mine()
    twice.add("Store", "second stock", bus="ore", e_nom=100.0)
    assert P._steps_to_the_last(read_system(twice)) == [1, 0, 1]
    twice.add("Store", "second shed", bus="product", e_nom=100.0)
    assert P._steps_to_the_last(read_system(twice)) == [1, 0, 1, 0]
    # A store that also serves a contract of its own keeps its content for it.
    sold = _mine()
    sold.add("Load", "ore sold", bus="ore", p_set=1.0)
    assert _steps(sold) == {"ore": 0, "product": 0}
    # A mill that also takes power: the ore doesn't get to the hub and its load through it.
    powered = _mine()
    powered.add("Bus", "hub", carrier="AC")
    powered.add("Generator", "grid", bus="hub", p_nom=10.0)
    powered.add("Load", "camp", bus="hub", p_set=1.0)
    powered.links.loc["mill", ["bus2", "efficiency2"]] = "hub", -0.01
    assert _steps(powered) == {"ore": 1, "product": 0}
    # A link that can't run leads nowhere: the way back is closed, the way on is not.
    closed = _mine()
    closed.add("Link", "back", bus0="product", bus1="ore", p_nom=10.0, p_max_pu=0.0)
    assert _steps(closed) == {"ore": 1, "product": 0}
    turned = _mine(shipments=((0, 10),))
    turned.remove("Link", "mill")
    turned.add(
        "Link",
        "mill",
        bus0="product",
        bus1="ore",
        p_nom=150.0,
        p_max_pu=0.0,
        p_min_pu=-1.0,
    )
    assert _steps(turned) == {"ore": 1, "product": 0}
    # A store behind which nothing is delivered takes nothing over.
    waste = _mine()
    waste.add("Bus", "tailings", carrier="tailings", unit="t")
    waste.add("Link", "thickener", bus0="product", bus1="tailings", p_nom=10.0)
    waste.add("Store", "dam", bus="tailings", e_nom=100.0)
    assert _steps(waste) == {"ore": 1, "product": 0, "tailings": 0}
    waste.add("Bus", "pit", carrier="tailings", unit="t")
    waste.add("Link", "pump", bus0="tailings", bus1="pit", p_nom=10.0)
    waste.add("Store", "old pit", bus="pit", e_nom=100.0)
    assert _steps(waste) == {"ore": 1, "product": 0, "tailings": 0, "pit": 0}
    # Nor does a store that no way leads away from move on to one it can't get to.
    apart = _mine()
    apart.add("Bus", "water", carrier="water", unit="t")
    apart.add("Generator", "river", bus="water", p_nom=10.0)
    apart.add("Store", "basin", bus="water", e_nom=100.0)
    assert _steps(apart) == {"ore": 1, "product": 0, "water": 0}


def test_a_battery_neither_takes_over_nor_moves_on():
    """Electricity serves other things too, also where the plan sees no other load at its bus."""
    n = _network(24)
    n.add("Bus", ["sun", "hub", "h2"], carrier=["AC", "AC", "H2"])
    n.add("Generator", "panels", bus="sun", p_nom=10.0)
    n.add("StorageUnit", "battery", bus="sun", p_nom=5.0, max_hours=4.0)
    n.add("Link", "inverter", bus0="sun", bus1="hub", p_nom=10.0)
    n.add("Link", "electrolyser", bus0="hub", bus1="h2", p_nom=10.0, efficiency=0.7)
    n.add("Store", "tank", bus="h2", e_nom=50.0)
    n.add("Load", "offtake", bus="h2", p_set=1.0)
    assert _steps(n) == {"sun": 0, "h2": 0}
    back = _network(24)
    back.add("Bus", ["h2", "hub"], carrier=["H2", "AC"])
    back.add("Generator", "well", bus="h2", p_nom=10.0)
    back.add("Store", "tank", bus="h2", e_nom=50.0)
    back.add("Link", "fuel cell", bus0="h2", bus1="hub", p_nom=10.0, efficiency=0.5)
    back.add("StorageUnit", "battery", bus="hub", p_nom=5.0, max_hours=4.0)
    back.add("Load", "site", bus="hub", p_set=1.0)
    assert _steps(back) == {"h2": 0, "hub": 0}


def _three_in_a_row() -> pypsa.Network:
    n = _mine(96, shipments=())
    n.remove("Generator", "mine")
    n.add("Bus", "quay", carrier="concentrate", unit="t")
    n.add("Link", "belt", bus0="product", bus1="quay", p_nom=150.0)
    n.add("Store", "pile", bus="quay", e_nom=3000.0)
    n.remove("Load", "shipment")
    n.add("Load", "ship", bus="quay", p_set=1.0)
    n.loads_t.p_set["ship"] = _out(96, (90, 96)) * 10.0
    return n


def test_three_stores_in_a_row_fill_from_the_last_one_back():
    """Half full: 250, 1,000 and 1,500 t, which the pile has room for. A smaller pile, half full at 1,100 t, takes
    1,100 t more, and the other 150 t stop one store before it."""
    n = _three_in_a_row()
    assert _steps(n) == {"ore": 2, "product": 1, "quay": 0}
    system = read_system(n)
    assert P.Dispatch(system).worth == pytest.approx([0.98, 0.99, 1.0])
    found = P.Dispatch(system).run({}, system.year[:48], full=0.5)
    np.testing.assert_allclose(found.levels[-1], [0.0, 0.0, 2750.0], atol=1e-3)
    n.stores.loc["pile", "e_nom"] = 2200.0
    system = read_system(n)
    found = P.Dispatch(system).run({}, system.year[:48], full=0.5)
    np.testing.assert_allclose(found.levels[-1], [0.0, 150.0, 2200.0], atol=1e-3)


def test_only_the_last_store_is_kept_from_late_deliveries():
    """The mill is out while a shipment is due, and both stores were cut off. Back again, it makes the missed amount
    up out of the stock as well, and the shed gives nothing to it."""
    system = read_system(_mine(shipments=((20, 30),)))
    down = {m: _out(240, (20, 30)) for m in ("link:mill", "store:shed", "store:stock")}
    d = P.Dispatch(system)
    assert d.reserves == [d.stores[1].draw]
    found = d.run(down, system.year[:240])
    assert found.short["product"].sum() == pytest.approx(2000.0, abs=1e-3)
    assert found.made_up["product"].sum() == pytest.approx(2000.0, abs=1e-3)
    late = found.late["product"]
    # 150 t/h while the stock gives 50 t/h, then the mine's 100 t/h.
    np.testing.assert_allclose(late[30:40], 150.0, atol=1e-3)
    assert np.all(found.levels[late > 1e-3, 1] >= 2000.0 - 1e-3)


def test_a_stock_held_like_the_last_store_gives_nothing_to_a_late_delivery(monkeypatch):
    """As it was, with every product store held at what the losses ask for: the mine's 100 t/h alone make up."""
    _as_before(monkeypatch)
    system = read_system(_mine(shipments=((20, 30),)))
    d = P.Dispatch(system)
    assert d.reserves == [s.draw for s in d.stores]
    down = {m: _out(240, (20, 30)) for m in ("link:mill", "store:shed", "store:stock")}
    found = d.run(down, system.year[:240])
    np.testing.assert_allclose(found.late["product"][30:40], 100.0, atol=1e-3)


def test_the_concentrator_is_read_with_its_stockpile_before_its_shed():
    """The example this rule was written for: two mills and a flotation between the ore and the concentrate, and
    shipments with pauses between them."""
    import project_templates.eh_templates as T
    from tests._year_base import build_for_solve

    from services.adequacy.product_system import LATE_SHIPMENT

    n = build_for_solve(T, "eh_concentrator_staged")
    n.optimize(
        solver_name="highs",
        multi_investment_periods=True,
        solver_options={"mip_rel_gap": 0.01, "threads": 1},
    )
    system = read_system(n, period=2027)
    units = [f.machine for f in system.flows if f.unit is not None]
    assert units == ["link:mill_1", "link:mill_2", "link:flotation"]
    assert _steps(n, system) == {"ore_fine": 1, "concentrate": 0}
    bus, terms = system.products["concentrate"]
    assert terms.make_up_hours == 720
    shipped = system.demand[bus]
    assert shipped.size == 1030 and (shipped > 0.0).sum() == 48
    assert f"What a shipment of “concentrate” misses {LATE_SHIPMENT}" in system.notes
    d = P.Dispatch(system)
    assert d.worth == [0.99, 1.0] and d.reserves == [d.stores[1].draw]
