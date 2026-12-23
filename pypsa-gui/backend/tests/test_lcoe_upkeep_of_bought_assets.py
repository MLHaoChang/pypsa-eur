# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The LCOE carries the upkeep of what the project buys, also where the comparison site books the same line."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import copy
import dataclasses
from datetime import date

import numpy as np
import pytest

from models.finance import Incentive
from services.finance.engine import _asset_costs, run_case
from services.finance.packs.base import load_pack
from services.results import baseline as B
from services.results.finance_case import network_rules
from tests.test_finance_baseline import _baseline_case, _case, _fin, _site
from tests.test_finance_case_adapter import OWNED, _edge7
from tests.test_value_flow_reconciliation import _commercial, _solve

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


def _result(upkeep, start=0.0, final=4.0, battery=True):
    """PV forced to `final` MW with an `upkeep` per MW and year; `battery`: an existing one stays on the site."""
    if battery:
        n, com = _site()
    else:
        n, com = _edge7(), _commercial(OWNED, contracts=[])
        com.pop("connection")
        n.storage_units["p_nom_extendable"] = False
        n.storage_units[["overnight_cost", "discount_rate"]] = [1_000.0, 0.07]
    pv = n.generators.loc
    pv["pv", ["p_nom_extendable", "p_nom", "p_nom_min", "p_nom_max"]] = [
        True,
        start,
        final,
        final,
    ]
    pv["pv", ["overnight_cost", "discount_rate", "lifetime"]] = [500_000.0, 0.07, 25.0]
    pv["pv", "carrier"] = "solar"
    pv["pv", "fom_cost"] = upkeep
    n, cfg = _solve(n, com)
    fin = _us_fin("pv", "bess")
    case = _baseline_case(n, cfg, fin)[0] if battery else _case(n, cfg, fin)
    return run_case(case, US)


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


@pytest.mark.live_solve
def test_only_the_upkeep_the_investment_adds_and_no_shared_bill_is_a_cost(
    reset_backend,
):
    r = _result(10_000.0, start=5.0, final=9.0)
    own = _asset_costs(r.op, r.case, r.op_counterfactual)
    added = -(r.op.lines[FOM] - r.op_counterfactual.lines[FOM])
    assert added[1] == pytest.approx(40_000.0)
    # The bill and the grid supply are on both sides too and stay netted as savings.
    assert r.op.lines["asset:opex:Generator:grid_supply"][1] < 0.0
    assert own == pytest.approx(added, abs=1e-6)
    # An existing battery that runs more than on today's site is no cost of the investment; a bought one is.
    bess = "asset:opex:StorageUnit:bess"
    r.op_counterfactual.lines[bess] = 0.5 * r.op.lines[bess]
    assert _asset_costs(r.op, r.case, r.op_counterfactual) == pytest.approx(own)
    assets = tuple(
        dataclasses.replace(a, overnight_cost=None, parts=()) for a in r.case.assets
    )
    all_bought = dataclasses.replace(r.case, assets=assets)
    more = _asset_costs(r.op, all_bought, r.op_counterfactual) - own
    assert more == pytest.approx(-0.5 * r.op.lines[bess])


def _hand(sets, bought=(), flags=(), stream="opex", others=()):
    """A hand case: 100 a year from sales, and per set its running cost (`stream` "fom": its upkeep) with and
    without the investment; the sets in `others` belong to someone else."""
    from services.finance.case import AssetFinance, Template, TemplateLine
    from tests.test_finance_engine import LAYER, _case

    def line(name, amount):
        return TemplateLine(
            f"asset:{stream}:Generator:{name}",
            "fom" if stream == "fom" else "vom",
            -amount,
            "opex",
            source="asset",
            source_id=f"{stream}:Generator:{name}",
        )

    sale = TemplateLine("sale", "ppa_settlement", 100.0, "opex")
    cf = tuple(line(name, before) for name, (_after, before) in sets.items())
    case = _case(
        lines=(sale, *(line(name, after) for name, (after, _before) in sets.items())),
        cf=(Template(first_year=2031, lines=cf),),
    )
    old = tuple(
        AssetFinance(s, "Generator", 50.0 if s in bought else 0.0, 40.0)
        for s in sets
        if s not in others
    )
    case = dataclasses.replace(case, assets=(*case.assets, *old), flags=tuple(flags))
    return run_case(case, layers=LAYER)


def test_two_equal_existing_sets_that_swap_hours_leave_the_lcoe_unchanged():
    # Today both sets cost 30; with the investment 10 in all, shared in any way.
    lcoe = [
        _hand({"set_1": (a, 30.0), "set_2": (10.0 - a, 30.0)}).metrics[
            "lcoe_nominal_per_mwh"
        ]
        for a in (5.0, 10.0, 0.0)
    ]
    more = [
        _hand({"set_1": (a, 10.0), "set_2": (40.0 - a, 30.0)}).metrics[
            "lcoe_nominal_per_mwh"
        ]
        for a in (10.0, 30.0, 40.0)
    ]
    assert lcoe[0] is not None and more[0] is not None
    assert lcoe == pytest.approx([lcoe[0]] * 3, rel=1e-12)
    assert more == pytest.approx([more[0]] * 3, rel=1e-12)


def _own_costs(*args, **kw):
    """The investment's own cost in the second year of operation, as the LCOE reads it (before its tax)."""
    r = _hand(*args, **kw)
    return _asset_costs(r.op, r.case, r.op_counterfactual)[2]


def test_added_upkeep_counts_also_where_the_asset_grows_at_a_price_of_0():
    same = _own_costs({"set_1": (10.0, 10.0)}, stream="fom")
    assert _own_costs({"set_1": (30.0, 10.0)}, stream="fom") - same == pytest.approx(20)
    # As a running cost of an asset that was not bought it is left out.
    assert _own_costs({"set_1": (30.0, 10.0)}) == pytest.approx(same)


def test_upkeep_that_falls_does_not_lower_the_cost():
    same = _own_costs({"set_1": (10.0, 10.0)}, stream="fom")
    assert _own_costs({"set_1": (4.0, 10.0)}, stream="fom") == pytest.approx(same)


@pytest.mark.parametrize("stream", ["fom", "opex"])
def test_a_cost_of_an_asset_that_is_not_the_case_s_own_does_not_count(stream):
    kw = dict(stream=stream, bought=["set_1", "set_2"])
    sets = {"set_1": (10.0, 10.0), "set_2": (30.0, 10.0)}
    alone = _own_costs({"set_1": (10.0, 10.0)}, **kw)
    assert _own_costs(sets, **kw) == pytest.approx(alone + 20.0)
    assert _own_costs(sets, **kw, others=["set_2"]) == pytest.approx(alone)


def test_the_note_is_only_for_a_running_cost_not_for_upkeep_which_counts():
    grows = ["baseline_free_capacity:set_1"]
    r = _hand({"set_1": (30.0, 10.0)}, flags=grows, stream="fom")
    assert "lcoe_leaves_out_running_cost:set_1" not in r.flags


def test_the_case_says_when_the_lcoe_leaves_out_a_running_cost():
    grows = ["baseline_free_capacity:set_1"]
    said = "lcoe_leaves_out_running_cost:set_1"
    assert said in _hand({"set_1": (30.0, 10.0)}, flags=grows).flags
    assert said not in _hand({"set_1": (10.0, 10.0)}, flags=grows).flags
    assert said not in _hand({"set_1": (30.0, 10.0)}).flags
    assert (
        _hand({"set_1": (30.0, 10.0)}, bought=["set_1"]).metrics["lcoe_nominal_per_mwh"]
        > _hand({"set_1": (30.0, 10.0)}).metrics["lcoe_nominal_per_mwh"]
    )


def _shared(flags):
    """The amounts the note about shared running cost names."""
    said = [f.split(":") for f in flags]
    return [float(f[1]) for f in said if f[0] == "lcoe_leaves_out_shared_running_cost"]


@pytest.mark.parametrize(
    "sets, bought, said",
    [
        ({"set_1": (30.0, 10.0)}, [], [20.0]),
        ({"set_1": (30.0, 10.0), "set_2": (10.0, 30.0)}, [], []),  # swap hours
        ({"set_1": (30.0, 10.0), "set_2": (20.0, 30.0)}, [], [10.0]),
        ({"set_1": (30.0, 10.0)}, ["set_1"], []),  # it counts
        ({"set_1": (10.0, 30.0)}, [], []),
    ],
)
def test_the_case_says_when_what_it_did_not_buy_costs_more_to_run(sets, bought, said):
    assert _shared(_hand(sets, bought=bought).flags) == pytest.approx(said, abs=0.5)
    assert not _shared(_hand(sets, bought=bought, stream="fom").flags)
    # An asset that grows at a price of 0 has a note of its own.
    grows = [f"baseline_free_capacity:{s}" for s in sets]
    assert not _shared(_hand(sets, bought=bought, flags=grows).flags)


@pytest.mark.live_solve
def test_a_bought_gas_set_that_shares_its_fuel_with_an_old_one_says_what_is_left_out(
    reset_backend,
):
    n, com = _site()
    n.add("Carrier", "gas")
    n.add("Bus", "gas_bus", carrier="gas")
    site = n.generators.at["pv", "bus"]
    n.add("Generator", "gas", bus="gas_bus", carrier="gas", p_nom=100, marginal_cost=10)
    for name, mw, price in (("old_set", 0.5, 0.0), ("new_set", 2.0, 8e5)):
        n.add("Link", name, bus0="gas_bus", bus1=site, p_nom=mw, efficiency=0.4)
        n.links.loc[name, ["overnight_cost", "lifetime"]] = [price, 25.0]
        n.links.loc[name, "discount_rate"] = 0.07
    n.generators.loc["gas", ["overnight_cost", "discount_rate", "build_year"]] = [
        0.0,
        0.07,
        2030,
    ]
    n.links.loc[["old_set", "new_set"], "build_year"] = 2030
    com = copy.deepcopy(com)
    com["value_flows"]["asset_owners"] += [
        {"asset_id": a, "component": c, "owner": "site"}
        for a, c in (("gas", "Generator"), ("old_set", "Link"), ("new_set", "Link"))
    ]
    n, cfg = _solve(n, com)
    fin = _us_fin(
        *("pv", "bess", "gas", "old_set", "new_set"),
        degradation_by_asset={"pv": 0.0, "gas": 0.0},
    )
    r = run_case(_baseline_case(n, cfg, fin)[0], US)
    fuel = "asset:opex:Generator:gas"
    # 0.5 MW of gas before and 2.5 MW now, 8,760 hours, 10 per MWh. The grid supply falls by more: it is the bill.
    assert r.op_counterfactual.lines[fuel][1] == pytest.approx(-43_800.0, rel=1e-6)
    assert r.op.lines[fuel][1] == pytest.approx(-219_000.0, rel=1e-6)
    # 175,200 more a year, rising 2 % a year over 15 years
    mean = 175_200.0 * sum(1.02**k for k in range(15)) / 15
    assert _shared(r.flags) == [pytest.approx(mean, abs=1.0)]


def test_an_entered_overnight_cost_takes_the_note_away():
    """What the note advises: only an asset that grows at an overnight cost of 0 carries its mark."""
    import pypsa

    from services.results.baseline import plan_baseline

    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("Generator", "set_1", bus="b", p_nom=5.0, p_nom_extendable=True)
    n.generators["p_nom_opt"] = 9.0
    marks = {}
    for cost in (0.0, 800.0):
        n.generators.loc["set_1", "overnight_cost"] = cost
        marks[cost] = plan_baseline(n, [("Generator", "set_1")]).flags
    assert marks == {0.0: ("baseline_free_capacity:set_1",), 800.0: ()}


@pytest.mark.live_solve
def test_a_case_without_a_comparison_site_does_not_move(reset_backend):
    r = _result(10_000.0, battery=False)
    assert r.metrics["lcoe_nominal_per_mwh"] is not None
    with_cf = _asset_costs(r.op, r.case, r.op_counterfactual)
    assert np.array_equal(with_cf, _asset_costs(r.op, r.case))


@pytest.mark.parametrize(
    "asset, touched",
    [
        ({"p_nom_extendable": True, "fom_cost": 9.0}, True),
        ({"overnight_cost": 5e5, "marginal_cost": 2.0}, True),
        ({"p_nom_extendable": True, "stand_by_cost": 40.0}, True),
        ({"p_nom_extendable": True, "start_up_cost": 40.0}, True),
        ({"p_nom_extendable": True, "om_cost_per_run_hour": 40.0}, True),
        ({"overnight_cost": 0.0, "fom_cost": 9.0}, False),
        ({"overnight_cost": 0.0, "stand_by_cost": 40.0}, False),
        ({"p_nom_extendable": True}, False),
    ],
)
def test_a_stored_case_reads_out_of_date_where_a_bought_asset_has_a_running_cost(
    asset, touched
):
    from services.finance.investment_case_runner import assumptions_digest

    n = _edge7()
    n.generators[["p_nom_extendable", "marginal_cost", "fom_cost"]] = [False, 0.0, 0.0]
    n.generators["overnight_cost"] = 0.0
    for df in (n.links, n.storage_units):
        df["p_nom_extendable"] = False
        df["overnight_cost"] = 0.0
    for col, value in asset.items():
        n.generators.loc["pv", col] = value
    rules = network_rules(n)
    assert rules == ({"lcoe_upkeep": 1} if touched else {})
    base = dict(finance=None, commercial=None, dispatch="d", packs={})
    before, after = (
        assumptions_digest(**base),
        assumptions_digest(**base, network_rules=rules),
    )
    assert (before[0] != after[0]) is touched
    assert after[1].get("case_rules") == (rules or None)


def test_the_mark_reads_every_cost_pypsa_gives_an_asset():
    """All cost inputs but the purchase itself; a new one in PyPSA fails here."""
    import pypsa

    from services.results.baseline import _FRAMES
    from services.results.finance_case import _RUNNING_COST_COLS

    n = pypsa.Network()
    costs = {a for c in _FRAMES for a in n.components[c].defaults.index if "cost" in a}
    assert costs - {"capital_cost", "overnight_cost"} == set(_RUNNING_COST_COLS)


@pytest.mark.parametrize(
    "col", ["stand_by_cost", "marginal_cost", "marginal_cost_quadratic"]
)
def test_a_running_cost_given_as_a_time_series_marks_the_case(col):
    import pypsa

    n = pypsa.Network(snapshots=range(3))
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", p_nom_extendable=True)
    assert network_rules(n) == {}
    n.generators_t[col]["g"] = [1.0, 2.0, 3.0]
    assert network_rules(n) == {"lcoe_upkeep": 1}


def test_a_network_that_cannot_be_read_is_version_0():
    assert network_rules(None) == {"lcoe_upkeep": 0}


def test_a_case_stored_before_the_rule_reads_out_of_date_in_the_app(
    client, install_network, session_ctx, monkeypatch
):
    """Through the route: a report without `case_rules`, then PV that the project buys and maintains."""
    from tests import test_investment_case_routes as T

    T._fake_build(monkeypatch)
    n = T._solved(install_network)
    n.generators["overnight_cost"] = 0.0
    assert network_rules(n) == {}
    assert T._put_fin(client, T._s2_inputs()).status_code == 200
    assert client.post(T.STUDY_URL, json={}).status_code == 200
    assert T._poll(client)["report"]["stale"] is False
    n.generators.loc["solar", ["overnight_cost", "fom_cost"]] = [5e5, 9.0]
    rep = client.get(T.STUDY_URL).json()["report"]
    assert rep["stale"] is True and rep["changed"] == ["case_rules"]
