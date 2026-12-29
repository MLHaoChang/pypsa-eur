# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The LCOE of solved cases against hand figures: the upkeep of what the project buys, bought fuel, and MWh of
electricity alone. The rules themselves are tested in `test_finance_added_energy.py`."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import copy
import dataclasses
from datetime import date

import pytest

from models.finance import Incentive
from services.finance.added_energy import not_established_words
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
from services.results import baseline as B
from tests.test_finance_baseline import _baseline_case, _case, _fin, _site
from tests.test_finance_case_adapter import COD, _edge7
from tests.test_finance_engine import LAYER
from tests.test_value_flow_reconciliation import (
    DEMAND,
    FEED_IN,
    TOU,
    VF,
    _commercial,
    _solve,
)

US = load_pack("us_federal", as_of=date(2026, 1, 1))
FOM = "asset:fom:Generator:pv"


@pytest.fixture(autouse=True)
def _fresh_cache():
    B.clear_cache()
    yield
    B.clear_cache()


def _us_fin(*assets, **over):
    return _fin(
        annualise=True,
        currency="USD",
        construction_start=date(2026, 7, 1),
        acquisition_date=date(2026, 7, 1),
        depreciation_class_by_asset=dict.fromkeys(assets, "macrs_5"),
        state_rate=0.0,
        incentives=[Incentive(kind="ptc", rate=30.0, feoc_flag=False)],
        **over,
    )


def _result(upkeep):
    """4 MW of PV with an `upkeep` per MW and year beside a battery that is on the site already."""
    n, com = _site()
    pv = n.generators.loc
    sizes = ["p_nom_extendable", "p_nom", "p_nom_min", "p_nom_max"]
    pv["pv", sizes] = [True, 0.0, 4.0, 4.0]
    pv["pv", ["overnight_cost", "discount_rate", "lifetime"]] = [500_000.0, 0.07, 25.0]
    pv["pv", ["carrier", "fom_cost"]] = ["solar", upkeep]
    n, cfg = _solve(n, com)
    return run_case(_baseline_case(n, cfg, _us_fin("pv", "bess"))[0], US)


@pytest.mark.live_solve
def test_a_bought_asset_s_upkeep_raises_the_lcoe_by_its_after_tax_cost(reset_backend):
    free, kept = _result(0.0), _result(10_000.0)
    assert FOM in {ln.key for t in kept.case.counterfactual for ln in t.lines}
    # By hand: 40,000 a year from 2030 rising 2 % a year, less 21 % tax, over the energy, both at 10 %.
    first = kept.op.energy_mwh["pv"][1]
    cost = energy = 0.0
    for k in range(15):
        d = 1.10 ** (k + 1)
        cost += 40_000.0 * 1.02**k * (1 - 0.21) / d
        energy += first * 0.995**k / d
    rise = kept.metrics["lcoe_nominal_per_mwh"] - free.metrics["lcoe_nominal_per_mwh"]
    assert rise == pytest.approx(cost / energy, rel=1e-6)
    assert rise == pytest.approx(4.8637, abs=1e-3)
    # The money itself is as before: only the upkeep is paid.
    fall = free.metrics["project_pre_tax_npv"] - kept.metrics["project_pre_tax_npv"]
    paid = sum(40_000.0 * 1.02**k / 1.07 ** (k + 1) for k in range(15))
    assert fall == pytest.approx(paid, abs=1.0)


BOUGHT = {"lifetime": 25.0, "discount_rate": 0.07}


def _own_site(build):
    """The case of 30 MW of PV that the site buys, and of what `build` adds; it returns the owner's (name, class)."""
    n = _edge7()
    n.remove("Load", "site_load")
    n.remove("StorageUnit", "bess")
    n.generators.loc["pv", "p_nom_extendable"] = False
    n.generators.loc["pv", ["p_nom", "overnight_cost"]] = [30.0, 700_000.0]
    n.generators.loc["pv", "lifetime"] = 25.0
    owned = [("pv", "Generator"), *build(n)]
    owners = [{"asset_id": a, "component": c, "owner": "site"} for a, c in owned]
    com = _commercial({**copy.deepcopy(VF), "asset_owners": owners}, contracts=[])
    com.pop("connection")
    com["import_tariff"]["items"] = [TOU, DEMAND, FEED_IN]
    n, cfg = _solve(n, com)
    names = [a for a, _ in owned]
    fin = _fin(
        annualise=True,
        cod_by_asset=dict.fromkeys(names, COD),
        degradation_by_asset=dict.fromkeys(names, 0.0),
    )
    return run_case(_case(n, cfg, fin), layers=LAYER)


def _gensets(how):
    """8 MW of sets at 500,000 EUR/MW and 15 EUR/MWh: as generators, or as a link that burns gas bought at 7.5."""

    def build(n):
        n.add("Load", "use", bus="site", p_set=20.0)
        if how == "generator":
            n.add("Generator", "set", bus="site", carrier="genset", p_nom=8.0, **BOUGHT)
            n.generators.loc["set", ["marginal_cost", "overnight_cost"]] = [15.0, 5e5]
            return [("set", "Generator")]
        n.add("Bus", ["gas", "tank"], carrier="gas")
        n.add("Generator", "supply", bus="gas", carrier="gas", p_nom=16.0, **BOUGHT)
        n.generators.loc["supply", ["marginal_cost", "overnight_cost"]] = [7.5, 0.0]
        owned = [("supply", "Generator"), ("set", "Link")]
        fuel = "gas"
        if how == "gas through a pipe":
            n.add("Link", "pipe", bus0="gas", bus1="tank", p_nom=1e3, **BOUGHT)
            n.links.loc["pipe", "overnight_cost"] = 0.0
            owned.append(("pipe", "Link"))
            fuel = "tank"
        n.add("Link", "set", bus0=fuel, bus1="site", p_nom=16.0, **BOUGHT)
        n.links.loc["set", ["carrier", "efficiency"]] = ["genset", 0.5]
        n.links.loc["set", "overnight_cost"] = 2.5e5
        return owned

    return build


@pytest.mark.live_solve
def test_a_set_that_burns_bought_gas_costs_what_the_same_generator_does(reset_backend):
    """The gas made at the supply counted as electricity too, which halved the figure and more."""
    keys = ("lcoe_nominal_per_mwh", "lcoe_real_per_mwh", "project_post_tax_npv")
    want, *others = (
        [_own_site(_gensets(how)).metrics[k] for k in keys]
        for how in ("generator", "gas", "gas through a pipe")
    )
    # 25 million EUR in 2030 money is paid in 2029, so 1/1.02 of it (E5-24). By hand: 80.963 less the
    # saving after its write-off at 25 % tax, over 125,803 MWh a year, all at 10 %.
    share = [0.05, *[0.1] * 9, 0.05]
    shield = 0.25 * sum(d / 1.10 ** (k + 1) for k, d in enumerate(share))
    energy = sum(125_803.09 / 1.10 ** (k + 1) for k in range(15))
    less = 25e6 * (1 - 1 / 1.02) * (1 - shield) / energy
    assert want[0] == pytest.approx(80.963 - less, abs=1e-3)
    assert want[0] == pytest.approx(80.526, abs=1e-3)
    for found in others:
        assert found == pytest.approx(want, rel=1e-9)


@pytest.mark.live_solve
def test_tonnes_kilograms_and_heat_are_no_electricity(reset_backend):
    """A supply that costs nothing leaves the LCOE the PV's own, whatever its bus counts."""
    want = _own_site(lambda n: []).metrics["lcoe_nominal_per_mwh"]
    assert want is not None
    for carrier, unit in (("ore", ""), ("H2", "kg"), ("heat", "MWh"), ("AC", "t")):

        def supply(n):
            n.add("Bus", "mined", carrier=carrier)
            n.buses["unit"] = ""
            n.buses.loc["mined", "unit"] = unit
            n.add("Generator", "supply", bus="mined", p_nom=500.0, **BOUGHT)
            n.generators.loc["supply", "overnight_cost"] = 0.0
            n.add("Load", "use", bus="mined", p_set=400.0)
            return [("supply", "Generator")]

        found = _own_site(supply).metrics["lcoe_nominal_per_mwh"]
        assert found == pytest.approx(want, rel=1e-9), carrier


@pytest.mark.parametrize("equipment", [(), ("boiler",)])
def test_a_case_that_makes_no_electricity_says_why_it_has_no_lcoe(equipment):
    """Without a comparison site the figure was empty and gave no reason."""
    from tests.test_finance_engine import _case as hand_case

    case = hand_case()
    no_power = [
        dataclasses.replace(t, energy_mwh={}, electricity_mwh={})
        for t in case.templates
    ]
    case = dataclasses.replace(
        case, templates=tuple(no_power), product_equipment=equipment
    )
    r = run_case(case, layers=LAYER)
    assert r.metrics["lcoe_nominal_per_mwh"] is None
    assert r.metrics["project_post_tax_npv"] is not None
    assert not_established_words(r.flags) == (
        "part of the investment makes something other than electricity (“boiler”), so its cost can't be put on the "
        "electricity alone. Use the cost per kg or tonne of the product, where the app shows one, or NPV and IRR"
        if equipment
        else "nothing in this investment case makes electricity. Use NPV and IRR instead"
    )
