# SPDX-License-Identifier: MIT
"""A contract's length counts from its own plant's first year (E5-20), by hand."""

from __future__ import annotations

import copy
import dataclasses
from datetime import date

import numpy as np
import pytest

from models.commercial import CommercialConfig
from models.finance import FinanceInputs
from services.finance.case import (
    AssetFinance,
    FinanceCase,
    FinanceRefused,
    Template,
    TemplateLine,
)
from services.finance.cashflow import build_operating
from services.finance.timeline import build_timeline

YEARS = 18  # the case runs 2027 to 2044


def _op(*lines, plant_from=2035):
    fin = FinanceInputs(
        currency="EUR",
        financial_close=date(2026, 1, 1),
        cod_by_asset={"a": date(2027, 1, 1)},
        capex_phasing=[1.0],
        contingency_share=0.0,
        analysis_years=YEARS,
        escalation={"opex": 0.0, "ppa": 0.0, "capex": 0.0},
        degradation_by_asset={},
        tax_losses="offset_other_income",
        financing_fee_tax="not_deducted",
        wacc_nominal=0.07,
        cost_of_equity=0.09,
        inflation=0.02,
    )
    empty = tuple(dataclasses.replace(ln, amount=0.0) for ln in lines)
    case = FinanceCase(
        inputs=fin,
        owner="o",
        base_year=2027,
        cod=date(2027, 1, 1),
        templates=(Template(2027, empty, {}), Template(plant_from, tuple(lines), {})),
        assets=(AssetFinance("a", "Generator", 1.0, 40.0),),
    )
    op = build_operating(case, build_timeline(case))
    paid = [int(y) for y, v in zip(op.tl.years, op.lines[lines[0].key]) if v]
    return paid, [f for f in op.flags if f.startswith("contract_")]


def _line(tenor, start=None, key="contract:c:lease", cid="c"):
    return TemplateLine(
        key,
        "lease",
        1_000_000.0,
        "contract",
        indexation=0.0,
        contract_id=cid,
        tenor_years=tenor,
        start_year=start,
        money_year=2027,
    )


@pytest.mark.parametrize(
    "tenor, start, years, flags",
    [
        # The finding's table: plant from 2035.
        (
            5,
            2035,
            range(2035, 2040),
            ["contract_ends:c:2039"],
        ),
        (10, 2035, range(2035, 2045), []),
        # Typed before the plant: the years in between are used up.
        (
            10,
            2030,
            range(2035, 2040),
            ["contract_ends:c:2039"],
        ),
        # Typed before the case, and over before the plant.
        (15, 2024, range(2035, 2039), ["contract_ends:c:2038"]),
        (5, 2027, [], ["contract_never_paid:c"]),
        (5, 2050, [], ["contract_never_paid:c"]),
        # Longer than the case.
        (
            20,
            2035,
            range(2035, 2045),
            ["contract_cut_by_horizon:c:2044"],
        ),
        # Counted from the case, as every contract was.
        (10, None, [2035, 2036], ["contract_ends:c:2036"]),
    ],
)
def test_a_contract_pays_from_its_first_year_for_its_length(tenor, start, years, flags):
    # The case names the first and the last paid year of every contract that is paid.
    paid = [f"contract_paid:c:{years[0]}:{years[-1]}"] if years else []
    assert _op(_line(tenor, start)) == (list(years), paid + flags)


def test_a_contract_of_several_lines_is_one_contract():
    fee = _line(12, 2035, key="contract:c:fee")
    assert _op(_line(5, 2035), fee)[1] == [
        "contract_paid:c:2035:2044",
        "contract_cut_by_horizon:c:2044",
    ]


# ── whose first year ────────────────────────────────────────────────────────


def _network(**sizes):
    import pypsa

    n = pypsa.Network()
    n.add("Bus", "b")
    for name, (year, built) in sizes.items():
        n.add("Generator", name, bus="b", p_nom_extendable=True, build_year=year)
        n.generators.loc[name, "p_nom_opt"] = built
    return n


def _first(n, dates, *assets, **terms):
    from services.results.finance_case import _contract_first_years

    lease = {
        "type": "lease",
        "id": "c",
        "lessor": "x",
        "lessee": "y",
        "annual_payment": 1.0,
        "tenor_years": 10,
        "asset_ids": list(assets),
        **terms,
    }
    cfg = CommercialConfig.model_validate({"poc_link": "in", "contracts": [lease]})
    years, flags = _contract_first_years(n, cfg, dates, 2027)
    return years["c"], flags


def test_the_first_year_is_that_of_the_first_plant_really_built():
    n = _network(old=(0, 5.0), s27=(2027, 0.0), s30=(2030, 20.0), s35=(2035, 40.0))
    own = {"s35": date(2035, 1, 1), "s30": date(2030, 1, 1)}
    assert _first(n, own, "s35") == (2035, [])
    assert _first(n, own, "s27", "s35") == (2035, [])  # nothing built in 2027
    assert _first(n, own, "s30", "s35") == (2030, [])  # the earlier of two stages
    assert _first(n, {}, "s35") == (2035, [])  # leased: not the owner's investment
    assert _first(n, own, "old", "s35") == (2027, [])  # plant that already stands
    assert _first(n, own, "s27") == (2027, [])  # no plant at all: with the case
    # The owner's own date counts before the network's build year.
    assert _first(n, {"s35": date(2036, 1, 1)}, "s35") == (2036, [])


def test_a_switched_off_stage_starts_no_contract():
    """Its size stays from an earlier run, but it is in no run (issue 29 of the grid audit)."""
    n = _network(s30=(2030, 20.0), s35=(2035, 40.0))
    n.generators.loc["s30", "active"] = False
    assert _first(n, {"s35": date(2035, 1, 1)}, "s30", "s35") == (2035, [])


def test_a_typed_start_year_counts_and_says_how_many_years_it_loses():
    n = _network(s35=(2035, 40.0))
    own = {"s35": date(2035, 1, 1)}
    assert _first(n, own, "s35", start_year=2030) == (
        2030,
        ["contract_years_before_plant:c:5"],
    )
    assert _first(n, own, "s35", start_year=2037) == (2037, [])


def test_plant_that_stood_before_the_contract_uses_up_none_of_its_years():
    """Case from 2027, plant of 2020 or with no build year: it ran in the contract's years before the case."""
    n = _network(old=(0, 5.0), s20=(2020, 5.0), s25=(2025, 5.0), s35=(2035, 0.0))
    for assets in (["s20"], ["old"], ["s20", "s25"], ["s35"]):
        assert _first(n, {}, *assets, start_year=2022) == (2022, [])
    assert _first(n, {}, "s25", start_year=2022) == (
        2022,
        ["contract_years_before_plant:c:3"],
    )
    # No typed year: from the case, not from the build year.
    assert _first(n, {}, "s20") == (2027, [])


def _indexed(**terms):
    ppa = {
        "type": "ppa",
        "id": "c",
        "kind": "pay_as_produced",
        "price": 50.0,
        "tenor_years": 10,
        "seller": "x",
        "buyer": "y",
        "asset_ids": ["g"],
        "indexation_pct_per_year": 2.0,
        **terms,
    }
    return CommercialConfig.model_validate({"poc_link": "in", "contracts": [ppa]})


def test_an_indexed_price_without_a_base_year_counts_from_the_first_year():
    from services.results.finance_case import _indexed_from_first_year

    def got(cfg):
        return _indexed_from_first_year(cfg, {"c": 2030}).contracts[0].base_year

    assert got(_indexed()) == 2030
    assert got(_indexed(base_year=2025)) == 2025
    assert got(_indexed(indexation_pct_per_year=0.0)) is None
    with pytest.raises(FinanceRefused, match="contract_base_year_missing:c"):
        got(_indexed(changes_dispatch=True))


@pytest.mark.live_solve
def test_one_modelled_year_and_a_later_start_pay_the_typed_price_and_credit_from_that_year(
    reset_backend,
):
    """50 a MWh, 2 % a year, 8 years from 2035, modelled in 2030: 50 in 2035, not 50 x 1.02^5."""
    from tests.test_contract_paid_once import MARKET, SOLD, _lines, _site

    n, cfg, export, pv, price = _site(
        {
            **SOLD,
            "share": 0.6,
            "price": 50.0,
            "indexation_pct_per_year": 2.0,
            "start_year": 2035,
            "tenor_years": 8,
        }
    )
    case, _, got = _lines(n, cfg)
    energy, both = (
        0.6 * float(pv.sum()),
        float((np.minimum(0.6 * pv, export) * price).sum()),
    )
    for year in (2035, 2041, 2042):
        assert got("contract:ppa1:ppa_energy", year) == pytest.approx(
            50.0 * energy * 1.02 ** (year - 2035)
        )
        # What the same energy earned on the market comes off in the contract's own years (E5-09).
        assert got(MARKET, year) == pytest.approx(-both * 1.02 ** (year - 2030))
    for year in (2030, 2034, 2043):
        assert got("contract:ppa1:ppa_energy", year) == got(MARKET, year) == 0.0
    assert "contract_paid:ppa1:2035:2042" in _flags(case)


def _flags(case):
    from services.finance.engine import run_case

    return run_case(case).flags


@pytest.mark.live_solve
def test_a_contract_that_starts_with_the_case_keeps_its_price(reset_backend):
    from tests.test_contract_paid_once import SOLD, _lines, _site

    terms = {**SOLD, "share": 0.6, "price": 50.0, "indexation_pct_per_year": 2.0}
    n, cfg, _, pv, _ = _site(terms)
    _, _, got = _lines(n, cfg)
    assert got("contract:ppa1:ppa_energy", 2031) == pytest.approx(
        51.0 * 0.6 * float(pv.sum())
    )


@pytest.mark.live_solve
def test_an_indexed_price_grows_over_every_modelled_year_when_the_contract_starts_with_the_case(
    reset_backend,
):
    """50 a MWh, 2 % a year, modelled in 2030 and 2040: 50 x 1.02^10 in 2040, not 50 again."""
    from tests.test_contract_paid_once import SOLD
    from tests.test_finance_case_adapter import OWNED, _case
    from tests.test_finance_case_staged_adapter import _sfin
    from tests.test_value_flow_reconciliation import _commercial, _network, _solve

    terms = {**SOLD, "seller": "site", "price": 50.0, "tenor_years": 15}
    n = _network(multi=True)
    n.generators.loc["pv", ["build_year", "lifetime"]] = [2030, 25.0]
    n.storage_units.loc["bess", ["build_year", "lifetime"]] = [2030, 25.0]
    n, cfg = _solve(
        n,
        _commercial(
            copy.deepcopy(OWNED), contracts=[{**terms, "indexation_pct_per_year": 2.0}]
        ),
        multi=True,
    )
    case = _case(n, cfg, _sfin(), owner="site")
    paid = {
        t.first_year: ln.amount / t.energy_mwh["pv"]
        for t in case.templates
        for ln in t.lines
        if ln.key == "contract:ppa1:ppa_energy"
    }
    assert paid == pytest.approx({2030: 50.0, 2040: 50.0 * 1.02**10})


@pytest.mark.live_solve
def test_a_contract_that_has_not_started_takes_no_share_of_the_export(reset_backend):
    """Two contracts on one plant share its export only from the second one's first year."""
    from tests.test_contract_paid_once import MARKET, SOLD, _lines, _site

    n, cfg, export, pv, price = _site(
        {**SOLD, "share": 0.6}, {**SOLD, "id": "ppa2", "share": 0.4, "start_year": 2035}
    )
    _, _, got = _lines(n, cfg)
    alone, both = (
        float((np.minimum(share * pv, export) * price).sum()) for share in (0.6, 1.0)
    )
    assert alone > 0.6 * both * 1.01
    second = "contract:ppa2:ppa_energy:market"
    assert [got(MARKET, 2030), got(second, 2030)] == pytest.approx([-alone, 0.0])
    assert [got(MARKET, 2034), got(second, 2034)] == pytest.approx(
        [-alone * 1.02**4, 0.0]
    )
    assert [got(MARKET, 2035), got(second, 2035)] == pytest.approx(
        [-0.6 * both * 1.02**5, -0.4 * both * 1.02**5]
    )


@pytest.mark.live_solve
def test_a_contract_on_standing_plant_runs_the_same_years_on_both_sides(reset_backend):
    """The only new plant is a battery of 2040, the leased PV stands from 2030: the comparison builds no
    battery, so it cannot find 2040 by itself. The fee cancels in every year."""
    from services.finance.engine import run_case
    from services.results.baseline import solve_baseline
    from services.results.finance_case import baseline_plan
    from tests.test_contract_on_new_plant import _lease
    from tests.test_finance_case_adapter import OWNED, _case
    from tests.test_finance_case_staged_adapter import _sfin
    from tests.test_value_flow_reconciliation import _commercial, _network
    from tests.test_value_flow_reconciliation import _solve as solve

    def net(*contracts):
        n = _network(multi=True)
        n.generators.loc["pv", ["build_year", "lifetime"]] = [2030, 25.0]
        n.storage_units.loc["bess", ["build_year", "lifetime"]] = [2040, 15.0]
        vf = copy.deepcopy(OWNED)
        for asset in vf["asset_owners"]:
            if asset["asset_id"] == "pv":
                asset["owner"] = "lessor"
        n, cfg = solve(n, _commercial(vf, contracts=list(contracts)), multi=True)
        n.storage_units.loc["bess", "overnight_cost"] = 1_000_000.0
        fin = _sfin(financial_close=date(2039, 1, 1))
        case = _case(
            n,
            cfg,
            fin,
            owner="site",
            baseline=solve_baseline(n, cfg, baseline_plan(n, cfg, "site")),
        )
        paid = [
            {
                (ln.start_year, ln.tenor_years)
                for t in side
                for ln in t.lines
                if ln.contract_id == "lease"
            }
            for side in (case.templates, case.counterfactual)
        ]
        return paid, run_case(case).op_incremental["net"]

    (ours, today), leased = net(_lease("pv"))
    assert ours == today and len(ours) == 1
    assert leased == pytest.approx(net()[1], abs=0.01)
