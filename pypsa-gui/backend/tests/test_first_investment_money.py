"""
The first investment in the money of the years it is paid in (engine check E5-24).

Costs are stated in the case's year. A later stage and a replacement were moved to the year they are
paid at the capex growth rate; the first investment was not. By hand: 1000 EUR of 2031 money, 40 %
paid in 2029 and 60 % in 2030, 2 % growth: 400 / 1.02^2 + 600 / 1.02 = 972.70.
"""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest

from models.finance import DebtTranche, FinanceInputs, Incentive
from services.finance.case import (
    CONTRACT_CLASS,
    AssetFinance,
    FinanceCase,
    LpBasis,
    Template,
    TemplateLine,
)
from services.finance.engine import run_case
from services.finance.investment_case_runner import assumptions_digest, case_rules
from services.finance.money_year import in_money_of
from services.finance.packs.base import load_pack
from services.finance.tax import DepreciationClass, TaxLayer, sl_half_year
from services.study_chain import lifecycle_cost as LC

LAYER = (
    TaxLayer(
        name="corp",
        rate=0.25,
        depreciation=(DepreciationClass("pv:sl_10", 1.0, sl_half_year(10)),),
    ),
)
PAID = 400.0 / 1.02**2 + 600.0 / 1.02


def _case(capex: float | None = 0.02, base_year=2031, close=2029, assets=None, **over):
    esc = {"opex": 0.0, "tariff": 0.0, "export": 0.0, "ppa": 0.0}
    if capex is not None:
        esc["capex"] = capex
    years = 2031 - close
    fin = FinanceInputs(
        **{
            "currency": "EUR",
            "financial_close": date(close, 1, 1),
            "cod_by_asset": {"pv": date(2031, 1, 1)},
            "capex_phasing": {0: [1.0], 1: [1.0], 2: [0.4, 0.6]}[years],
            "contingency_share": 0.0,
            "analysis_years": 10,
            "escalation": esc,
            "degradation_by_asset": {"pv": 0.0},
            "tax_losses": "offset_other_income",
            "financing_fee_tax": "not_deducted",
            "wacc_nominal": 0.07,
            "cost_of_equity": 0.09,
            "inflation": 0.02,
            **over,
        }
    )
    line = TemplateLine(
        "ppa",
        "ppa_settlement",
        200.0,
        CONTRACT_CLASS,
        indexation=0.0,
        contract_id="c1",
        price=50.0,
    )
    return FinanceCase(
        inputs=fin,
        owner="o",
        base_year=base_year,
        cod=date(2031, 1, 1),
        templates=(Template(first_year=2031, lines=(line,), energy_mwh={"pv": 4.0}),),
        lp_basis=LpBasis(discount_rate=0.07),
        assets=assets
        or (AssetFinance("pv", "Generator", 1000.0, 40.0, carrier="solar"),),
    )


def _run(*a, **kw):
    return run_case(_case(*a, **kw), layers=LAYER)


def test_each_instalment_is_in_the_money_of_its_own_year():
    op = _run().op
    assert list(op.capex[:3]) == pytest.approx([400.0 / 1.02**2, 600.0 / 1.02, 0.0])
    assert op.reasons["capex"] == []


def test_the_contingency_moves_with_the_cost():
    assert _run(contingency_share=0.1).op.capex.sum() == pytest.approx(1.1 * PAID)


def test_without_growth_nothing_moves():
    assert list(_run(capex=0.0).op.capex[:2]) == [400.0, 600.0]


def test_a_payment_after_the_cases_year_costs_more():
    assert _run(base_year=2029).op.capex[1] == pytest.approx(600.0 * 1.02)


def test_a_missing_rate_gives_no_investment_and_is_never_zero():
    op = _run(capex=None).op
    assert op.capex is None and op.reasons["capex"] == ["escalation_missing:capex"]


def test_a_later_stage_needs_the_rate_even_when_the_first_payment_does_not():
    assets = tuple(
        AssetFinance(a, "Generator", 1000.0, 40.0, carrier="solar")
        for a in ("pv", "pv2")
    )
    dates = {"pv": date(2031, 1, 1), "pv2": date(2035, 1, 1)}
    degr = {"pv": 0.0, "pv2": 0.0}
    case = _case(
        None, close=2031, assets=assets, cod_by_asset=dates, degradation_by_asset=degr
    )
    op = run_case(dataclasses.replace(case, asset_cod=dates), layers=LAYER).op
    assert op.capex is None and op.reasons["capex"] == ["escalation_missing:capex"]


def test_no_rate_is_needed_when_the_payment_is_in_the_cases_year():
    r = _run(capex=None, close=2031)
    assert r.op.capex[0] == 1000.0 and r.op.reasons["capex"] == []


def test_no_rate_is_needed_for_an_investment_of_nothing():
    sunk = (AssetFinance("pv", "Generator", 0.0, 40.0, carrier="solar"),)
    r = _run(capex=None, assets=sunk)
    assert r.op.capex.sum() == 0.0 and r.op.reasons["capex"] == []


def test_the_assets_keep_their_cost_in_the_cases_money():
    """So a second step from the case's year never starts from an amount already moved."""
    case = _case()
    r = run_case(case, layers=LAYER)
    assert r.case.assets[0].overnight_cost == case.assets[0].overnight_cost == 1000.0


def test_the_tax_base_is_the_money_paid():
    moved, plain = (_run(capex=c).tax.depreciation["corp"] for c in (0.02, 0.0))
    assert moved.sum() > 0 and moved == pytest.approx(plain * PAID / 1000.0)


def test_a_tax_credit_on_the_cost_reads_the_money_paid():
    itc = Incentive(kind="itc", rate=0.3)
    assert _run(incentives=[itc]).incentives.itc_amount == pytest.approx(0.3 * PAID)


def test_a_grant_on_the_cost_reads_the_money_paid_and_a_typed_one_stays():
    def grant(**kw):
        inc = Incentive(kind="grant", grant_tax_treatment="reduces_basis", **kw)
        return _run(incentives=[inc]).incentives.grant.sum()

    assert grant(rate=0.1) == pytest.approx(0.1 * PAID)
    assert grant(amount=50.0) == 50.0


def test_the_contingency_is_part_of_the_money_a_credit_and_a_grant_read():
    paid = 1.1 * PAID
    itc = Incentive(kind="itc", rate=0.3)
    got = _run(incentives=[itc], contingency_share=0.1).incentives
    assert got.itc_amount == pytest.approx(0.3 * paid)

    def refused(amount):
        inc = Incentive(
            kind="grant", amount=amount, grant_tax_treatment="reduces_basis"
        )
        r = _run(incentives=[inc], contingency_share=0.1)
        return any(f.startswith("grant_exceeds_cost") for f in r.incentives.reasons)

    # A grant may cover all that is paid, and no more.
    assert not refused(paid - 0.01)
    assert refused(paid + 0.01)


def test_a_tax_pack_shares_the_money_paid_by_cost():
    """Wind 900 and a battery 100: nine tenths and one tenth of the depreciation base."""
    pack = load_pack("eu_de", as_of=date(2029, 1, 1))
    assets = (
        AssetFinance("w", "Generator", 900.0, 40.0, carrier="onwind"),
        AssetFinance("b", "StorageUnit", 100.0, 20.0, carrier="battery"),
    )
    over = {
        "cod_by_asset": {"w": date(2031, 1, 1), "b": date(2031, 1, 1)},
        "degradation_by_asset": {"pv": 0.0, "w": 0.0, "b": 0.0},
        "tax_pack_id": "eu_de",
        "hebesatz_pct": 400.0,
        "depreciation_class_by_asset": {"w": "sl_10", "b": "sl_5"},
        "contingency_share": 0.1,
    }
    r = run_case(_case(assets=assets, **over), pack)
    assert r.tax is not None, r.reasons
    tax = r.tax
    first = next(iter(tax.depreciation.values()))[2]
    by_hand = 0.9 * sl_half_year(10)[0] + 0.1 * sl_half_year(5)[0]
    assert first == pytest.approx(1.1 * PAID * by_hand)


def test_debt_by_share_follows_the_money_paid_and_a_typed_loan_stays():
    def drawn(**kw):
        t = DebtTranche(
            kind="term_loan",
            rate=0.05,
            tenor_years=5,
            dsra_months=0,
            upfront_fee=0.0,
            commitment_fee=0.0,
            grace_years=0,
            **kw,
        )
        return _run(debt=[t]).debt.tranches[0].amount

    assert drawn(gearing=0.5, gearing_base="capex") == pytest.approx(0.5 * PAID)
    assert drawn(amount=300.0) == pytest.approx(300.0)


def test_the_end_value_is_on_last_year_prices_not_on_the_money_paid():
    """END-VALUE-1: 1000 EUR of 2031 money is 1000 x 1.02^9 = 1195.09 in 2040, the last study year; the years it was
    paid in do not count."""
    tv = {"method": "remaining_life_annuity"}
    moved, plain = (
        _run(capex=c, terminal_value=tv).op.terminal_terms[0] for c in (0.02, 0.0)
    )
    assert (moved.base, plain.base) == (pytest.approx(1000.0 * 1.02**9), 1000.0)


def test_the_lifecycle_cost_follows_the_money_paid():
    def capital(capex):
        rows = LC.from_finance_result(_run(capex=capex)).rows
        return sum(x.amount for x in rows if x.term == LC.CAPEX)

    assert capital(0.02) / capital(0.0) == pytest.approx(PAID / 1000.0)


SUNK = (AssetFinance("pv", "Generator", 0.0, 40.0, carrier="solar"),)


@pytest.mark.parametrize(
    "incentive",
    [
        Incentive(kind="grant", amount=50.0, grant_tax_treatment="taxable"),
        Incentive(kind="ptc", rate=5.0, feoc_flag=False),
        Incentive(kind="itc", rate=0.3),
        Incentive(kind="grant", rate=0.1, grant_tax_treatment="reduces_basis"),
    ],
)
def test_no_rate_drops_no_incentive_of_a_project_that_builds_nothing(incentive):
    """Nothing is paid, so no rate is needed: the figures are those of a case that states one."""
    # A production credit is a rule of the US tax pack.
    ptc = incentive.kind == "ptc"
    pack = load_pack("us_federal", as_of=date(2026, 1, 1)) if ptc else None

    def run(capex, *incentives):
        case = _case(
            capex,
            assets=SUNK,
            incentives=list(incentives),
            currency="USD" if ptc else "EUR",
            construction_start=date(2026, 1, 1),
            pwa_met=True,
        )
        return run_case(case, pack, layers=LAYER)

    without, stated = (run(c, incentive) for c in (None, 0.02))
    assert without.incentives.reasons == stated.incentives.reasons == []
    assert without.incentives.status == stated.incentives.status == "ok"
    npv = [r.metrics["project_post_tax_npv"] for r in (without, stated)]
    assert npv[0] == pytest.approx(npv[1])
    gained = npv[0] - run(None).metrics["project_post_tax_npv"]
    counts = ptc or incentive.amount is not None
    assert gained > 1.0 if counts else gained == pytest.approx(0.0)


def test_a_share_of_an_investment_without_a_rate_says_what_is_missing():
    for inc in (
        Incentive(kind="itc", rate=0.3),
        Incentive(kind="grant", rate=0.1, grant_tax_treatment="taxable"),
        Incentive(kind="grant", amount=50.0, grant_tax_treatment="reduces_basis"),
    ):
        got = _run(capex=None, incentives=[inc]).incentives
        assert (got.status, got.reasons) == (
            "not_established",
            ["escalation_missing:capex"],
        )


def test_a_first_and_a_later_stage_pay_the_same_real_price():
    assets = tuple(
        AssetFinance(a, "Generator", 1000.0, 40.0, carrier="solar")
        for a in ("pv", "pv2")
    )
    case = _case(
        assets=assets,
        cod_by_asset={"pv": date(2031, 1, 1), "pv2": date(2035, 1, 1)},
        degradation_by_asset={"pv": 0.0, "pv2": 0.0},
    )
    case = dataclasses.replace(case, asset_cod=case.inputs.cod_by_asset)
    op = run_case(case, layers=LAYER).op
    [(_name, _cod, year, later)] = op.stage_items
    assert in_money_of(later, year, 2031, 0.02) == pytest.approx(1000.0)
    first = sum(in_money_of(op.capex[i], 2029 + i, 2031, 0.02) for i in (0, 1))
    assert first == pytest.approx(1000.0)


@pytest.mark.parametrize(
    "rate,refused", [(-1.0, True), (-1, True), (-2.5, True), (float("nan"), True), (-0.99, False), (0.0, False),
                     (None, False), ("x", False)])  # fmt: skip
@pytest.mark.parametrize("cls", ["capex", "opex"])
def test_a_case_with_an_escalation_now_refused_reads_out_of_date(cls, rate, refused):
    assert (
        "escalation_limit" in case_rules(None, {"escalation": {cls: rate}})
    ) is refused


@pytest.mark.parametrize(
    "finance,moved",
    [
        (None, False),
        ({"escalation": {"capex": 0.0}}, False),
        ({"escalation": {"capex": 0.02}}, True),
        ({"escalation": {}}, True),
        ({}, True),
    ],
)
def test_only_a_case_the_rule_can_move_reads_out_of_date(finance, moved):
    assert ("first_investment_money" in case_rules(None, finance)) is moved
    key = assumptions_digest(finance=finance, commercial=None, dispatch="d", packs={})
    assert ("case_rules" in key[1]) is moved
