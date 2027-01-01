# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""What ``product_system`` reads from a solved network, and what it refuses."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.product_dispatch import Dispatch
from services.adequacy.product_system import (
    LATE_SHIPMENT,
    WINDOW,
    ProductTerms,
    SystemRefusal,
    read_system,
)

YEAR = 24 * 365
CONTRACT, MAKES = (
    25.0,
    40.8,
)  # MWh an hour: the contract, and the electrolyser at full load


def _network(hours: int, weight: float | None = None) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.snapshot_weightings["objective"] = n.snapshot_weightings["generators"] = (
        weight or YEAR / hours
    )
    n.add("Carrier", ["AC", "H2"])
    return n


def _hub(
    store: float = 200.0, contract=CONTRACT, power: float = 100.0, **link
) -> pypsa.Network:
    """One electrolyser and one store in front of one contract; a day that repeats."""
    n = _network(24)
    n.add("Bus", "hub", carrier="AC")
    n.add("Bus", "h2", carrier="H2", unit="MWh", mwh_per_t=33.33)
    n.add("Generator", "supply", bus="hub", p_nom=power)
    n.add(
        "Link",
        "electrolyser",
        bus0="hub",
        bus1="h2",
        **{"p_nom": 60.0, "efficiency": 0.68, "eh_process": True} | link,
    )
    n.add("Load", "offtake", bus="h2", p_set=contract)
    if store:
        n.add("Store", "tank", bus="h2", e_nom=store)
    return n


def test_a_modelled_week_is_repeated_until_it_fills_the_year():
    n = _hub()
    n.set_snapshots(pd.date_range("2030-01-01", periods=672, freq="h"))
    n.snapshot_weightings["generators"] = YEAR / 672
    system = read_system(n)
    assert system.year.size == YEAR
    np.testing.assert_array_equal(system.year[:1344], np.tile(np.arange(672), 2))


def test_weeks_of_their_own_weight_follow_each_other():
    n = _hub()
    n.set_snapshots(pd.date_range("2030-01-01", periods=48, freq="h"))
    n.snapshot_weightings["generators"] = np.repeat([100.0, 265.0], 24)
    year = read_system(n).year
    assert (
        (year < 24).sum() == 2400
        and np.all(year[:2400] < 24)
        and np.all(year[2400:] >= 24)
    )


@pytest.mark.parametrize("weights", [(26.07, 26.07), (26.0, 26.14), (26.07, 26.0728)])
@pytest.mark.parametrize("step", [1, 3])
def test_each_window_is_repeated_before_the_next_one_begins(weights, step):
    """A winter and a summer week: whether their weights are equal or not does not change the order of the year."""
    size = 168 // step
    weeks = [
        pd.date_range(d, periods=size, freq=f"{step}h")
        for d in ("2030-01-07", "2030-07-01")
    ]
    n = _hub()
    n.set_snapshots(weeks[0].append(weeks[1]))
    n.snapshot_weightings["generators"] = np.repeat(weights, size) * step
    year = read_system(n).year
    first = round(168 * weights[0])
    assert np.all(year[:first] < 168) and np.all(year[first:] >= 168)
    np.testing.assert_array_equal(year[:336], np.tile(np.arange(168), 2))


def test_a_jump_in_the_second_period_is_seen_too():
    days = pd.date_range("2030-01-07", periods=24, freq="h").append(
        pd.date_range("2030-07-01", periods=24, freq="h")
    )
    n = _hub()
    n.set_snapshots(pd.MultiIndex.from_product([[2027, 2035], days]))
    n.investment_periods = [2027, 2035]
    n.snapshot_weightings["generators"] = YEAR / 48
    for period in (2027, 2035):
        year = read_system(n, period=period).year
        assert np.all(year[: YEAR // 2] < 24) and np.all(year[YEAR // 2 :] >= 24)


def test_steps_without_dates_are_one_window():
    n = _hub()
    n.set_snapshots(range(48))
    n.snapshot_weightings["generators"] = YEAR / 48
    np.testing.assert_array_equal(read_system(n).year[:96], np.tile(np.arange(48), 2))


def test_steps_of_three_hours_become_hours():
    n = _hub()
    n.set_snapshots(pd.date_range("2030-01-01", periods=8, freq="3h"))
    n.snapshot_weightings["generators"] = YEAR / 8
    n.loads_t.p_set = pd.DataFrame({"offtake": np.arange(8.0) + 1}, n.snapshots)
    system = read_system(n)
    np.testing.assert_array_equal(
        system.demand[system.products["h2"][0]], np.repeat(np.arange(8.0) + 1, 3)
    )


def test_each_period_has_its_own_contract_and_machines():
    n = _hub()
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [[2027, 2035], pd.date_range("2030-01-01", periods=24, freq="h")]
        )
    )
    n.investment_periods = [2027, 2035]
    n.snapshot_weightings["generators"] = 365.0
    n.loads_t.p_set = pd.DataFrame(
        {"offtake": np.repeat([10.0, 25.0], 24)}, n.snapshots
    )
    n.add(
        "Link",
        "second",
        bus0="hub",
        bus1="h2",
        p_nom=20.0,
        efficiency=0.68,
        build_year=2035,
        lifetime=25,
    )
    early, late = (read_system(n, period=p) for p in (2027, 2035))
    assert [s.demand[s.products["h2"][0]].max() for s in (early, late)] == [10.0, 25.0]
    assert [len(s.flows) for s in (early, late)] == [2, 3]


def test_bought_in_and_missing_product_are_not_machines():
    n = _hub()
    n.add(
        "Generator",
        ["__buy_h2", "lost"],
        bus="h2",
        p_nom=50.0,
        marginal_cost=[100.0, 200.0],
        process_role=["", "shortfall"],
    )
    assert {m.name for m in read_system(n).machines} == {
        "supply",
        "link:electrolyser",
        "store:tank",
    }


def test_what_is_not_there_is_not_simulated():
    n = _hub()
    n.add("Generator", ["load_shed", "none"], bus="hub", p_nom=[500.0, 0.0])
    n.generators.loc["load_shed", "carrier"] = "load_shedding"
    n.add("Link", "unbuilt", bus0="hub", bus1="h2", p_nom=0.0)
    n.add("Store", ["empty", "off"], bus="h2", e_nom=[0.0, 50.0], active=[True, False])
    n.add("Load", "later", bus="hub", p_set=40.0, active=False)
    system = read_system(n)
    names = {m.name for m in system.machines}
    assert names == {"supply", "link:electrolyser", "store:tank"}
    assert len(system.flows) == 2 and len(system.stores) == 1
    assert [system.buses[b] for b in system.demand] == ["h2"]


def test_buses_joined_by_lines_are_one_place():
    n = _hub()
    n.add("Bus", ["x", "y", "z"], carrier="AC", v_nom=20.0)
    for k, (a, b) in enumerate((("y", "z"), ("x", "y"), ("hub", "x"))):
        n.add("Line", f"l{k}", bus0=a, bus1=b, x=0.1, s_nom=10.0)
    n.add("Load", "far", bus="z", p_set=30.0)
    system = read_system(n)
    assert len(system.buses) == 2
    (supply,) = (f for f in system.flows if f.machine == "supply")
    assert system.demand[supply.ports[0][0]].max() == 30.0


def test_batteries_come_from_mc_and_electric_stores_without_power_are_named():
    n = _hub()
    n.add("Load", "works", bus="hub", p_set=5.0)
    n.add("Bus", "cells", carrier="AC")
    n.add("Store", "loose", bus="hub", e_nom=10.0)
    n.add(
        "StorageUnit",
        ["battery", "none"],
        bus="hub",
        p_nom=[10.0, 0.0],
        max_hours=4.0,
        outage_rate_value=0.1,
        outage_rate_basis="FOR",
        mttr_hours=1.0,
    )
    system = read_system(n)
    (battery,) = [s for s in system.stores if s.battery]
    assert (battery.power_in, battery.power_out) == pytest.approx((9.0, 9.0))
    assert battery.size.max() == pytest.approx(36.0)
    assert any("“loose”" in x for x in system.notes)
    assert not any("“none”" in x or "“battery”" in x for x in system.notes)


def test_a_battery_kept_as_store_and_links_is_one_battery():
    n = _hub()
    n.add("Load", "works", bus="hub", p_set=5.0)
    n.add("Bus", "cells", carrier="battery")
    n.add("Link", "charge", bus0="hub", bus1="cells", p_nom=10.0, efficiency=0.9)
    n.add("Link", "discharge", bus0="cells", bus1="hub", p_nom=12.5, efficiency=0.8)
    n.add("Store", "battery", bus="cells", e_nom=40.0)
    n.stores["min_hours"] = [np.nan, 1.0]
    n.stores["charger"], n.stores["discharger"] = ["", "charge"], ["", "discharge"]
    system = read_system(n)
    assert sum(s.battery for s in system.stores) == 1 and len(system.stores) == 2
    assert not {"link:charge", "link:discharge"} & {f.machine for f in system.flows}


def test_electricity_is_no_product():
    n = _hub()
    n.add("Load", "works", bus="hub", p_set=5.0)
    assert list(read_system(n).products) == ["h2"]


def test_a_bus_without_a_carrier_goes_by_its_loads():
    """As in the rest of the app (``carrier_kind``): with heat loads alone it is no electricity."""
    n = _hub()
    n.add("Bus", ["warm", "plain"], carrier="")
    n.add("Load", "homes", bus="warm", p_set=5.0, carrier="heat")
    n.add("Load", "h2", bus="plain", p_set=5.0)  # named like a bus of another kind
    assert sorted(read_system(n).products) == ["h2", "warm"]


def test_a_carrier_the_app_does_not_know_is_a_product_and_is_named():
    n = _hub()
    n.add("Bus", ["o2", "odd"], carrier=["O2", "odd"])
    n.add("Load", "oxygen", bus="o2", p_set=5.0)
    n.add("Load", "pumps", bus="odd", p_set=5.0, carrier="AC")  # the load says it
    system = read_system(n)
    assert sorted(system.products) == ["h2", "o2"]
    (note,) = (x for x in system.notes if "is not known" in x)
    assert "“o2”" in note and "“odd”" not in note


def test_links_without_a_connection_name_or_a_size_stand_alone():
    n = _hub()
    n.add("Bus", "grid", carrier="AC")
    n.add("Link", ["one", "two"], bus0="grid", bus1="hub", p_nom=5.0)
    n.add("Link", "unbuilt", bus0="grid", bus1="hub", p_nom=0.0)
    n.links["physical_connection"] = ["", " ", None, "cable"]
    names = {f.machine for f in read_system(n).flows}
    assert {"link:electrolyser", "link:one", "link:two"} <= names
    # Two rows of one cable, neither with outage data: one machine, which is named as such.
    n.links["physical_connection"] = ["", "cable", "cable", "cable"]
    system = read_system(n)
    assert sum(f.machine == "link:one" for f in system.flows) == 2
    assert [m.q for m in system.machines if m.name == "link:one"] == [None]


def test_import_and_export_of_one_connection_fail_together():
    n = _hub()
    data = {"outage_rate_value": 0.01, "outage_rate_basis": "FOR", "mttr_hours": 10.0}
    n.add("Bus", "grid", carrier="AC")
    n.add("Link", "import", bus0="grid", bus1="hub", p_nom=5.0, **data)
    n.add("Link", "export", bus0="hub", bus1="grid", p_nom=5.0, **data)
    n.links["physical_connection"] = ["", "cable", "cable"]
    system = read_system(n)
    assert [m.name for m in system.machines if m.q] == ["link:import"]
    assert sum(f.machine == "link:import" for f in system.flows) == 2
    n.links.at["export", "mttr_hours"] = 20.0
    with pytest.raises(SystemRefusal, match="“import” and “export” are one connection"):
        read_system(n)


@pytest.mark.parametrize(
    "change, said",
    [
        (
            lambda n: n.generators.isetitem(
                n.generators.columns.get_loc("e_sum_max"), 1e4
            ),
            "“supply” has an energy limit",
        ),
        (
            lambda n: n.loads.isetitem(n.loads.columns.get_loc("p_set"), -1.0),
            "“offtake” has to be 0 or more",
        ),
        (
            lambda n: n.loads.isetitem(n.loads.columns.get_loc("p_set"), np.inf),
            "“offtake” has to be 0 or more",
        ),
        (
            lambda n: n.stores.isetitem(n.stores.columns.get_loc("e_min_pu"), -0.1),
            "lowest level of “tank” is below 0",
        ),
        (
            lambda n: n.snapshot_weightings.__setitem__("generators", 1.0),
            "stand for 24 h",
        ),
    ],
)
def test_what_it_cannot_follow_is_refused_by_name(change, said):
    n = _hub()
    change(n)
    with pytest.raises(SystemRefusal, match=said):
        read_system(n)


def test_steps_it_cannot_count_are_refused():
    n = _hub()
    n.set_snapshots(pd.date_range("2030-01-01", periods=48, freq="30min"))
    n.snapshot_weightings.loc[:, :] = YEAR / 48
    with pytest.raises(SystemRefusal, match="steps of whole hours"):
        read_system(n)
    n = _hub()
    n.set_snapshots(pd.date_range("2030-01-01", periods=16, freq="90min"))
    n.snapshot_weightings.loc[:, :] = YEAR / 16
    with pytest.raises(SystemRefusal, match="steps of 1.5 h"):
        read_system(n)
    n = _hub()
    n.snapshot_weightings["generators"] = np.repeat([0.0, 730.0], 12)
    with pytest.raises(SystemRefusal, match="weight above 0"):
        read_system(n)


@pytest.mark.parametrize(
    "rate, repair, said",
    [
        (1.0, 24.0, "outage rate of “electrolyser” is 1.0"),
        (0.02, float("inf"), "“electrolyser” has an outage rate but no repair time"),
        (0.02, 0.0, "“electrolyser” has an outage rate but no repair time"),
    ],
)
def test_outage_data_it_cannot_use_are_refused(rate, repair, said):
    from services.adequacy.occurrence import OutageRateError

    n = _hub(outage_rate_value=rate, outage_rate_basis="FOR", mttr_hours=repair)
    with pytest.raises(OutageRateError, match=said):
        read_system(n)


@pytest.mark.parametrize(
    "kw, said",
    [
        ({"terms": [ProductTerms("hub")]}, "No product is delivered at “hub”"),
        ({"terms": [ProductTerms("h2", make_up_hours=5)]}, "make-up period of “h2”"),
        ({"terms": [ProductTerms("h2", make_up_hours=60.5)]}, "a whole number"),
        ({"terms": [ProductTerms("h2", delivery_limit=20.0)]}, "carries 20 an hour"),
        ({"priority": ["hub"]}, "“hub” has no load"),
        ({"period": 2030}, "no period 2030"),
    ],
)
def test_terms_that_do_not_fit_are_refused(kw, said):
    with pytest.raises(SystemRefusal, match=said):
        read_system(_hub(), **kw)


def test_a_rate_of_zero_needs_no_repair_time():
    n = _hub(outage_rate_value=0.0, outage_rate_basis="FOR", mttr_hours=0.0)
    (m,) = [m for m in read_system(n).machines if m.name == "link:electrolyser"]
    assert m.q == 0.0


def test_the_shortest_make_up_period_is_one_window():
    terms = [ProductTerms("h2", make_up_hours=WINDOW)]
    assert read_system(_hub(), terms=terms).products["h2"]


def test_a_split_store_of_a_product_is_a_store_with_its_two_links():
    n = _hub(0.0)
    n.add("Bus", "cavern", carrier="H2")
    n.add("Link", "in", bus0="h2", bus1="cavern", p_nom=30.0)
    n.add("Link", "out", bus0="cavern", bus1="h2", p_nom=20.0)
    n.add("Store", "cavern", bus="cavern", e_nom=400.0)
    n.stores["min_hours"], n.stores["charger"], n.stores["discharger"] = 1, "in", "out"
    system = read_system(n)
    names = {m.name for m in system.machines}
    assert {"store:cavern", "link:in", "link:out"} <= names
    assert not any("cavern" in x for x in system.notes)


def test_a_battery_that_mc_leaves_out_is_left_out_here():
    n = _hub()
    n.add("Load", "works", bus="hub", p_set=5.0)
    n.add("Bus", "cells", carrier="battery")
    n.add("Link", "charge", bus0="hub", bus1="cells", p_nom=10.0)
    n.add("Link", "discharge", bus0="cells", bus1="hub", p_nom=10.0)
    n.add("Store", "imported", bus="cells", e_nom=40.0, carrier="battery")
    system = read_system(n)
    assert any(x.startswith("imported") and "not counted" in x for x in system.notes)
    assert {m.name for m in system.machines} == {
        "supply",
        "link:electrolyser",
        "store:tank",
    }


def test_a_battery_carries_its_name_and_its_failure_data():
    n = _hub()
    n.add("Load", "works", bus="hub", p_set=5.0)
    data = {"outage_rate_value": [0.1, np.nan], "outage_rate_basis": ["FOR", ""]}
    n.add(
        "StorageUnit",
        ["known", "unknown"],
        bus="hub",
        p_nom=10.0,
        max_hours=4.0,
        mttr_hours=[5.0, np.nan],
        **data,
    )
    found = {s.reduced_by.name: s for s in read_system(n).stores if s.battery}
    known, unknown = found["battery:known"], found["battery:unknown"]
    assert (known.reduced_by.q, known.reduced_by.mttr_hours) == (0.1, 5.0)
    assert unknown.reduced_by.q is None and unknown.power_in == 10.0


def _weights(hours: int, weights) -> pypsa.Network:
    n = _hub()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.snapshot_weightings["generators"] = weights
    return n


def test_weights_that_would_drop_or_shuffle_hours_are_refused():
    with pytest.raises(SystemRefusal, match="8,760 modelled hours would be left out"):
        read_system(_weights(2 * YEAR, 0.5))
    with pytest.raises(SystemRefusal, match="change after 1 h"):
        read_system(_weights(24, np.tile([364.0, 366.0], 12)))
    # A leap year scaled to 8,760 h loses its last day and is one year all the same.
    assert read_system(_weights(8784, YEAR / 8784)).year.size == YEAR


def test_a_window_that_is_not_made_of_whole_days_is_named():
    system = read_system(_weights(1030, YEAR / 1030))
    assert any("1,030 modelled hours" in x for x in system.notes)
    assert not any("modelled hours" in x for x in read_system(_hub()).notes)


def test_a_line_joins_its_buses_only_while_it_is_there():
    n = _hub()
    n.add("Bus", "far", carrier="AC", v_nom=20.0)
    n.add("Line", "cable", bus0="hub", bus1="far", x=0.1, s_nom=10.0)
    n.add("Load", "works", bus="far", p_set=5.0)
    joined = read_system(n)
    assert len(joined.buses) == 2 and any("Lines and" in x for x in joined.notes)
    n.lines["active"] = False
    apart = read_system(n)
    assert len(apart.buses) == 3 and not any("Lines and" in x for x in apart.notes)


def test_what_can_be_bought_in_and_at_which_price():
    n = _hub()
    n.add("Bus", "early", carrier="H2")
    offers = ["__buy_h2", "free", "far", "yearly", "lost", "none"]
    n.add(
        "Generator",
        offers,
        bus=["h2", "h2", "early", "h2", "h2", "h2"],
        p_nom=[50.0, 5.0, 5.0, 5.0, 5.0, 0.0],
        marginal_cost=[90.0, 0.0, 90.0, 90.0, 200.0, 90.0],
        process_role=["", "buy_in", "buy_in", "buy_in", "shortfall", "buy_in"],
        e_sum_max=[np.inf, np.inf, np.inf, 100.0, np.inf, np.inf],
    )
    n.generators_t.p_max_pu["__buy_h2"] = np.r_[0.5, np.ones(23)]
    n.generators_t.marginal_cost["__buy_h2"] = np.r_[np.zeros(23) + 90.0, 120.0]
    system = read_system(n)
    bought, free = system.buy_ins
    assert (bought.name, free.name) == ("__buy_h2", "free")
    assert {bought.bus, free.bus} == {system.products["h2"][0]}
    np.testing.assert_allclose(bought.high, np.r_[25.0, np.full(23, 50.0)])
    np.testing.assert_allclose(bought.price, np.r_[np.full(23, 90.0), 120.0])
    assert np.isnan(free.price).all()  # no price is not a price of 0
    assert any("“far” buys in at “early”" in x for x in system.notes)
    assert any("“yearly” buys product in up to an amount" in x for x in system.notes)
    assert not any(f"“{x}”" in y for x in ("lost", "none") for y in system.notes)


def _of(kind: str, **load) -> pypsa.Network:
    """5 MW at a bus whose carrier is ``kind``, from a unit with 5 MW to spare."""
    n = _network(24)
    n.add("Bus", ["hub", "MV-1"], carrier=["AC", kind])
    n.add("Generator", "supply", bus="hub", p_nom=20.0)
    n.add("Link", "unit", bus0="hub", bus1="MV-1", p_nom=10.0)
    n.add("Load", "works", bus="MV-1", p_set=5.0, **load)
    return n


@pytest.mark.parametrize(
    "carrier, load, late",
    [
        ("MV-1", {}, False),
        ("heat", {}, False),
        ("chilled water", {}, False),
        ("", {"carrier": "heat"}, False),
        ("H2", {}, True),
        ("NH3", {}, True),
    ],
)
def test_what_can_come_in_late_when_nobody_has_said(carrier, load, late):
    """An unknown carrier can be electricity, and heat or cooling a month later is of no use (GK A2)."""
    n = _of(carrier, **load)
    system = read_system(n)
    assert system.products["MV-1"][1].make_up_hours == (720 if late else 0)
    assert any("can't come in late" in x for x in system.notes) != late
    settles = any("Naming the carrier settles it" in x for x in system.notes)
    assert settles == (carrier == "MV-1")

    out = {"link:unit": np.r_[np.zeros(100), np.ones(10), np.zeros(1090)] > 0}
    hours = np.resize(system.year, 1200)
    account = Dispatch(system).run(out, hours)
    assert account.short["MV-1"].sum() == pytest.approx(50.0, abs=1e-3)
    assert account.made_up["MV-1"].sum() == pytest.approx(50.0 * late, abs=1e-3)


def test_entered_terms_let_it_come_in_late():
    entered = ProductTerms("MV-1", make_up_hours=720)
    only_the_limit = ProductTerms("MV-1", delivery_limit=8.0)
    for terms, hours in ((entered, 720), (only_the_limit, 0)):
        system = read_system(_of("MV-1"), terms=[terms])
        found = system.products["MV-1"][1]
        assert (found.make_up_hours, found.delivery_limit) == (
            hours,
            terms.delivery_limit,
        )
        assert any("can't come in late" in x for x in system.notes) == (hours == 0)
        assert any("Naming the carrier" in x for x in system.notes)


@pytest.mark.parametrize("up_front", [True, False])
@pytest.mark.parametrize("attr", ["ramp_limit_up", "ramp_limit_down"])
def test_a_ramp_limit_is_read_or_named(attr, up_front):
    def limit(component: str, name: str, value: float):
        n = _hub()
        if up_front:
            getattr(n, component).loc[name, attr] = value
        else:
            series = pd.DataFrame({name: np.r_[1.0, np.full(23, value)]}, n.snapshots)
            getattr(n, f"{component}_t")[attr] = series
        return n

    unit = _unit(limit("links", "electrolyser", 0.05))
    ramps = {"ramp_limit_up": (0.05, 1.0), "ramp_limit_down": (1.0, 0.05)}
    assert (unit.up, unit.down) == ramps[attr]
    assert (
        unit.start == unit.up
    )  # without on/off states it rises from nothing at its ramp
    assert _unit(limit("links", "electrolyser", 1.0)) is None
    notes = read_system(limit("generators", "supply", 0.05)).notes
    assert any("ramp limits of “supply” are not counted" in x for x in notes)


@pytest.mark.parametrize("attr, value", [("committable", True), ("p_min_pu", 0.3)])
def test_the_minimum_load_of_a_generator_is_named(attr, value):
    n = _hub()
    assert not any("minimum load" in x for x in read_system(n).notes)
    n.generators[attr] = value
    assert any("minimum load" in x for x in read_system(n).notes)


@pytest.mark.parametrize(
    "component, name, attr, value, said",
    [
        ("generators", "supply", "p_max_pu", np.nan, "available power of “supply”"),
        ("generators", "supply", "sign", -1.0, "“supply” takes power"),
        ("links", "electrolyser", "p_max_pu", np.nan, "available power of “electro"),
        ("links", "electrolyser", "p_min_pu", np.nan, "minimum load of “electro"),
        ("links", "electrolyser", "efficiency", np.nan, "efficiency of “electro"),
        ("stores", "tank", "e_nom", np.nan, "size of “tank”"),
    ],
)
def test_a_value_that_is_no_number_is_refused(component, name, attr, value, said):
    n = _hub()
    getattr(n, component).loc[name, attr] = value
    with pytest.raises(SystemRefusal, match=said):
        read_system(n)


def test_a_rate_on_an_unknown_basis_is_refused():
    from services.adequacy.occurrence import OutageRateError

    n = _hub(outage_rate_value=0.02, outage_rate_basis="EAF", mttr_hours=24.0)
    with pytest.raises(OutageRateError, match="electrolyser"):
        read_system(n)


def test_outages_already_in_the_availability_are_not_drawn_again():
    from services.adequacy import occurrence

    n = _hub()
    real = occurrence.resolve_outage_params

    def resolved(n, component, **kw):
        out = real(n, component, **kw)
        if component == "generators":
            cols = ["source", "basis", "rate", "mttr_hours", "outages_in_availability"]
            out.loc["supply", cols] = ["user", "FOR", 0.1, 50.0, True]
        return out

    with pytest.MonkeyPatch.context() as m:
        m.setattr(occurrence, "resolve_outage_params", resolved)
        (supply,) = (x for x in read_system(n).machines if x.name == "supply")
    assert (supply.q, supply.mttr_hours) == (0.0, 1.0)


def _three_products():
    n = _hub()
    n.add("Load", "works", bus="hub", p_set=5.0)
    n.add("Bus", ["a", "b"], carrier="H2")
    n.add("Load", ["a", "b"], bus=["a", "b"], p_set=[1.0, 10.0])
    # 30 an hour for a, 200 for b, and nobody has said what h2 is worth.
    n.buses["lost_production_value"] = [np.nan, np.nan, 30.0, 20.0]
    return n


def test_the_order_of_serving_and_what_it_rests_on():
    def order(**kw):
        system = read_system(_three_products(), **kw)
        return [[system.buses[b] for b in group] for group in system.ranks], system

    ranks, system = order()
    assert ranks == [["hub"], ["b"], ["a"], ["h2"]]
    assert any("“hub”, then “b”, then “a”, then “h2”" in x for x in system.notes)
    assert any("value of “h2” is unavailable" in x for x in system.notes)
    ranks, system = order(priority=["h2", "hub"])
    assert ranks == [["h2"], ["hub"], ["b"], ["a"]]
    assert not any("unavailable" in x for x in system.notes)
    ranks, system = order(priority=["b", "h2", "a", "hub"])
    assert ranks == [["b"], ["h2"], ["a"], ["hub"]]
    assert not any("assumed" in x for x in system.notes)


def test_a_value_on_the_shortfall_generator_counts_in_the_order():
    n = _three_products()
    n.add("Generator", "lost", bus="h2", p_nom=50.0, marginal_cost=900.0)
    n.generators["process_role"] = ["", "shortfall"]
    system = read_system(n)
    assert [system.buses[g[0]] for g in system.ranks] == ["hub", "h2", "b", "a"]


def test_a_short_window_that_is_not_repeated_is_fine():
    weights = np.ones(YEAR)
    weights[-12:] = 1.001
    assert read_system(_weights(YEAR, weights)).year.size == YEAR


def test_a_generator_never_takes_power():
    n = _hub()
    n.generators["p_max_pu"] = -0.1
    assert read_system(n).flows[0].high.max() == 0.0


def test_one_product_alone_needs_no_word_about_the_order():
    notes = read_system(_hub()).notes
    assert not any("Served first" in x or "unavailable" in x for x in notes)


def test_a_battery_of_a_later_period_is_not_there_yet():
    n = _hub()
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [[2027, 2035], pd.date_range("2030-01-01", periods=24, freq="h")]
        )
    )
    n.investment_periods = [2027, 2035]
    n.snapshot_weightings["generators"] = 365.0
    n.add("Load", "works", bus="hub", p_set=5.0)
    n.add("StorageUnit", "bess", bus="hub", p_nom=5.0, max_hours=2.0, build_year=2035)
    found = [read_system(n, period=p).stores for p in (2027, 2035)]
    assert [sum(s.battery for s in stores) for stores in found] == [0, 1]


def test_the_price_of_bought_in_product_is_not_its_lost_production_value():
    n = _three_products()
    n.add("Generator", "__buy_h2", bus="h2", p_nom=50.0, marginal_cost=900.0)
    system = read_system(n)
    assert [system.buses[g[0]] for g in system.ranks] == ["hub", "b", "a", "h2"]


def test_what_every_hour_allows():
    """The limits in MW and MWh, and every port of a link with its factor."""
    n = _hub()
    n.add("Bus", "heat", carrier="heat")
    n.generators["p_max_pu"], n.stores["e_min_pu"], n.stores["e_max_pu"] = 0.9, 0.1, 0.8
    n.stores["standing_loss"] = 0.01
    n.links["p_max_pu"], n.links["p_min_pu"] = 0.95, -0.25
    n.links["bus2"], n.links["efficiency2"] = "heat", 0.2
    n.links["bus3"], n.links["efficiency3"] = "", 0.3
    n.links["business"] = "a column of the project's own"
    system = read_system(n)
    supply, electrolyser = system.flows
    (tank,) = system.stores
    assert (supply.low.max(), supply.high.max()) == pytest.approx((0.0, 90.0))
    assert electrolyser.low.max() == pytest.approx(-15.0)
    assert electrolyser.high.max() == pytest.approx(57.0)
    ports = {system.buses[b]: x[0] for b, x in electrolyser.ports}
    assert ports == pytest.approx({"hub": -1.0, "h2": 0.68, "heat": 0.2})
    assert (tank.floor.max(), tank.size.max()) == pytest.approx((20.0, 160.0))
    assert (tank.power_in, tank.power_out) == (np.inf, np.inf)
    assert tank.keeps == pytest.approx(0.99)


def test_delivery_terms_go_with_their_product():
    terms = ProductTerms("h2", make_up_hours=0, delivery_limit=CONTRACT)
    system = read_system(_hub(), terms=[terms])
    assert system.products["h2"] == (system.buses.index("h2"), terms)


def test_a_battery_with_the_name_of_a_product_store_hides_nothing():
    n = _hub()
    n.add("Load", "works", bus="hub", p_set=5.0)
    n.add("StorageUnit", "tank", bus="hub", p_nom=5.0, max_hours=2.0)
    assert [s.machine for s in read_system(n).stores] == [None, "store:tank"]


@pytest.mark.parametrize("hours, fits", [(8735, 0), (8736, 1), (8808, 1), (8809, 0)])
def test_fifty_two_weeks_and_a_leap_year_are_a_year(hours, fits):
    n = _weights(hours, 1.0)
    if fits:
        assert read_system(n).year.size == hours
        assert not any("modelled hours" in x for x in read_system(n).notes)
    else:
        with pytest.raises(SystemRefusal, match=f"stand for {hours:,} h"):
            read_system(n)


def test_a_year_that_is_not_made_of_whole_days_is_not_a_repeat():
    notes = read_system(_weights(8750, 1.0)).notes
    assert not any("modelled hours" in x for x in notes)


def test_a_contract_can_pause():
    n = _hub()
    pause = np.where(np.arange(24) < 6, 0.0, CONTRACT)
    n.loads_t.p_set = pd.DataFrame({"offtake": pause}, n.snapshots)
    system = read_system(n)
    np.testing.assert_array_equal(system.demand[system.products["h2"][0]], pause)


# ── sizes per stage ───────────────────────────────────────────────────────


def test_a_link_and_a_store_built_in_stages_have_the_size_of_the_stage():
    """10 MW and 4 MWh in 2030, 40 MW and 96 MWh more in 2040, solved and restored as the app does it."""
    from services.vintage_service import set_bounds_for_asset
    from tests.test_adequacy_portfolio import _solved

    n = _hub(1.0, contract=5.0)
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030, 2040], pd.date_range("2030-01-01", periods=24, freq="h")]
        )
    )
    n.investment_periods = [2030, 2040]
    n.snapshot_weightings["generators"] = n.snapshot_weightings["objective"] = 365.0
    n.links[["p_nom", "p_nom_max", "capital_cost"]] = 0.0, 500.0, 1.0
    n.stores[["e_nom", "e_nom_max", "capital_cost"]] = 0.0, 500.0, 1.0
    n.links["p_nom_extendable"] = n.stores["e_nom_extendable"] = True
    for kind, name, sizes in (
        ("Link", "electrolyser", (10.0, 40.0)),
        ("Store", "tank", (4.0, 96.0)),
    ):
        each = {"p_nom_min", "p_nom_max"}
        bounds = {str(y): dict.fromkeys(each, x) for y, x in zip((2030, 2040), sizes)}
        set_bounds_for_asset(n, kind, name, bounds)
    _solved(n, multi_investment_periods=True)
    assert (n.links.p_nom_opt.item(), n.stores.e_nom_opt.item()) == (50.0, 100.0)
    for period, power, energy in ((2030, 10.0, 4.0), (2040, 50.0, 100.0)):
        system = read_system(n, period=period)
        (link,) = (f for f in system.flows if f.machine == "link:electrolyser")
        assert link.high.max() == pytest.approx(power)
        assert system.stores[0].size.max() == pytest.approx(energy)


# ── what must not pass unseen ─────────────────────────────────────────────


def test_a_battery_store_on_the_bus_of_the_site_takes_nothing_with_it():
    n = _hub()
    n.add("Bus", "grid", carrier="AC")
    n.add("Link", "import", bus0="grid", bus1="hub", p_nom=5.0)
    n.add("Store", "cells", bus="hub", e_nom=40.0, carrier="battery")
    system = read_system(n)
    names = {m.name for m in system.machines}
    assert names == {"supply", "link:electrolyser", "link:import", "store:tank"}
    assert any(x.startswith("cells: ") for x in system.notes)


@pytest.mark.parametrize("what", ["Generator", "Load", "StorageUnit", "Store", "Line"])
def test_the_links_stay_when_anything_else_is_at_the_bus_of_the_battery(what):
    n = _hub()
    n.add("Bus", ["cells", "far"], carrier="AC")
    n.add("Link", "charge", bus0="hub", bus1="cells", p_nom=10.0)
    n.add("Link", "discharge", bus0="cells", bus1="hub", p_nom=10.0)
    n.add("Store", "imported", bus="cells", e_nom=40.0, carrier="battery")

    def links():
        return {f.machine for f in read_system(n).flows} & {
            "link:charge",
            "link:discharge",
        }

    assert not links()
    if what == "Line":
        n.add("Line", "x", bus0="far", bus1="cells", x=0.1, s_nom=5.0)
    else:
        n.add(what, "x", bus="cells")
    assert len(links()) == 2


def test_the_links_stay_when_they_lead_on():
    n = _hub()
    n.add("Bus", ["cells", "far"], carrier="AC")
    n.add("Link", "in", bus0="hub", bus1="cells", p_nom=10.0)
    n.add("Link", "out", bus0="cells", bus1="far", p_nom=10.0)
    n.add("Store", "imported", bus="cells", e_nom=40.0, carrier="battery")
    assert {"link:in", "link:out"} <= {f.machine for f in read_system(n).flows}


def test_the_loss_of_a_store_comes_from_its_series():
    n = _hub()
    n.stores_t["standing_loss"] = pd.DataFrame({"tank": 0.02}, n.snapshots)
    assert read_system(n).stores[0].keeps == pytest.approx(0.98)
    n.stores_t["standing_loss"].iloc[3] = 0.05
    with pytest.raises(SystemRefusal, match="standing loss of “tank” changes"):
        read_system(n)


def test_a_sign_that_turns_supply_and_demand_round_is_refused():
    n = _hub()
    n.add("Load", "gives", bus="h2", p_set=5.0, sign=1.0)
    with pytest.raises(SystemRefusal, match="“gives” is a load with a sign"):
        read_system(n)
    n.loads.loc["gives", "p_set"] = 0.0
    assert read_system(n).demand[read_system(n).products["h2"][0]].max() == CONTRACT
    n.stores["sign"] = -1.0
    with pytest.raises(SystemRefusal, match="“tank” has a sign"):
        read_system(n)


def test_a_load_with_the_name_of_a_bus_does_not_change_the_bus():
    n = _hub()
    n.add("Load", "h2", bus="hub", p_set=5.0)
    system = read_system(n)
    assert list(system.products) == ["h2"]
    assert [s.machine for s in system.stores] == ["store:tank"]


def test_a_line_built_at_nothing_joins_nothing():
    n = _hub()
    n.add("Bus", "far", carrier="AC", v_nom=20.0)
    n.add(
        "Line",
        "cable",
        bus0="hub",
        bus1="far",
        x=0.1,
        s_nom=10.0,
        s_nom_extendable=True,
    )
    n.lines["s_nom_opt"] = 0.0
    assert len(read_system(n).buses) == 3
    n.lines["s_nom_opt"] = 5.0
    assert len(read_system(n).buses) == 2
    n.lines[["s_nom", "s_nom_extendable"]] = 0.0, False
    n.lines["s_nom_extendable"] = False
    assert len(read_system(n).buses) == 3


def test_limits_of_the_whole_system_are_named():
    from services.solver_service import SolverConfig

    n = _hub()
    assert not any(
        "whole system" in x for x in read_system(n, cfg=SolverConfig()).notes
    )
    goal = SolverConfig(co2_limit_t_per_yr=0.0)
    assert any("CO2 limit of the goals" in x for x in read_system(n, cfg=goal).notes)
    n.add("GlobalConstraint", "co2_cap", sense="<=", constant=10.0)
    assert any("not counted: “co2_cap”." in x for x in read_system(n).notes)


@pytest.mark.parametrize(
    "component, name, attr",
    [
        ("generators", "supply", "p_set"),
        ("links", "electrolyser", "p_set"),
        ("stores", "tank", "e_set"),
        ("stores", "tank", "p_set"),
        ("storage_units", "bess", "p_set"),
        ("storage_units", "bess", "state_of_charge_set"),
    ],
)
def test_a_fixed_operation_is_named(component, name, attr):
    n = _hub()
    n.add("StorageUnit", "bess", bus="hub", p_nom=5.0, max_hours=2.0)
    assert not any("fixed operation" in x for x in read_system(n).notes)
    said = f"fixed operation of “{name}” is not counted"
    getattr(n, component).loc[name, attr] = 1.0
    assert any(said in x for x in read_system(n).notes)
    getattr(n, component).loc[name, attr] = np.nan
    getattr(n, f"{component}_t")[attr] = pd.DataFrame({name: 1.0}, n.snapshots)
    assert any(said in x for x in read_system(n).notes)


# ── units with a minimum load ─────────────────────────────────────────────


def _unit(n, name: str = "electrolyser"):
    (flow,) = (f for f in read_system(n).flows if f.machine == f"link:{name}")
    return flow.unit


def _process(**more) -> dict:
    limits = {"committable": True, "p_min_pu": 0.4, "min_up_time": 24}
    return limits | {"min_down_time": 8, "ramp_limit_up": 0.2} | more


def test_a_unit_keeps_its_limits():
    unit = _unit(_hub(**_process()))
    assert unit.load == pytest.approx(0.4 * 60.0)
    assert (unit.size, unit.least_on, unit.least_off) == (60.0, 24, 8)
    assert (unit.up, unit.down, unit.start) == (0.2, 1.0, 1.0)
    assert _unit(_hub()) is None


def test_a_start_reaches_at_least_the_minimum_load():
    assert _unit(_hub(**_process(ramp_limit_start_up=0.5))).start == 0.5
    assert _unit(_hub(**_process(ramp_limit_start_up=0.1))).start == 0.4


def test_a_link_with_a_minimum_load_alone_has_no_waiting_times():
    unit = _unit(_hub(p_min_pu=0.3, min_up_time=24, min_down_time=8))
    assert (unit.load, unit.least_on, unit.least_off) == (18.0, 0, 0)


def test_times_and_ramps_count_in_steps_as_in_the_plan():
    """In steps of three hours, 8 steps are 24 h, and 0.6 a step is 0.2 an hour."""
    n = _hub(**_process(ramp_limit_up=0.6, ramp_limit_start_up=0.5))
    n.set_snapshots(pd.date_range("2030-01-01", periods=8, freq="3h"))
    for column in ("objective", "generators", "stores"):
        n.snapshot_weightings[column] = 3.0 * 365.0
    unit = _unit(n)
    assert (unit.least_on, unit.least_off) == (72, 24)
    assert (unit.up, unit.start) == (pytest.approx(0.2), 0.5)


def test_a_unit_that_runs_both_ways_is_refused():
    n = _hub(p_min_pu=-1.0, ramp_limit_up=0.2)
    with pytest.raises(SystemRefusal, match="“electrolyser” runs in both directions"):
        read_system(n)


def test_one_connection_keeps_the_limits_of_its_links():
    n = _hub(**_process())
    n.add("Bus", "far", carrier="AC")
    n.add("Link", "way", bus0="far", bus1="hub", p_nom=5.0)
    n.links["physical_connection"] = ["cable", "cable"]
    units = [f.unit for f in read_system(n).flows if f.machine.startswith("link:")]
    assert sorted(u is None for u in units) == [False, True]


def test_a_contract_in_shipments_names_how_a_missed_one_comes_in():
    """Only where a late delivery can be counted at all, and only for a contract that pauses."""
    n = _hub()
    n.loads_t.p_set["offtake"] = np.where(np.arange(24) < 6, 4.0 * 25.0, 0.0)

    def named(system) -> bool:
        return f"What a shipment of “h2” misses {LATE_SHIPMENT}" in system.notes

    assert named(read_system(n))
    assert not named(read_system(n, terms=[ProductTerms("h2", make_up_hours=0)]))
    assert not named(read_system(_hub()))
