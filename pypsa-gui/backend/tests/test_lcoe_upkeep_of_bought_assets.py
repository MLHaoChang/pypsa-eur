# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The LCOE carries the upkeep of what the project buys, also where the comparison site books the same line."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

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
    fin = _fin(
        annualise=True,
        currency="USD",
        construction_start=date(2026, 7, 1),
        acquisition_date=date(2026, 7, 1),
        depreciation_class_by_asset={"pv": "macrs_5", "bess": "macrs_5"},
        state_rate=0.0,
        incentives=[Incentive(kind="ptc", rate=30.0, feoc_flag=False)],
    )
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
        ({"overnight_cost": 0.0, "fom_cost": 9.0}, False),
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


def test_a_network_that_cannot_be_read_is_version_0():
    assert network_rules(None) == {"lcoe_upkeep": 0}
