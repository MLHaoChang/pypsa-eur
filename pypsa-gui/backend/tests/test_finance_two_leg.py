"""
Two legs inside one difference line (IPP renewables + BESS ticket 01; gatekeeper, 2026-10-20).

A financial PPA or a CfD settles (price − ref) × q as ONE ledger line. Its legs escalate apart:
the price leg `price × price_qty_mwh` at the contract's own indexation (CONTRACT_CLASS, else
`ppa`), the reference leg `amount − price × qty` at the market-price class `export` — as the
export revenue it offsets does. So "merchant on every MWh + a financial PPA" equals "PPA price on
the share + merchant on the rest" in EVERY year of the case, not only the modelled one.

`solve_ppa` scales the price leg only (amount + (s − 1) · price · qty), and reads "owner-sold"
from price · qty > 0, so a financial PPA whose year-1 difference is negative still solves.
"""
from __future__ import annotations

import dataclasses
from datetime import date

import pytest

from models.finance import FinanceInputs, SolvePpa
from services.finance.case import CONTRACT_CLASS, AssetFinance, FinanceCase, Template, TemplateLine
from services.finance.added_energy import added_costs
from services.finance.engine import run_case, solve_ppa
from services.finance.tax import DepreciationClass, TaxLayer, sl_half_year

LAYER = (TaxLayer(name="corp", rate=0.25,
                  depreciation=(DepreciationClass("pv:sl_10", 1.0, sl_half_year(10)),)),)
YEARS = 25
P, REF, SHARE = 55.0, 60.0, 0.7          # the PPA price, the year-1 average reference, the share
GEN, EXPORT = 1000.0, 1000.0             # MWh a year: the plant's output and what it exports
INDEX = 0.02                             # the PPA's own indexation; export escalation is 0


def _case(lines, solve=None):
    fin = FinanceInputs(currency="EUR", financial_close=date(2030, 1, 1),
                        cod_by_asset={"pv": date(2031, 1, 1)}, capex_phasing=[1.0],
                        contingency_share=0.0, analysis_years=YEARS,
                        escalation={"opex": 0.0, "tariff": 0.0, "export": 0.0, "ppa": 0.0, "capex": 0.0},
                        degradation_by_asset={"pv": 0.0}, tax_losses="offset_other_income",
                        financing_fee_tax="not_deducted", wacc_nominal=0.07, cost_of_equity=0.09,
                        inflation=0.02, solve_ppa=solve)
    return FinanceCase(inputs=fin, owner="o", base_year=2031, cod=date(2031, 1, 1),
                       templates=(Template(first_year=2031, lines=tuple(lines),
                                           energy_mwh={"pv": GEN}),),
                       assets=(AssetFinance("pv", "Generator", 600000.0, 40.0, carrier="solar"),))


def _physical():
    """PPA price on the share; merchant on the rest."""
    q = SHARE * GEN
    return (TemplateLine("contract:c1:ppa_energy", "ppa_settlement", P * q, CONTRACT_CLASS,
                         indexation=INDEX, contract_id="c1", price=P),
            TemplateLine("export_price:export_price", "energy_export", REF * (EXPORT - q),
                         "export"))


def _financial():
    """Merchant on every MWh; the PPA settles (P − ref) on the share."""
    q = SHARE * GEN
    return (TemplateLine("contract:c1:ppa_energy", "ppa_settlement", (P - REF) * q,
                         CONTRACT_CLASS, indexation=INDEX, contract_id="c1", price=P,
                         price_qty_mwh=q),
            TemplateLine("export_price:export_price", "energy_export", REF * EXPORT, "export"))


def test_the_cash_identity_holds_in_every_year_of_the_case():
    phys = run_case(_case(_physical()), layers=LAYER)
    fin = run_case(_case(_financial()), layers=LAYER)
    assert phys.cash["ebitda"] == pytest.approx(fin.cash["ebitda"], abs=1e-6)
    assert phys.metrics["equity_post_tax_npv"] == pytest.approx(
        fin.metrics["equity_post_tax_npv"], abs=1e-6)


def test_a_cfd_line_escalates_its_reference_leg_as_the_market_year_10():
    """The correction (gatekeeper): before, the whole (strike − ref) × q escalated at the
    indexation, (70 − 60) · 700 · 1.02^9 = 8365.65; now the strike leg does and the reference
    leg follows `export` (0 %): 70 · 700 · 1.02^9 − 60 · 700 = 16559.54."""
    q = SHARE * GEN
    cfd = TemplateLine("contract:c:cfd_difference", "cfd_settlement", (70.0 - REF) * q,
                       CONTRACT_CLASS, indexation=INDEX, contract_id="c", price=70.0,
                       price_qty_mwh=q)
    r = run_case(_case((cfd,)), layers=LAYER)
    tl_cod = 1                                      # financial close 2030, COD 2031
    year10 = r.op.lines["contract:c:cfd_difference"][tl_cod + 9]
    assert year10 == pytest.approx(70.0 * q * 1.02 ** 9 - REF * q)
    assert round(70.0 * q * 1.02 ** 9 - REF * q, 2) == 16559.54
    assert round((70.0 - REF) * q * 1.02 ** 9, 2) == 8365.65            # the old value


def test_a_line_without_a_volume_keeps_its_one_escalation():
    q = SHARE * GEN
    ln = TemplateLine("contract:c:cfd_difference", "cfd_settlement", (70.0 - REF) * q,
                      CONTRACT_CLASS, indexation=INDEX, contract_id="c")
    r = run_case(_case((ln,)), layers=LAYER)
    assert r.op.lines["contract:c:cfd_difference"][10] == pytest.approx(
        (70.0 - REF) * q * 1.02 ** 9)


def test_solve_ppa_on_a_financial_ppa_finds_the_physical_price():
    target = SolvePpa(contract_id="c1", target_irr=0.08, target_year=YEARS)
    phys = solve_ppa(_case(_physical(), solve=target), layers=LAYER)
    fin = solve_ppa(_case(_financial(), solve=target), layers=LAYER)
    assert phys["solve_ppa_status"] == "ok" and fin["solve_ppa_status"] == "ok"
    assert fin["solved_ppa_price"] == pytest.approx(phys["solved_ppa_price"], rel=1e-6)


def test_a_financial_ppa_below_its_reference_is_still_owner_sold():
    """Year 1: P 55 < ref 60, so the difference line is negative; the owner still sells."""
    target = SolvePpa(contract_id="c1", target_irr=0.08, target_year=YEARS)
    assert _financial()[0].amount < 0
    out = solve_ppa(_case(_financial(), solve=target), layers=LAYER)
    assert out["solve_ppa_status"] == "ok"


def test_a_financial_ppa_beside_another_owner_sold_ppa_is_ambiguous():
    second = TemplateLine("contract:c2:ppa_energy", "ppa_settlement", 1000.0, CONTRACT_CLASS,
                          indexation=0.0, contract_id="c2", price=50.0)
    out = solve_ppa(_case(_financial() + (second,),
                          solve=SolvePpa(target_irr=0.08, target_year=YEARS)), layers=LAYER)
    assert out["solve_ppa_status"] == "solve_ppa_ambiguous_contract"


def _three_ways(price):
    """The same sale and the same cash: physical delivery, one difference line, and the price
    leg and the market leg as two lines. `sale` is what the adapter sets on the owner's sales."""
    q = SHARE * GEN
    ppa = dict(stream="ppa_settlement", indexation=INDEX, contract_id="c1", price=price, sale=True)
    merchant = TemplateLine("export_price:export_price", "energy_export", REF * EXPORT, "export")
    return {
        "physical": (TemplateLine("contract:c1:ppa_energy", amount=price * q, esc_class=CONTRACT_CLASS, **ppa),
                     dataclasses.replace(merchant, amount=REF * (EXPORT - q))),
        "difference": (TemplateLine("contract:c1:ppa_energy", amount=(price - REF) * q,
                                    esc_class=CONTRACT_CLASS, price_qty_mwh=q, **ppa), merchant),
        "two lines": (TemplateLine("contract:c1:ppa_energy", amount=price * q, esc_class=CONTRACT_CLASS, **ppa),
                      TemplateLine("contract:c1:market_leg", amount=-REF * q, esc_class="export", **ppa),
                      merchant),
    }


@pytest.mark.parametrize("price", [0.5 * REF, 1.5 * REF])
def test_one_cash_has_one_lcoe_however_the_ppa_is_written(price):
    """E5-01: a sale's settlement is revenue, also in a year it loses, so the way it is written
    never moves the LCOE."""
    got = {k: run_case(_case(v), layers=LAYER).metrics for k, v in _three_ways(price).items()}
    for k, m in got.items():
        assert m["project_post_tax_npv"] == pytest.approx(got["physical"]["project_post_tax_npv"], abs=1e-6), k
        assert m["project_post_tax_irr"] == pytest.approx(got["physical"]["project_post_tax_irr"], abs=1e-9), k
        assert m["lcoe_nominal_per_mwh"] == pytest.approx(got["physical"]["lcoe_nominal_per_mwh"], rel=1e-12), k
        assert m["lcoe_real_per_mwh"] == pytest.approx(got["physical"]["lcoe_real_per_mwh"], rel=1e-12), k


def test_the_mark_moves_the_lcoe_only():
    """NPV, IRR and the solved PPA price of a losing sale are the same with and without it."""
    lines = _three_ways(0.5 * REF)["difference"]
    unmarked = tuple(dataclasses.replace(ln, sale=False) for ln in lines)
    target = SolvePpa(contract_id="c1", target_irr=0.08, target_year=YEARS)
    a, b = (run_case(_case(v, solve=target), layers=LAYER).metrics for v in (lines, unmarked))
    assert a["solve_ppa_status"] == "ok"
    assert {k for k in a if a[k] != b[k]} == {"lcoe_nominal_per_mwh", "lcoe_real_per_mwh"}


def test_a_losing_cfd_sale_is_no_cost_of_the_plant():
    q = SHARE * GEN
    merchant = TemplateLine("export_price:export_price", "energy_export", REF * EXPORT, "export")
    cfd = TemplateLine("contract:d1:cfd_difference", "cfd_settlement", -0.5 * REF * q, CONTRACT_CLASS,
                       indexation=0.0, contract_id="d1", price=0.5 * REF, price_qty_mwh=q, sale=True)
    r = run_case(_case((merchant, cfd)), layers=LAYER)
    assert r.op.lines[cfd.key].min() < 0
    assert not added_costs(r.op, r.op_counterfactual).any()


@pytest.mark.parametrize("stream", ["ppa_settlement", "cfd_settlement", "lease", "eaas_fee"])
def test_a_contract_the_owner_buys_under_stays_a_cost(stream):
    """The same streams bought (`sale` off): what the owner pays is a cost of the energy."""
    merchant = TemplateLine("export_price:export_price", "energy_export", REF * EXPORT, "export")
    paid = TemplateLine("contract:b1:x", stream, -1000.0, CONTRACT_CLASS, indexation=0.0, contract_id="b1")
    r = run_case(_case((merchant, paid)), layers=LAYER)
    assert added_costs(r.op, r.op_counterfactual).sum() == pytest.approx(1000.0 * YEARS)


# ── the market part of a contract (engine check E5-08) ────────────────────────


def _grown(case, **esc):
    return dataclasses.replace(case, inputs=case.inputs.model_copy(
        update={"escalation": {**case.inputs.escalation, **esc}}))


def test_the_market_leg_grows_from_the_base_year_as_the_export_sales_do():
    """A second template from 2041: its contract price is stated in 2041, its market price, like its
    export price, in the base year 2031."""
    q = SHARE * GEN
    diff = _financial()[0]
    sales = TemplateLine("export_price:export_price", "energy_export", REF * q, "export", money_year=2031)
    case = _case((diff, sales))
    first = case.templates[0]
    case = _grown(dataclasses.replace(case, templates=(
        dataclasses.replace(first, money_year=2031),
        dataclasses.replace(first, first_year=2041, money_year=2041))), export=0.02)
    op = run_case(case, layers=LAYER).op
    for year, price_years in ((2040, 9), (2041, 0), (2045, 4)):
        i = op.tl.index(year)
        assert op.lines[sales.key][i] == pytest.approx(REF * q * 1.02 ** (year - 2031))
        assert op.lines[diff.key][i] + op.lines[sales.key][i] == pytest.approx(P * q * (1 + INDEX) ** price_years)


def test_two_legs_that_cancel_in_the_modelled_year_still_grow_apart():
    q = SHARE * GEN
    even = TemplateLine("contract:c1:ppa_energy", "ppa_settlement", 0.0, CONTRACT_CLASS, indexation=0.0,
                        contract_id="c1", price=REF, price_qty_mwh=q)
    r = run_case(_grown(_case((even,)), export=0.02), layers=LAYER)
    assert r.op.lines[even.key][1] == pytest.approx(0.0)
    assert r.op.lines[even.key][10] == pytest.approx(REF * q * (1 - 1.02 ** 9))


def _yearly(**kw):
    return TemplateLine("contract:c1:ppa_energy", "ppa_settlement", 100.0, CONTRACT_CLASS, indexation=0.05,
                        contract_id="c1", amount_by_year=tuple((2031 + i, 100.0 + i) for i in range(YEARS)), **kw)


def test_a_line_with_its_own_yearly_amounts_takes_them_as_they_are():
    ln = _yearly(tenor_years=10)
    r = run_case(_grown(_case((ln,)), export=0.02), layers=LAYER)
    assert list(r.op.lines[ln.key][1:12]) == pytest.approx([100.0 + i for i in range(10)] + [0.0])


def test_a_year_without_its_amount_is_not_established():
    ln = dataclasses.replace(_yearly(), amount_by_year=((2031, 100.0),))
    r = run_case(_case((ln,)), layers=LAYER)
    assert r.op.lines[ln.key] is None
    assert "year_not_priced:contract:c1:ppa_energy:2032" in r.op.reasons["operating"]


def test_a_scaled_line_scales_every_part():
    ln = _yearly(price_qty_mwh=7.0).scaled(0.5)
    assert (ln.amount, ln.price_qty_mwh, ln.amount_by_year[:2]) == (50.0, 3.5, ((2031, 50.0), (2032, 50.5)))
    gone = _yearly().scaled(None)
    assert gone.amount is None and gone.amount_by_year == ()


def test_the_price_solver_refuses_a_line_with_yearly_amounts():
    out = solve_ppa(_case((_yearly(),), solve=SolvePpa(target_irr=0.08, target_year=YEARS)), layers=LAYER)
    assert out["solve_ppa_status"] == "solve_ppa_price_unknown"


def test_yearly_amounts_age_with_the_plant():
    ln = _yearly(degrades_with="pv")
    case = _case((ln,))
    case = dataclasses.replace(case, inputs=case.inputs.model_copy(update={"degradation_by_asset": {"pv": 0.01}}))
    paid = run_case(case, layers=LAYER).op.lines[ln.key]
    assert list(paid[[1, 2, 11]]) == pytest.approx([100.0, 101.0 * 0.99, 110.0 * 0.99**10])


def test_a_yearly_line_that_nets_to_zero_in_the_modelled_year_is_paid_in_the_others():
    ln = dataclasses.replace(_yearly(), amount=0.0)
    paid = run_case(_case((ln,)), layers=LAYER).op.lines[ln.key]
    assert list(paid[1:4]) == pytest.approx([100.0, 101.0, 102.0])


def test_a_zero_line_needs_no_growth_rate():
    zero = TemplateLine("bill:x", "energy_import", 0.0, "fuel")
    op = run_case(_case((*_physical(), zero)), layers=LAYER).op
    assert not op.reasons["operating"] and not op.lines["bill:x"].any()


def test_a_fixed_price_with_its_volume_needs_no_market_growth_rate():
    q = SHARE * GEN
    ln = dataclasses.replace(_financial()[0], amount=P * q)
    case = _case((ln,))
    esc = {k: v for k, v in case.inputs.escalation.items() if k != "export"}
    case = dataclasses.replace(case, inputs=case.inputs.model_copy(update={"escalation": esc}))
    assert run_case(case, layers=LAYER).op.lines[ln.key][2] == pytest.approx(P * q * 1.02)


def _solved(lines):
    return solve_ppa(_case(lines, solve=SolvePpa(target_irr=0.08, target_year=YEARS)), layers=LAYER)


def test_the_price_solver_solves_a_contract_that_cancels_in_the_modelled_year():
    even = dataclasses.replace(_financial()[0], amount=0.0, price=REF)
    want, got = _solved(_financial()), _solved((even, _financial()[1]))
    assert got["solve_ppa_status"] == want["solve_ppa_status"]
    assert want["solved_ppa_price"] is not None
    assert got["solved_ppa_price"] == pytest.approx(want["solved_ppa_price"], rel=1e-6)


def test_the_price_solver_passes_over_a_line_that_pays_nothing():
    nothing = TemplateLine("contract:c1:fee", "ppa_settlement", 0.0, CONTRACT_CLASS, contract_id="c1")
    assert _solved((*_physical(), nothing)) == _solved(_physical())
