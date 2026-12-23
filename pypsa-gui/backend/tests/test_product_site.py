# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""What ``product_site`` reads from a solved network, and what it refuses."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.product_site import WINDOW, ProductTerms, SiteRefusal, read_site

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
    site = read_site(n)
    assert site.year.size == YEAR
    np.testing.assert_array_equal(site.year[:1344], np.tile(np.arange(672), 2))


def test_weeks_of_their_own_weight_follow_each_other():
    n = _hub()
    n.set_snapshots(pd.date_range("2030-01-01", periods=48, freq="h"))
    n.snapshot_weightings["generators"] = np.repeat([100.0, 265.0], 24)
    year = read_site(n).year
    assert (
        (year < 24).sum() == 2400
        and np.all(year[:2400] < 24)
        and np.all(year[2400:] >= 24)
    )


def test_steps_of_three_hours_become_hours():
    n = _hub()
    n.set_snapshots(pd.date_range("2030-01-01", periods=8, freq="3h"))
    n.snapshot_weightings["generators"] = YEAR / 8
    n.loads_t.p_set = pd.DataFrame({"offtake": np.arange(8.0) + 1}, n.snapshots)
    site = read_site(n)
    np.testing.assert_array_equal(
        site.demand[site.products["h2"][0]], np.repeat(np.arange(8.0) + 1, 3)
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
    early, late = (read_site(n, period=p) for p in (2027, 2035))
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
    assert {m.name for m in read_site(n).machines} == {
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
    site = read_site(n)
    names = {m.name for m in site.machines}
    assert names == {"supply", "link:electrolyser", "store:tank"}
    assert len(site.flows) == 2 and len(site.stores) == 1
    assert [site.buses[b] for b in site.demand] == ["h2"]


def test_buses_joined_by_lines_are_one_place():
    n = _hub()
    n.add("Bus", ["x", "y", "z"], carrier="AC", v_nom=20.0)
    for k, (a, b) in enumerate((("y", "z"), ("x", "y"), ("hub", "x"))):
        n.add("Line", f"l{k}", bus0=a, bus1=b, x=0.1, s_nom=10.0)
    n.add("Load", "far", bus="z", p_set=30.0)
    site = read_site(n)
    assert len(site.buses) == 2
    (supply,) = (f for f in site.flows if f.machine == "supply")
    assert site.demand[supply.ports[0][0]].max() == 30.0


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
    site = read_site(n)
    (battery,) = [s for s in site.stores if s.battery]
    assert (battery.power_in, battery.power_out) == pytest.approx((9.0, 9.0))
    assert battery.size.max() == pytest.approx(36.0)
    assert any("“loose”" in x for x in site.notes)
    assert not any("“none”" in x or "“battery”" in x for x in site.notes)


def test_a_battery_kept_as_store_and_links_is_one_battery():
    n = _hub()
    n.add("Load", "works", bus="hub", p_set=5.0)
    n.add("Bus", "cells", carrier="battery")
    n.add("Link", "charge", bus0="hub", bus1="cells", p_nom=10.0, efficiency=0.9)
    n.add("Link", "discharge", bus0="cells", bus1="hub", p_nom=12.5, efficiency=0.8)
    n.add("Store", "battery", bus="cells", e_nom=40.0)
    n.stores["min_hours"] = [np.nan, 1.0]
    n.stores["charger"], n.stores["discharger"] = ["", "charge"], ["", "discharge"]
    site = read_site(n)
    assert sum(s.battery for s in site.stores) == 1 and len(site.stores) == 2
    assert not {"link:charge", "link:discharge"} & {f.machine for f in site.flows}


def test_electricity_is_no_product():
    n = _hub()
    n.add("Load", "works", bus="hub", p_set=5.0)
    assert list(read_site(n).products) == ["h2"]


def test_links_without_a_connection_name_or_a_size_stand_alone():
    n = _hub()
    n.add("Bus", "grid", carrier="AC")
    n.add("Link", ["one", "two"], bus0="grid", bus1="hub", p_nom=5.0)
    n.add("Link", "unbuilt", bus0="grid", bus1="hub", p_nom=0.0)
    n.links["physical_connection"] = ["", " ", None, "cable"]
    names = {f.machine for f in read_site(n).flows}
    assert {"link:electrolyser", "link:one", "link:two"} <= names
    # Two rows of one cable, neither with outage data: one machine, which is named as such.
    n.links["physical_connection"] = ["", "cable", "cable", "cable"]
    site = read_site(n)
    assert sum(f.machine == "link:one" for f in site.flows) == 2
    assert [m.q for m in site.machines if m.name == "link:one"] == [None]


def test_import_and_export_of_one_connection_fail_together():
    n = _hub()
    data = {"outage_rate_value": 0.01, "outage_rate_basis": "FOR", "mttr_hours": 10.0}
    n.add("Bus", "grid", carrier="AC")
    n.add("Link", "import", bus0="grid", bus1="hub", p_nom=5.0, **data)
    n.add("Link", "export", bus0="hub", bus1="grid", p_nom=5.0, **data)
    n.links["physical_connection"] = ["", "cable", "cable"]
    site = read_site(n)
    assert [m.name for m in site.machines if m.q] == ["link:import"]
    assert sum(f.machine == "link:import" for f in site.flows) == 2
    n.links.at["export", "mttr_hours"] = 20.0
    with pytest.raises(SiteRefusal, match="“import” and “export” are one connection"):
        read_site(n)


@pytest.mark.parametrize(
    "change, said",
    [
        (
            lambda n: n.links.isetitem(n.links.columns.get_loc("committable"), True),
            "“electrolyser” has a minimum load",
        ),
        (
            lambda n: n.links.isetitem(n.links.columns.get_loc("p_min_pu"), 0.2),
            "“electrolyser” has a minimum load",
        ),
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
    with pytest.raises(SiteRefusal, match=said):
        read_site(n)


def test_steps_it_cannot_count_are_refused():
    n = _hub()
    n.set_snapshots(pd.date_range("2030-01-01", periods=48, freq="30min"))
    n.snapshot_weightings.loc[:, :] = YEAR / 48
    with pytest.raises(SiteRefusal, match="steps of whole hours"):
        read_site(n)
    n = _hub()
    n.set_snapshots(pd.date_range("2030-01-01", periods=16, freq="90min"))
    n.snapshot_weightings.loc[:, :] = YEAR / 16
    with pytest.raises(SiteRefusal, match="steps of 1.5 h"):
        read_site(n)
    n = _hub()
    n.snapshot_weightings["generators"] = np.repeat([0.0, 730.0], 12)
    with pytest.raises(SiteRefusal, match="weight above 0"):
        read_site(n)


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
        read_site(n)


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
    with pytest.raises(SiteRefusal, match=said):
        read_site(_hub(), **kw)


def test_a_rate_of_zero_needs_no_repair_time():
    n = _hub(outage_rate_value=0.0, outage_rate_basis="FOR", mttr_hours=0.0)
    (m,) = [m for m in read_site(n).machines if m.name == "link:electrolyser"]
    assert m.q == 0.0


def test_the_shortest_make_up_period_is_one_window():
    terms = [ProductTerms("h2", make_up_hours=WINDOW)]
    assert read_site(_hub(), terms=terms).products["h2"]
