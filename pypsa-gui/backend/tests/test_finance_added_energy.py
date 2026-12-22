"""The LCOE divides what the investment adds by the electricity it adds (E5-02, BC-LCOE-1)."""

import dataclasses
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.slack import INVOLUNTARY_SLACK_CARRIER
from services.finance.added_energy import (
    FUEL_MIXED,
    OUTPUT_KIND_UNKNOWN,
    WORDS,
    added_costs,
    not_established_words,
)
from services.finance.case import Template, TemplateLine
from services.finance.engine import run_case
from services.finance.report import _project_payload
from services.results.finance_case import (
    _electricity,
    _makes_electricity,
    _new_capacity_share,
    _other_output,
    _product_equipment,
    _unknown_output,
)
from services.study_chain.lifecycle_cost import from_finance_result
from tests.test_finance_engine import LAYER, _case

D = 1.09 ** np.arange(11)  # the close, then ten operating years, at the cost of equity
PV10 = float(np.sum(1.0 / D[1:]))


def _line(key, stream, amount, **kw):
    return TemplateLine(
        key,
        stream,
        amount,
        "opex" if stream in ("fom", "vom", "fuel") else "tariff",
        source=kw.pop(
            "source", "asset" if stream in ("fom", "vom", "fuel") else "bill"
        ),
        **kw,
    )


def _run(actual, site, *, mwh, site_mwh, share=None, lines=(), site_lines=()):
    """Unit `pv` is new, `old` stands on both sites."""
    base = _case(fin_over={"degradation_by_asset": {"pv": 0.0, "old": 0.0}})
    case = dataclasses.replace(
        base,
        templates=(
            Template(
                first_year=2031,
                lines=(*actual, *lines),
                energy_mwh={"pv": 1.0},
                electricity_mwh=mwh,
            ),
        ),
        counterfactual=(
            Template(
                first_year=2031, lines=(*site, *site_lines), electricity_mwh=site_mwh
            ),
        ),
        new_capacity_share={"old": 0.0} if share is None else share,
    )
    return run_case(case, layers=LAYER)


def _lcoe(r):
    return r.metrics["lcoe_nominal_per_mwh"]


BILL, SITE_BILL = (
    _line("bill", "energy_import", -60.0),
    _line("bill", "energy_import", -400.0),
)


def test_added_cost_over_added_electricity_by_hand():
    """`old` makes 10 on both sites, `pv` adds 5: only the 5 divide, and the site's own cost stays out."""
    fuel = _line("asset:opex:Generator:old", "vom", -50.0)
    r = _run(
        (BILL, fuel),
        (SITE_BILL, fuel),
        mwh={"pv": 5.0, "old": 10.0},
        site_mwh={"old": 10.0},
    )
    value = np.r_[0.0, np.full(10, 340.0)]  # the bill it saves; it adds no running cost
    num = float(np.sum((value - r.cash["equity_post_tax"]) / D))
    assert _lcoe(r) == pytest.approx(num / (5.0 * PV10), rel=1e-12)
    assert "lcoe_on_incremental_value" in r.flags


def test_output_moved_from_the_old_unit_to_the_new_is_not_added():
    """The data centre: a new genset takes over the old one's output, so nothing is added."""
    r = _run((BILL,), (SITE_BILL,), mwh={"pv": 6.0, "old": 4.0}, site_mwh={"old": 10.0})
    assert _lcoe(r) is None and r.metrics["lcoe_real_per_mwh"] is None
    assert "lcoe_not_established:investment_adds_almost_no_energy" in r.flags
    assert "lcoe_on_incremental_value" not in r.flags
    assert (
        r.metrics["project_post_tax_npv"] is not None
        and r.metrics["equity_post_tax_irr"] is not None
    )


@pytest.mark.parametrize("added,shown", [(0.49, False), (0.51, True)])
def test_the_limit_is_five_percent_of_the_new_units_output(added, shown):
    """10 from the new unit, of which `added` is on top of what the site made without it."""
    r = _run(
        (BILL,),
        (SITE_BILL,),
        mwh={"pv": 10.0, "old": 1.0},
        site_mwh={"old": 11.0 - added},
    )
    assert (_lcoe(r) is not None) is shown


def test_a_small_new_unit_at_a_large_owner_gets_its_figure():
    """1 of 1,000 MWh is 0.1 % of all own output, and all of the new unit's."""
    r = _run(
        (BILL,), (SITE_BILL,), mwh={"pv": 1.0, "old": 999.0}, site_mwh={"old": 999.0}
    )
    assert _lcoe(r) > 0


def test_an_idle_old_unit_that_now_runs_is_not_new():
    """No new capacity runs, so the limit reads all own output: 3 of 100 is too little, although
    it is all of what the once idle unit makes."""
    r = _run(
        (BILL,),
        (SITE_BILL,),
        mwh={"old": 97.0, "idle": 3.0},
        site_mwh={"old": 97.0, "idle": 0.0},
        share={"old": 0.0, "idle": 0.0},
    )
    assert "lcoe_not_established:investment_adds_almost_no_energy" in r.flags


def test_an_enlarged_unit_is_new_by_the_share_it_grew():
    """Half of its 20 MWh is new capacity: 0.6 is above 5 % of 10 and below 5 % of 20."""
    r = _run(
        (BILL,),
        (SITE_BILL,),
        mwh={"old": 20.0},
        site_mwh={"old": 19.4},
        share={"old": 0.5},
    )
    assert _lcoe(r) is not None


@pytest.mark.parametrize(
    "mwh,site_mwh,unit",
    [({"pv": None}, {}, "pv"), ({"pv": 5.0}, {"fuel_cell": None}, "fuel_cell")],
)
def test_unknown_generation_on_either_site_names_the_unit(mwh, site_mwh, unit):
    r = _run((BILL,), (SITE_BILL,), mwh=mwh, site_mwh=site_mwh)
    assert (
        _lcoe(r) is None
        and f"lcoe_not_established:generation_unknown:“{unit}”" in r.flags
    )
    assert unit in not_established_words(r.flags)
    assert from_finance_result(r).levelised_per_mwh is None


def test_one_cause_at_a_time_and_at_most_five_names():
    units = {f"u{i}": None for i in range(8)}
    r = _run((BILL,), (SITE_BILL,), mwh=units, site_mwh={})
    said = not_established_words(r.flags)
    assert "“u0”, “u1”, “u2”, “u3”, “u4” and 3 more" in said and "u5" not in said
    five = _run((BILL,), (SITE_BILL,), mwh=dict(list(units.items())[:5]), site_mwh={})
    assert "“u4”, so" in not_established_words(five.flags)
    mixed = dataclasses.replace(r.case, unknown_output={"u1": FUEL_MIXED})
    said = not_established_words(run_case(mixed, layers=LAYER).flags)
    assert said == WORDS[FUEL_MIXED].format(units="“u1”")
    both = dataclasses.replace(
        r.case, unknown_output={"u1": FUEL_MIXED, "u2": OUTPUT_KIND_UNKNOWN}
    )
    said = not_established_words(run_case(both, layers=LAYER).flags)
    assert said == WORDS[OUTPUT_KIND_UNKNOWN].format(units="“u2”")


def test_a_battery_alone_adds_no_electricity_and_says_so():
    """No owned unit makes electricity on either site: a reason, not an empty figure."""
    r = _run((BILL,), (SITE_BILL,), mwh={}, site_mwh={})
    assert (
        _lcoe(r) is None
        and "lcoe_not_established:investment_adds_almost_no_energy" in r.flags
    )


def test_an_investment_in_product_equipment_has_no_lcoe(monkeypatch):
    """BC-LCOE-2, behind one switch: an electrolyser's cost is no cost of electricity."""
    import services.finance.added_energy as A

    r = _run((BILL,), (SITE_BILL,), mwh={"pv": 5.0}, site_mwh={})
    case = dataclasses.replace(r.case, product_equipment=("electrolyser",))
    said = run_case(case, layers=LAYER)
    assert _lcoe(said) is None and "electrolyser" in not_established_words(said.flags)
    monkeypatch.setattr(A, "PRODUCT_RULE", False)
    assert _lcoe(run_case(case, layers=LAYER)) == _lcoe(r)


def test_the_product_rule_holds_without_a_comparison_site_too(monkeypatch):
    """For the LCOE and for the lifecycle cost per MWh; the 5 % limit does not apply there."""
    import services.finance.added_energy as A

    r = _run((BILL,), (), mwh={"pv": 5.0}, site_mwh={})
    r = run_case(dataclasses.replace(r.case, counterfactual=()), layers=LAYER)
    assert _lcoe(r) is not None
    assert from_finance_result(r).levelised_per_mwh is not None
    case = dataclasses.replace(r.case, product_equipment=("electrolyser",))
    said = run_case(case, layers=LAYER)
    assert _lcoe(said) is None and "electrolyser" in not_established_words(said.flags)
    lc = from_finance_result(said)
    assert lc.levelised_per_mwh is None and lc.total == from_finance_result(r).total
    assert "levelised_per_mwh_not_established:makes_another_product" in lc.flags
    assert "savings" not in lc.scope
    monkeypatch.setattr(A, "PRODUCT_RULE", False)
    assert _lcoe(run_case(case, layers=LAYER)) == _lcoe(r)


@pytest.mark.parametrize("residue", [0.0, 1e-6])
def test_a_new_unit_that_makes_a_solvers_residue_does_not_pass_the_limit(residue):
    r = _run(
        (BILL,),
        (SITE_BILL,),
        mwh={"old": 1010.0, "new": residue},
        site_mwh={"old": 1000.0},
        share={"old": 0.0, "new": 1.0},
    )
    assert _lcoe(r) is None
    assert "lcoe_not_established:investment_adds_almost_no_energy" in r.flags


def test_an_investment_that_lowers_the_cost_of_its_electricity_has_no_lcoe():
    fuel = _line("asset:opex:Generator:old", "fuel", -10.0)
    r = _run(
        (BILL, fuel),
        (SITE_BILL, dataclasses.replace(fuel, amount=-5000.0)),
        mwh={"pv": 5.0, "old": 10.0},
        site_mwh={"old": 10.0},
    )
    assert (
        _lcoe(r) is None
        and "lcoe_not_established:investment_lowers_the_cost" in r.flags
    )


def _costs(lines, site):
    r = _run(lines, site, mwh={"pv": 5.0}, site_mwh={})
    return float(added_costs(r.op, r.op_counterfactual)[1])


def test_the_units_own_running_cost_counts_with_its_sign():
    old, new = (
        _line(f"asset:opex:Generator:{g}", "vom", -30.0) for g in ("old", "new")
    )
    assert _costs(
        (dataclasses.replace(old, amount=-10.0), new), (old,)
    ) == pytest.approx(10.0)


def test_a_unit_that_makes_no_electricity_saves_value_not_cost():
    """A heat boiler runs less: its heat is not in the energy, so its fuel is no part of the cost."""
    boiler = _line("asset:opex:Generator:boiler", "fuel", -30.0, other_output=True)
    fom = _line("asset:fom:Link:electrolyser", "fom", -10.0, other_output=True)
    assert _costs((dataclasses.replace(boiler, amount=-1.0),), (boiler,)) == 0.0
    assert _costs(
        (boiler, fom), (dataclasses.replace(boiler, amount=-25.0),)
    ) == pytest.approx(15.0)


def test_a_bought_product_saved_is_value_not_a_lower_cost():
    buy = _line("asset:opex:Generator:buy_nh3", "fuel", -20.0, product=True)
    assert _costs((buy,), (dataclasses.replace(buy, amount=-90.0),)) == 0.0
    assert _costs((dataclasses.replace(buy, amount=-90.0),), (buy,)) == pytest.approx(
        70.0
    )


@pytest.mark.parametrize(
    "stream",
    ["energy_import", "network_capacity", "ppa_settlement", "energy_wholesale"],
)
def test_splitting_a_bill_line_changes_nothing(stream):
    """The bill rises from 100 to 130, one of its items by more, the other falls."""
    whole = _costs(
        (_line("bill", "energy_import", -130.0),),
        (_line("bill", "energy_import", -100.0),),
    )
    split = _costs(
        (_line("bill", "energy_import", -50.0), _line("b2", stream, -80.0)),
        (_line("bill", "energy_import", -90.0), _line("b2", stream, -10.0)),
    )
    assert whole == split == pytest.approx(30.0)


def test_co2_is_its_own_group_and_a_shared_charge_counts():
    co2 = _line("co2:grid_import", "other", -5.0, source="co2")
    assert _costs((BILL, co2), (SITE_BILL,)) == pytest.approx(
        5.0
    )  # the bill it saves pays none of it


def test_the_checked_inputs_hold_the_added_electricity_and_the_lifecycle_cost_has_no_unit_cost():
    r = _run(
        (BILL,), (SITE_BILL,), mwh={"pv": 5.0, "old": 10.0}, site_mwh={"old": 10.0}
    )
    assert (
        _project_payload(r, r.case)["lcoe_inputs"]["energy_mwh"] == [0.0] + [5.0] * 10
    )
    # The lifecycle total leaves savings out, so with a comparison site no energy covers the same units.
    lc = from_finance_result(r)
    assert lc.total > 0 and lc.levelised_per_mwh is None
    assert lc.scope.endswith(": added costs, savings not deducted")
    assert "levelised_per_mwh_not_established:savings_left_out" in lc.flags


# ── what counts as electricity (the adapter) ─────────────────────────────────


@pytest.mark.parametrize(
    "carrier,unit,expected",
    [
        ("AC", "", True),
        ("low voltage", "MW", True),
        ("AC", float("nan"), True),
        ("heat", "", False),
        ("urban central heat", "MW_th", False),
        ("AC", "MW_th", False),
        ("steam", "", False),
        ("H2", "", False),
        ("hydrogen", "MWh", False),
        ("NH3", "MWh", False),
        ("ammonia", "MWh", False),
        ("gas", "", False),
        ("Diesel", "", False),
        ("ore", "t", False),
        ("AC", "kg", False),
        ("process", "t/h", False),
        ("AC", "widgets", None),
        *(
            (c, "", False)
            for c in (
                "process steam",
                "green hydrogen",
                "solid biomass",
                "biomethane",
                "LPG",
                "cooling",
                "e-ammonia",
                "natural gas",
            )
        ),
        ("LV", "", True),
        ("site grid", "", True),
        ("something", "", None),
        ("something", "MW", None),
    ],
)
def test_which_bus_takes_electricity(carrier, unit, expected):
    n = pypsa.Network()
    n.add("Bus", "b", carrier=carrier)
    n.buses["unit"] = [unit]
    n.add("Bus", ["grid", "site"], carrier=["AC", "site grid"])
    n.add("Link", "poc", bus0="grid", bus1="site")
    assert _makes_electricity(n, SimpleNamespace(poc_link="poc"), "b") is expected


#: No meter: only the known electric carriers count.
PARSED = SimpleNamespace(poc_link=None)


@pytest.fixture
def plant():
    n = pypsa.Network(snapshots=range(2))
    for bus, carrier in (
        ("el", "AC"),
        ("gas", "gas"),
        ("heat", "heat"),
        ("ore", "ore"),
        ("odd", "AC"),
    ):
        n.add("Bus", bus, carrier=carrier)
    n.buses["unit"] = ["", "", "", "t", "widgets"]
    for g, bus in (
        ("pv", "el"),
        ("supply", "gas"),
        ("solar_heat", "heat"),
        ("mine", "ore"),
        ("__buy_nh3", "el"),
        ("__lost_nh3", "el"),
        ("__voll_load", "el"),
        ("shed", "el"),
    ):
        n.add("Generator", g, bus=bus, p_nom=1.0)
    n.generators.loc["shed", "carrier"] = INVOLUNTARY_SLACK_CARRIER
    n.add("Link", "chp", bus0="gas", bus1="el", bus2="heat")
    return n


def test_only_electricity_of_the_owners_units_counts(plant, monkeypatch):
    import services.results.finance_case as F

    links = pd.DataFrame(
        {"chp": [2.0, 3.0], "other_chp": [9.0, 9.0]}, index=plant.snapshots
    )
    monkeypatch.setattr(F._lp, "site_link_generation", lambda *a: links)
    monkeypatch.setattr(
        F._lp, "site_generating_ports", lambda *a: {"chp": [1], "other_chp": [1]}
    )
    plant.add("Link", "other_chp", bus0="gas", bus1="el")
    owned = {("Link", "chp"), *(("Generator", g) for g in plant.generators.index)}
    gen = {g: 7.0 for g in plant.generators.index}
    got = _electricity(plant, PARSED, owned, gen, np.array([True, True]))
    assert got == {"pv": 7.0, "chp": 5.0}
    links["chp"] = [2.0, np.nan]  # a Link fed by fuel and stored electricity
    plant.generators.at["mine", "bus"] = "odd"  # a unit the app does not know
    got = _electricity(plant, PARSED, owned, gen, np.array([True, True]))
    assert got == {"pv": 7.0, "chp": None, "mine": None}
    links["chp"] = [2.0, 3.0]  # known MW, onto a bus with a unit the app does not know
    for bus, expected in (("odd", {"chp": None}), ("ore", {})):
        plant.links.at["chp", "bus1"] = bus
        got = _electricity(plant, PARSED, owned, gen, np.array([True, True]))
        assert {k: v for k, v in got.items() if k == "chp"} == expected


def test_why_the_electricity_of_a_unit_is_not_known(plant, monkeypatch):
    import services.results.finance_case as F

    links = {"chp": ([1], True)}
    monkeypatch.setattr(F._lp, "_converting_links", lambda *a: links)
    plant.generators.at["mine", "bus"] = "odd"
    sides = [{"pv": 7.0, "chp": None}, {"mine": None, "supply": 1.0}]
    kind, mixed = OUTPUT_KIND_UNKNOWN, FUEL_MIXED
    assert _unknown_output(plant, PARSED, sides) == {"chp": mixed, "mine": kind}
    plant.links.at["chp", "bus1"] = "odd"
    assert _unknown_output(plant, PARSED, sides)["chp"] == kind
    # Known kind and fuel: the solve holds no output, which the case says by default.
    plant.links.at["chp", "bus1"] = "el"
    links["chp"] = ([1], False)
    assert _unknown_output(plant, PARSED, [{"pv": None, "chp": None}]) == {}


def test_which_units_make_something_else_than_electricity(plant, monkeypatch):
    import services.results.finance_case as F

    monkeypatch.setattr(F._lp, "site_generating_links", lambda *a: ["chp"])
    plant.add("Bus", "h2", carrier="H2")
    plant.add("Link", ["electrolyser", "cable"], bus0="el", bus1=["h2", "el"])
    plant.add(
        "Link", "boiler", bus0="gas", bus1="heat", bus2="el", efficiency2=-0.01
    )  # it draws power
    plant.add("Store", "tank", bus="h2")
    plant.add("StorageUnit", "bess", bus="el")
    owned = {("Link", k) for k in plant.links.index} | {
        ("Generator", g) for g in ("pv", "supply", "solar_heat")
    }
    owned |= {("Store", "tank"), ("StorageUnit", "bess")}
    other = {
        ("Link", "electrolyser"),
        ("Link", "boiler"),
        ("Generator", "solar_heat"),
        ("Store", "tank"),
    }
    assert (
        _other_output(plant, PARSED, owned) == other
    )  # the CHP's gas is the electricity's cost
    assert _other_output(plant, PARSED, owned - {("Link", "chp")}) == other | {
        ("Generator", "supply")
    }
    # Its own use as an hourly series, the single value left at its default of 1.
    plant.links.loc["electrolyser", ["bus2", "efficiency2"]] = ["el", 1.0]
    assert ("Link", "electrolyser") not in _other_output(plant, PARSED, owned)
    plant.links_t["efficiency2"] = pd.DataFrame(
        {"electrolyser": [0.0, -0.02]}, index=plant.snapshots
    )
    assert _other_output(plant, PARSED, owned) == other


def test_equipment_that_only_stores_electricity_makes_no_other_product(
    plant, monkeypatch
):
    """An electrolyser, a tank and a fuel cell count as product equipment only where hydrogen
    leaves: a demand, a sale, a store left fuller than it began."""
    import services.results.finance_case as F

    monkeypatch.setattr(F._lp, "site_generating_links", lambda *a: [])
    plant.add("Bus", ["h2", "h2_lp"], carrier="H2")
    plant.add("Link", "electrolyser", bus0="el", bus1="h2_lp")
    plant.add("Link", "compressor", bus0="h2_lp", bus1="h2", bus2="el", efficiency2=-0.05)
    plant.add("Store", "tank", bus="h2", e_nom=10.0, e_cyclic=True)
    chain = {("Link", "electrolyser"), ("Link", "compressor"), ("Store", "tank")}
    assert _other_output(plant, PARSED, chain) == chain  # it goes nowhere yet
    plant.add("Link", "fuel_cell", bus0="h2", bus1="el", efficiency=0.5)
    assert _other_output(plant, PARSED, chain | {("Link", "fuel_cell")}) == set()
    # A demand of nothing takes nothing; a real one does, also behind another Link.
    plant.add("Bus", "station", carrier="H2")
    plant.add("Link", "pipe", bus0="h2", bus1="station")
    plant.add("Load", "trucks", bus="station", p_set=0.0)
    assert _other_output(plant, PARSED, chain) == set()
    plant.loads.loc["trucks", "p_set"] = 0.2
    assert _other_output(plant, PARSED, chain) == chain
    plant.loads.loc["trucks", "p_set"] = 0.0
    # A sale: a Generator that can run negative, by its single value, its series or its sign.
    plant.add("Generator", "sale", bus="station", p_nom=1.0)
    assert _other_output(plant, PARSED, chain) == set()
    for col, value, back in (("p_min_pu", -1.0, 0.0), ("sign", -1.0, 1.0)):
        plant.generators.loc["sale", col] = value
        assert _other_output(plant, PARSED, chain) == chain
        plant.generators.loc["sale", col] = back
    plant.generators_t["p_min_pu"] = pd.DataFrame({"sale": [0.0, -1.0]}, index=plant.snapshots)
    assert _other_output(plant, PARSED, chain) == chain
    plant.generators_t["p_min_pu"] = pd.DataFrame(index=plant.snapshots)
    # A store that ends fuller than it began keeps product; a cyclic one cannot.
    plant.stores_t["e"] = pd.DataFrame({"tank": [1.0, 4.0]}, index=plant.snapshots)
    assert _other_output(plant, PARSED, chain) == set()
    plant.stores.loc["tank", "e_cyclic"] = False
    assert _other_output(plant, PARSED, chain) == chain
    plant.stores.loc["tank", "e_initial"] = 4.0
    assert _other_output(plant, PARSED, chain) == set()


def test_a_two_way_link_returns_the_product_as_electricity(plant, monkeypatch):
    import services.results.finance_case as F

    monkeypatch.setattr(F._lp, "site_generating_links", lambda *a: [])
    plant.add("Bus", "h2", carrier="H2")
    plant.add("Link", "reversible", bus0="el", bus1="h2", p_min_pu=-1.0)
    plant.add("Store", "tank", bus="h2", e_cyclic=True)
    assert _other_output(plant, PARSED, {("Link", "reversible"), ("Store", "tank")}) == set()


def test_product_equipment_is_what_the_case_buys_or_runs_more():
    def net(old, new):
        n = pypsa.Network(snapshots=range(2))
        n.links_t.p0 = pd.DataFrame(
            {"old": [old, old], "new": [new, new], "chp": [9.0, 9.0]}, index=n.snapshots
        )
        return n

    def asset(name, cost, component="Link"):
        return SimpleNamespace(name=name, component=component, overnight_cost=cost)

    other = {("Link", "old"), ("Link", "new"), ("Store", "tank")}
    site = SimpleNamespace(network=net(10.0, 0.0))
    free = [asset("old", 0.0), asset("chp", 5.0)]
    assert _product_equipment(net(10.0, 0.0), site, other, free) == ()
    assert _product_equipment(net(10.05, 0.0), site, other, free) == ()  # solver noise
    assert (
        _product_equipment(net(4.0, 6.0), site, other, free) == ()
    )  # the same work, moved
    assert _product_equipment(net(12.0, 0.0), site, other, free) == ("old",)
    assert _product_equipment(net(10.0, 0.0), None, other, free) == ("old",)
    assert _product_equipment(
        net(10.0, 0.0), site, other, [*free, asset("tank", 3.0, "Store")]
    ) == ("tank",)
    # A solver's residue of a size is not a built unit.
    tiny = net(10.0, 0.0)
    tiny.add("Bus", "h2")
    tiny.add("Store", "tank", bus="h2", e_nom_extendable=True)
    for size, named in ((1e-4, ()), (5.0, ("tank",))):
        tiny.stores.loc["tank", "e_nom_opt"] = size
        assert (
            _product_equipment(tiny, site, other, [asset("tank", 0.001, "Store")])
            == named
        )


def test_the_share_of_a_units_capacity_that_is_new(plant):
    from services.results.baseline import BaselinePlan

    plant.generators.loc["pv", ["p_nom", "p_nom_extendable", "p_nom_opt"]] = [
        2.0,
        True,
        8.0,
    ]
    plan = BaselinePlan(
        removed=(("Generator", "pv", 2.0), ("Generator", "supply", 0.0)),
        kept=(("Generator", "mine"),),
        flags=(),
        fixed=(("Generator", "pv", 2.0),),
    )
    assert _new_capacity_share(plant, SimpleNamespace(plan=plan)) == {
        "pv": 0.75,
        "supply": 1.0,
        "mine": 0.0,
    }
    assert _new_capacity_share(plant, None) == {}
    plant.generators.loc["pv", "p_nom_opt"] = 1e-4  # a solver's residue, not a new unit
    plan = dataclasses.replace(plan, removed=(("Generator", "pv", 0.0),), fixed=())
    assert _new_capacity_share(plant, SimpleNamespace(plan=plan))["pv"] == 0.0


@pytest.mark.live_solve
def test_a_built_case_carries_the_comparison_sites_electricity(reset_backend):
    """The wiring, on a site solved twice: 5 MW PV grown to 8 MW, and a new electrolyser."""
    from services.results import baseline as B
    from tests.test_finance_baseline import _baseline_case, _site
    from tests.test_value_flow_reconciliation import _solve

    B.clear_cache()
    n, com = _site()
    site_bus = n.generators.at["pv", "bus"]
    n.generators.loc[
        "pv", ["p_nom_extendable", "p_nom_min", "p_nom_max", "overnight_cost"]
    ] = [True, 8.0, 8.0, 500_000.0]
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "h2_demand", bus="h2", p_set=0.1)
    n.add("Generator", "h2_bought", bus="h2", p_nom=1.0, marginal_cost=500.0)
    n.add("Link", "electrolyser", bus0=site_bus, bus1="h2", p_nom=1.0, efficiency=0.7, build_year=2030)
    n.links.loc["electrolyser", ["overnight_cost", "discount_rate"]] = [1e6, 0.07]
    com["value_flows"]["asset_owners"].append(
        {"asset_id": "electrolyser", "component": "Link", "owner": "site"}
    )
    n, cfg = _solve(n, com)
    case, base = _baseline_case(n, cfg)
    w = n.snapshot_weightings.objective * 8760 / 168  # the solved week, as a year
    here = float((w * n.generators_t.p["pv"]).sum())
    there = float((w * base.network.generators_t.p["pv"]).sum())
    assert 0.0 < there < here
    assert [t.electricity_mwh["pv"] for t in case.templates] == [pytest.approx(here)]
    assert [t.electricity_mwh["pv"] for t in case.counterfactual] == [
        pytest.approx(there)
    ]
    assert case.new_capacity_share["pv"] == pytest.approx(3.0 / 8.0)
    assert case.product_equipment == ("electrolyser",)
