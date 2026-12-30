"""
IC D10 (plan `docs/superpowers/plans/2026-10-06-ic-s0b-replacements-terminal.md` §4 WP-C; S6): the
`remaining_life_annuity` terminal value — GS's `annuity_pv` salvage, computed by the engine.

At the last operating year, TV = Σ over assets and parts of base × annuity(r_a, L) ×
annuity_pv_factor(r, remaining): the purchase of each part still alive at the horizon, valued on the annuity
the LP charged for it. `remaining = start + L − (cod_year + analysis_years)`, `start` the first service year
of the part's last purchase with the UNROUNDED k·L (GS's `last_buy + L − H`); `r_a` the asset's own rate,
else the LP's; `r` the LP's.

The identity (GS's `BY_CONSTRUCTION`): on a flat case with no escalation and no tax, WACC = the LP rate,
financial close one year before COD, `capex_phasing = [1.0]`, `analysis_years = H` and
`replacement_rule = "part_lifetimes"`, PV(capex + replacements − TV) is exactly the PV of the LP's
annuities, so the case NPV is the LP objective saving × the annuity factor.
"""
from __future__ import annotations

import dataclasses
import io
import math
from datetime import date

import numpy as np
import pytest
from pydantic import ValidationError

from models.finance import FinanceInputs, TerminalValueRule
from services.finance.case import (
    AssetFinance, AssetPart, FinanceCase, LpBasis, StorageYear, Template, TemplateLine,
)
from services.finance.engine import run_case
from services.finance.tax import DepreciationClass, TaxLayer, sl_half_year

COD = date(2030, 1, 1)
NO_TAX = (TaxLayer(name="corp", rate=0.0,
                   depreciation=(DepreciationClass("all", 1.0, sl_half_year(10)),)),)
RLA = {"method": "remaining_life_annuity"}
OM_KEY = "asset:fom:StorageUnit:bess"


def crf(r, life):
    return 1.0 / life if r == 0 else r / (1.0 - (1.0 + r) ** -life)


def apf(r, y):
    if y <= 0:
        return 0.0
    return float(y) if r == 0 else (1.0 - (1.0 + r) ** -y) / r


def _battery(power=400_000.0, energy=1_200_000.0, lp=10.0, le=15.0):
    return AssetFinance("bess", "StorageUnit", power + energy, max(lp, le), "battery",
                        (AssetPart("power", power, lp, None), AssetPart("energy", energy, le, None)))


def _fin(**over) -> FinanceInputs:
    kw = dict(financial_close=date(2029, 1, 1), cod_by_asset={}, analysis_years=25,
              contingency_share=0.0, capex_phasing=[1.0],
              escalation={c: 0.0 for c in ("opex", "tariff", "export", "capex")},
              degradation_by_asset={"bess": 0.0}, tax_losses="offset_other_income",
              financing_fee_tax="not_deducted", wacc_nominal=0.07, cost_of_equity=0.07,
              inflation=0.0, replacement_rule="part_lifetimes", terminal_value=RLA)
    kw.update(over)
    return FinanceInputs(**kw)


def _case(fin=None, assets=None, *, rate=0.07, asset_rates=None, lp=True, storage=False,
          saving=300_000.0) -> FinanceCase:
    assets = assets if assets is not None else (_battery(),)
    st = {"bess": StorageYear(900.0, 1000.0, 40_000.0, 0.0, om_keys=(OM_KEY,))} if storage else {}
    # A flat site: the option's bill and the baseline's (the counterfactual), saving `saving` a year.
    actual = Template(2030, (TemplateLine("bill", "energy_import", -1_000_000.0 + saving, "tariff"),
                             TemplateLine(OM_KEY, "fom", -0.0, "opex", source="asset")),
                      storage=st)
    base = Template(2030, (TemplateLine("bill", "energy_import", -1_000_000.0, "tariff"),))
    return FinanceCase(inputs=fin or _fin(), owner="o", base_year=2030, cod=COD, templates=(actual,),
                       assets=tuple(assets), counterfactual=(base,),
                       lp_basis=LpBasis(discount_rate=rate,
                                        asset_discount_rates=asset_rates or {}) if lp else None)


def _tv(r) -> float:
    return float(r.op.terminal[-1])


# ── GS parity, rebuilt from hand values ──────────────────────────────────────


def test_gs_parity_on_the_seed_ledger_numbers():
    """GS's seed ledger (technology-data v0.14.0): battery inverter 213.9279 EUR/kW · 10 y, battery storage
    189.861 EUR/kWh · 25 y (= the horizon), rooftop PV 883.8138 EUR/kW; PV at 30 y here (in a 25-y
    horizon, as the plan states). 1 MW / 2 h battery, 2 MW PV, 7 %. The inverter re-bought at t = 10 and 20
    serves years 21–30: 5 years left at H = 25; the PV has 5 left; the storage block none."""
    inv, sto, pv_kw = 213_927.9, 2 * 189_861.0, 883_813.8
    bess = AssetFinance("bess", "StorageUnit", inv + sto, 25.0, "battery",
                        (AssetPart("power", inv, 10.0, None), AssetPart("energy", sto, 25.0, None)))
    pv = AssetFinance("pv", "Generator", 2 * pv_kw, 30.0, "solar",
                      (AssetPart("investment", 2 * pv_kw, 30.0, None),))
    r = run_case(_case(assets=(bess, pv)), layers=NO_TAX)
    want = {("bess", "power"): inv * crf(0.07, 10) * apf(0.07, 5),
            ("bess", "energy"): 0.0,
            ("pv", "investment"): 2 * pv_kw * crf(0.07, 30) * apf(0.07, 5)}
    got = {(t.asset, t.part): t.value for t in r.op.terminal_terms}
    assert got.keys() == want.keys()
    for k, v in want.items():
        assert got[k] == pytest.approx(v, rel=1e-9, abs=1e-9), k
    assert _tv(r) == pytest.approx(sum(want.values()), rel=1e-9)
    inverter = next(t for t in r.op.terminal_terms if t.part == "power")
    assert (inverter.start_year, inverter.remaining_years) == (2050, 5.0)    # serves 2050–2059
    # The re-purchases are GS's t = 10, 20 (financial close 2029 = t 0).
    assert [x.year for x, _v in r.op.replacement_items] == [2039, 2049]


def test_the_asset_rate_annuitises_and_the_lp_rate_discounts():
    r = run_case(_case(asset_rates={"bess": 0.05}), layers=NO_TAX)
    power = next(t for t in r.op.terminal_terms if t.part == "power")
    assert (power.asset_rate, power.rate) == (0.05, 0.07)
    assert power.value == pytest.approx(400_000.0 * crf(0.05, 10) * apf(0.07, 5), rel=1e-12)


def test_a_replacement_base_is_its_cost_in_the_last_years_money():
    esc = {c: 0.0 for c in ("opex", "tariff", "export")} | {"capex": 0.02}
    r = run_case(_case(_fin(escalation=esc)), layers=NO_TAX)
    terms = {t.part: t for t in r.op.terminal_terms}
    assert terms["power"].base == pytest.approx(400_000.0 * 1.02 ** (2054 - 2030), rel=1e-12)
    assert terms["energy"].base == pytest.approx(1_200_000.0 * 1.02 ** (2054 - 2030), rel=1e-12)
    # energy: k = 1, start 2045, 15 y → 2059; 5 years past the horizon 2055.
    assert terms["energy"].remaining_years == 5.0


# ── END-VALUE-1: the real rate, in the last year's money ─────────────────────

ESC_2 = {c: 0.02 for c in ("opex", "tariff", "export", "capex")}


def _one(cost=1.0, life=25.0):
    return (AssetFinance("plant", "Generator", cost, life, "solar", (AssetPart("investment", cost, life, None),)),)


def _priced(horizon=20, rate=0.07, asset_rates=None, assets=None, **over):
    kw = dict(analysis_years=horizon, inflation=0.02, escalation=ESC_2) | over
    return _case(_fin(**kw), assets or _one(), rate=rate, asset_rates=asset_rates)


def test_the_reference_case_of_the_issue():
    """Cost 1, life 25, study 20, 7 % and 2 %: 0.444 in the last operating year's money (0.352 at the nominal rate)."""
    (t,) = run_case(_priced(), layers=NO_TAX).op.terminal_terms
    real = 1.07 / 1.02 - 1
    assert (t.rate, t.asset_rate) == pytest.approx((real, real))
    assert t.base == pytest.approx(1.02**19)
    assert t.value == pytest.approx(1.02**19 * crf(real, 25) * apf(real, 5))
    assert t.value == pytest.approx(0.444, abs=5e-4)


def test_an_assets_own_rate_is_made_real_too():
    (t,) = run_case(_priced(asset_rates={"plant": 0.05}), layers=NO_TAX).op.terminal_terms
    assert (t.asset_rate, t.rate) == pytest.approx((1.05 / 1.02 - 1, 1.07 / 1.02 - 1))


def test_first_purchase_and_replacement_of_the_same_part_cost_the_same_in_the_last_year():
    """Constant real prices: what counts is the years left, not when the part was bought."""
    (first,) = run_case(_priced(horizon=5, assets=_one(life=10.0)), layers=NO_TAX).op.terminal_terms
    (again,) = run_case(_priced(horizon=15, assets=_one(life=10.0)), layers=NO_TAX).op.terminal_terms
    assert first.remaining_years == again.remaining_years == 5.0
    assert again.value / first.value == pytest.approx(1.02**10)


def test_an_unstated_inflation_is_named_never_read_as_zero():
    r = run_case(_priced(inflation=None), layers=NO_TAX)
    assert r.op.terminal is None and "terminal_needs_inflation" in r.op.reasons["terminal"]
    assert r.metrics["project_post_tax_npv"] is None
    assert r.metrics["project_post_tax_npv_without_end_value"] is not None


def test_an_inflation_that_leaves_no_real_rate_is_named():
    r = run_case(_priced(inflation=0.08), layers=NO_TAX)
    assert "terminal_rate_unusable" in r.op.reasons["terminal"]


def test_an_assets_rate_that_leaves_no_real_rate_is_named():
    r = run_case(_priced(asset_rates={"plant": 0.01}), layers=NO_TAX)
    assert r.op.terminal is None and "terminal_rate_unusable" in r.op.reasons["terminal"]


def test_a_real_case_keeps_the_inflation_it_states():
    flat = {c: 0.0 for c in ESC_2}
    case = _priced(escalation=flat, price_basis="real", currency_year=2030)
    case = dataclasses.replace(case, lp_basis=LpBasis(discount_rate=0.07, inflation_rate=0.03))
    (t,) = run_case(case, layers=NO_TAX).op.terminal_terms
    assert t.rate == pytest.approx(1.07 / 1.02 - 1)


@pytest.mark.parametrize("over,rates,why", [
    ({"inflation": None}, None, "terminal_needs_inflation"),
    ({"inflation": 0.08}, None, "terminal_rate_unusable"),
    ({"inflation": 0.02}, {"bess": 0.01}, "terminal_rate_unusable"),
])
def test_a_storage_cost_without_its_end_value_says_why(over, rates, why):
    lcos = run_case(_case(_fin(**over), storage=True, asset_rates=rates), layers=NO_TAX).lcos["assets"]["bess"]
    assert lcos["lcos_nominal_per_mwh"] is None and why in lcos["reasons"]


def test_its_own_reason_is_a_reason_of_the_storage_cost():
    fin = _fin(replacement_rule="fixed", replacement_capex=[(2045, "bess", 1_000_000.0)])
    lcos = run_case(_case(fin, storage=True), layers=NO_TAX).lcos["assets"]["bess"]
    assert "terminal_needs_part_lifetimes:bess" in lcos["reasons"] and lcos["lcos_nominal_per_mwh"] is None


def test_another_assets_unknown_part_is_no_reason_of_the_storage_cost():
    other = AssetFinance("pv", "Generator", 5.0, None, "solar", (AssetPart("investment", 5.0, None, None),))
    r = run_case(_case(storage=True, assets=(_battery(), other)), layers=NO_TAX)
    assert "terminal_part_unknown:pv:investment" in r.op.reasons["terminal"]
    assert not any(x.startswith("terminal") for x in r.lcos["assets"]["bess"]["reasons"])


def test_a_case_in_real_money_gets_no_uplift_and_reads_the_sizings_inflation():
    flat = {c: 0.0 for c in ESC_2}
    case = _priced(inflation=None, escalation=flat, price_basis="real", currency_year=2030)
    (t,) = run_case(case, layers=NO_TAX).op.terminal_terms
    assert (t.base, t.rate) == (1.0, 0.07)                       # the sizing states no inflation: its rate is real
    sized = dataclasses.replace(case, lp_basis=LpBasis(discount_rate=0.07, inflation_rate=0.02))
    (t,) = run_case(sized, layers=NO_TAX).op.terminal_terms
    assert (t.base, t.rate) == pytest.approx((1.0, 1.07 / 1.02 - 1))


def test_the_value_without_any_end_value_stands_beside_the_npv():
    taxed = (TaxLayer(name="corp", rate=0.3, depreciation=(DepreciationClass("all", 1.0, sl_half_year(10)),)),)
    case = _priced(assets=_one(1_000_000.0))
    r = run_case(case, layers=taxed)
    none = run_case(dataclasses.replace(case, inputs=_priced(terminal_value={"method": "none"}).inputs), layers=taxed)
    for k in ("project_pre_tax_npv", "project_post_tax_npv"):
        assert r.metrics[f"{k}_without_end_value"] == pytest.approx(none.metrics[k])
        assert r.metrics[k] > none.metrics[k]
        assert f"{k}_without_end_value" not in none.metrics      # nothing to set apart
    years = r.tl.n - 1
    assert r.metrics["project_pre_tax_npv"] - none.metrics["project_pre_tax_npv"] == pytest.approx(
        _tv(r) / 1.07**years)


def test_the_report_gives_the_npv_without_an_end_value_only_beside_one():
    from services.finance.report import assemble_finance_sections

    for method in ("remaining_life_annuity", "none"):
        case = _priced(terminal_value={"method": method})
        r = run_case(case, layers=NO_TAX)
        project = assemble_finance_sections(r, case).sections["project"].payload
        for k in ("project_pre_tax_npv_without_end_value", "project_post_tax_npv_without_end_value"):
            assert (k in project) == (method != "none")
            assert project.get(k) == r.metrics.get(k)


# ── the identity (GS's BY_CONSTRUCTION) ──────────────────────────────────────


IDENTITY_CASES = [
    (25, ((400_000.0, 10.0), (1_200_000.0, 15.0))),       # the battery
    (25, ((1_000_000.0, 30.0),)),                          # PV 30 y in 25 y
    (20, ((1_000_000.0, 10.0),)),                          # a 10-y part in H = 20
]


@pytest.mark.parametrize("rate", [0.07, 0.03, 0.0])
@pytest.mark.parametrize("horizon,parts", IDENTITY_CASES)
def test_the_case_npv_is_the_lp_saving_times_the_annuity_factor(rate, horizon, parts):
    a = AssetFinance("a", "Generator", sum(c for c, _ in parts), max(life for _, life in parts),
                     None, tuple(AssetPart(f"p{i}", c, life, None) for i, (c, life) in enumerate(parts)))
    saving = 300_000.0
    case = _case(_fin(analysis_years=horizon, wacc_nominal=rate, cost_of_equity=rate,
                      degradation_by_asset={}), assets=(a,), rate=rate, saving=saving)
    r = run_case(case, layers=NO_TAX)
    annuity = sum(c * crf(rate, life) for c, life in parts)
    lp_pv = annuity * apf(rate, horizon)
    n = r.tl.n
    d = (1.0 + rate) ** np.arange(n)
    pv_costs = float(np.sum((r.op.capex + r.op.replacement - r.op.terminal) / d))
    assert pv_costs == pytest.approx(lp_pv, rel=1e-9)
    want = (saving - annuity) * apf(rate, horizon)
    for key in ("project_pre_tax_npv", "project_post_tax_npv"):
        assert r.metrics[key] == pytest.approx(want, rel=1e-9, abs=1e-6), key


def test_the_review_hand_check_on_the_battery_at_7_percent():
    r = run_case(_case(), layers=NO_TAX)
    d = 1.07 ** np.arange(r.tl.n)
    pv_costs = float(np.sum((r.op.capex + r.op.replacement - r.op.terminal) / d))
    assert pv_costs == pytest.approx(2_199_084.18, abs=0.005)


# ── not established, the model, the LCOS ─────────────────────────────────────


def test_an_infinite_lifetime_is_terminal_part_unknown():
    pv = AssetFinance("pv", "Generator", 1_000_000.0, None, "solar",
                      (AssetPart("investment", 1_000_000.0, math.inf, None),))
    r = run_case(_case(assets=(_battery(), pv)), layers=NO_TAX)
    assert r.op.terminal is None
    assert {"terminal_value_missing", "terminal_part_unknown:pv:investment"} <= \
        set(r.op.reasons["terminal"])
    assert r.cash["project_pre_tax"] is None


def test_a_sunk_asset_at_an_overnight_cost_of_zero_leaves_no_terminal_value():
    """Slice D4: an existing asset in service at the first period, typed at an
    overnight cost of 0 (sunk, no capex), has no remaining value to credit,
    whatever its lifetime (infinite on an existing PyPSA row): the terminal
    value is established without it, never `terminal_part_unknown`."""
    sunk = AssetFinance("genset", "Generator", 0.0, None, "gas",
                        (AssetPart("investment", 0.0, math.inf, None),))
    alone = run_case(_case(), layers=NO_TAX)
    r = run_case(_case(assets=(_battery(), sunk)), layers=NO_TAX)
    assert r.op.reasons["terminal"] == []
    assert {t.asset for t in r.op.terminal_terms} == {"bess"}
    assert r.op.terminal[-1] == pytest.approx(alone.op.terminal[-1], rel=1e-12)
    # an infinite lifetime with a cost stays unknown (the test below)


@pytest.mark.parametrize("make,reason", [
    (lambda: _case(lp=False), "terminal_needs_lp_rate"),
    (lambda: _case(rate=None), "terminal_needs_lp_rate"),
    (lambda: _case(_fin(analysis_years=15), assets=(AssetFinance(
        "bess", "StorageUnit", 1_600_000.0, 15.0, "battery",
        (AssetPart("power", 400_000.0, None, None), AssetPart("energy", 1_200_000.0, 15.0, None))),)),
     "terminal_part_unknown:bess:power"),
    (lambda: _case(_fin(replacement_rule="fixed", replacement_capex=[
        (2039, "bess", 400_000.0), (2044, "bess", 1_200_000.0), (2049, "bess", 400_000.0)])),
     "terminal_needs_part_lifetimes:bess"),
])
def test_not_established_with_a_reason(make, reason):
    r = run_case(make(), layers=NO_TAX)
    assert r.op.terminal is None
    assert "terminal_value_missing" in r.op.reasons["terminal"]
    assert reason in r.op.reasons["terminal"]


def test_fixed_rule_single_part_values_its_last_entry():
    """Under `fixed`, a single-part asset's last purchase is its last entry: 10 y bought in 2039
    (serving 2040–2049) on a 15-y axis to 2044 → 5 years left."""
    a = AssetFinance("gen", "Generator", 1_000_000.0, 10.0)
    case = _case(_fin(replacement_rule="fixed", analysis_years=15,
                      replacement_capex=[(2039, "gen", 900_000.0)]), assets=(a,))
    (t,) = run_case(case, layers=NO_TAX).op.terminal_terms
    assert (t.start_year, t.remaining_years, t.base) == (2040, 5.0, 900_000.0)
    assert t.value == pytest.approx(900_000.0 * crf(0.07, 10) * apf(0.07, 5), rel=1e-12)


@pytest.mark.parametrize("life", [0.0, 0.5])
def test_a_lifetime_below_a_year_is_terminal_part_unknown_never_a_crash(life):
    """Review r1 B1: a typed lifetime of 0 (reachable from the adapter) under `fixed` with a
    `replacement_capex` entry divided by zero in the annuity."""
    a = AssetFinance("gen", "Generator", 1_000_000.0, life)
    case = _case(_fin(replacement_rule="fixed", analysis_years=15,
                      replacement_capex=[(2035, "gen", 900_000.0)]), assets=(a,))
    r = run_case(case, layers=NO_TAX)
    assert r.op.terminal is None
    assert {"terminal_value_missing", "terminal_part_unknown:gen:investment"} <= \
        set(r.op.reasons["terminal"])


def test_the_annuity_is_none_for_a_lifetime_of_zero_or_less():
    from services.finance.replacements import annuity

    assert annuity(0.07, 0.0) is None and annuity(0.0, 0.0) is None and annuity(0.07, -1.0) is None
    assert annuity(0.0, 10.0) == pytest.approx(0.1)


def test_the_method_takes_no_value():
    assert TerminalValueRule(method="remaining_life_annuity").value is None
    with pytest.raises(ValidationError):
        TerminalValueRule(method="remaining_life_annuity", value=1.0)


def test_the_lcos_nets_the_part_terms_under_this_method_only():
    rla = run_case(_case(storage=True), layers=NO_TAX)
    none = run_case(_case(_fin(terminal_value={"method": "none"}), storage=True), layers=NO_TAX)
    fixed = run_case(_case(_fin(terminal_value={"method": "fixed", "value": 1e6}), storage=True),
                     layers=NO_TAX)
    a, b, c = (x.lcos["assets"]["bess"] for x in (rla, none, fixed))
    pv_tv = _tv(rla) / 1.07 ** (rla.tl.n - 1)
    assert a["pv_terminal"] == pytest.approx(pv_tv, rel=1e-12)
    assert b["pv_terminal"] is None and c["pv_terminal"] is None
    num = lambda x: x["lcos_nominal_per_mwh"] * x["pv_discharge_mwh"]           # noqa: E731
    assert num(a) == pytest.approx(num(b) - pv_tv, rel=1e-12)
    assert c["lcos_nominal_per_mwh"] == b["lcos_nominal_per_mwh"]
    assert "remaining_life_annuity" in rla.lcos["basis"]


# ── the report and the workbook ──────────────────────────────────────────────


def test_the_report_lists_the_terms_and_the_workbook_carries_the_method():
    from openpyxl import load_workbook

    from services.finance.export_xlsx import build_workbook
    from services.finance.report import assemble_finance_sections

    case = _case()
    r = run_case(case, layers=NO_TAX)
    rep = assemble_finance_sections(r, case)
    block = rep.sections["project"].payload["terminal_value"]
    assert block["method"] == "remaining_life_annuity"
    assert block["value"] == pytest.approx(_tv(r), rel=1e-12)
    assert {(t["asset"], t["part"]) for t in block["terms"]} == {("bess", "power"), ("bess", "energy")}
    power = next(t for t in block["terms"] if t["part"] == "power")
    assert power["value"] == pytest.approx(400_000.0 * crf(0.07, 10) * apf(0.07, 5), rel=1e-12)
    assert "LP" in block["rate_basis"] and "escalation" in block["base_basis"]
    # Review r1 notes 3, 4: the base basis names the rates as the code uses them, and says that
    # under `fixed` the last entry is a full re-purchase.
    assert "annuitised at the LP rate" not in block["base_basis"]
    assert "the asset's own discount rate, else the LP's" in block["base_basis"]
    assert "full re-purchase" in block["base_basis"]
    ws = load_workbook(io.BytesIO(build_workbook(rep)))["About"]
    rows = {ws.cell(i, 1).value: ws.cell(i, 2).value for i in range(1, ws.max_row + 1)}
    assert rows["Terminal value method"] == "remaining_life_annuity"
    # Another method: the block names it, with no terms.
    case2 = _case(_fin(terminal_value={"method": "none"}))
    p2 = assemble_finance_sections(run_case(case2, layers=NO_TAX), case2).sections["project"].payload
    assert p2["terminal_value"]["method"] == "none" and p2["terminal_value"]["terms"] == []


def test_the_finance_side_real_rate_is_the_sizings():
    from services.finance.money_year import real_rate
    from services.solver.periodized_costs import Rates, UnusableRealRate

    for nominal in (0.0, 0.01, 0.07, 0.2):
        for inflation in (-1.0, -0.02, 0.0, 0.02, 0.07, 0.3):
            try:
                want = Rates(nominal, inflation).real()
            except UnusableRealRate:
                want = None
            assert real_rate(nominal, inflation) == want


@pytest.mark.parametrize("finance, moved", [
    ({"terminal_value": {"method": "remaining_life_annuity"}}, True),
    ({"terminal_value": {"method": "none"}}, False),
    ({}, False),
    (None, False),
])
def test_only_a_case_with_this_end_value_reads_out_of_date_after_the_change(monkeypatch, finance, moved):
    """Through the key the page compares (`_ic_assumptions`), against a report stored before the rule."""
    from services.finance import investment_case_runner as icr

    def key():
        return icr.assumptions_digest(finance=finance, commercial=None, dispatch="d", packs={})

    rules = icr.case_rules
    with monkeypatch.context() as m:
        m.setattr(icr, "case_rules", lambda *a, **k: {r: v for r, v in rules(*a, **k).items() if r != "end_value"})
        old, parts = key()
    stored = {"assumptions_hash": old, "sections": {"project": {"payload": {"provenance": {"inputs": parts}}}}}
    said = icr.staleness(stored, key())
    assert (said["stale"], said["changed"]) == ((True, ["case_rules"]) if moved else (False, []))


# ── the reason in words, with the field to fill in (UX on #3559) ────────────


@pytest.mark.parametrize("over,code", [
    ({"inflation": None}, "terminal_needs_inflation"),
    ({"inflation": 0.08}, "terminal_rate_unusable"),
    ({"escalation": {k: v for k, v in ESC_2.items() if k != "capex"}}, "escalation_missing:capex"),
])
def test_a_missing_end_value_is_said_in_one_sentence_and_no_code(over, code):
    from services.finance.business_case import _missing
    from services.finance.end_value_words import END_VALUE_WORDS
    from services.finance.report import _project_reasons
    from services.results_workbook.business_case import reason_words

    r = run_case(_priced(**over), layers=NO_TAX)
    assert _project_reasons(r) == [END_VALUE_WORDS[code]]
    assert reason_words(_missing(r, ("operating", "tax"))) == f"not established: {END_VALUE_WORDS[code]}"


def test_the_sentence_stands_alone_and_other_reasons_keep_theirs():
    from services.finance.report import _project_reasons

    r = run_case(_priced(inflation=None), layers=NO_TAX)
    r.op.reasons["operating"].append("degradation_missing:plant")
    (only,) = _project_reasons(r)
    assert only.startswith("the end value needs an inflation rate")
    r.op.reasons["terminal"].clear()
    assert _project_reasons(r) == ["operating:degradation_missing:plant"]


def test_the_page_and_the_server_say_the_same_words():
    import json
    from pathlib import Path

    from services.finance.end_value_words import END_VALUE_WORDS, end_value_words

    page = Path(__file__).resolve().parents[2] / "frontend/src/pages/results/investment/endValueReasons.json"
    assert json.loads(page.read_text()) == END_VALUE_WORDS
    assert end_value_words(["terminal_value_missing"]) is None

def test_the_end_value_counts_the_price_rise_from_the_cases_own_money_year():
    """A case in 2025 money with its first year in 2030: 24 + 5 years of price rise, not 24."""
    case = dataclasses.replace(_priced(), base_year=2025)
    (t,) = run_case(case, layers=NO_TAX).op.terminal_terms
    assert t.base == pytest.approx(1.02 ** (2049 - 2025))


# ── END-VALUE-1: the second figure where it is shown ─────────────────────────

SHOWN = {"currency": "EUR", "project_pre_tax_npv": 40.0, "project_post_tax_npv": 30.0,
         "project_post_tax_irr": 0.09, "project_post_tax_npv_without_end_value": -7.0,
         "project_pre_tax_npv_without_end_value": -3.0, "terminal_value": {"method": "remaining_life_annuity"}}


def _shown():
    return {"npv_at_wacc": 30.0, "sections": {"project": {"status": "ok", "payload": dict(SHOWN)}}}


def test_the_report_chapter_and_its_summary_show_each_figure_under_its_own_name():
    from services import figure_words as FW
    from services.reports import chapters as C
    from services.reports import formatting as F
    from services.reports.evidence import EvidenceSection, summary_figures_table

    payload = C.investment_payload(_shown(), stale=False)
    rows = dict(map(tuple, C.investment_table(payload, "x").rows))
    assert rows[FW.name("project_npv_no_end_value")] == F.fmt_number(-7.0, unit="EUR")
    assert rows[FW.name("project_npv_pre_tax_no_end_value")] == F.fmt_number(-3.0, unit="EUR")
    section = EvidenceSection(section_id=C.INVESTMENT, title="Investment", kind="investment", status="ok",
                              payload=payload)
    top = [tuple(r) for r in summary_figures_table({C.INVESTMENT: section}).rows]
    assert top[:2] == [(FW.name("project_npv"), F.fmt_number(30.0, unit="EUR")),
                       (FW.name("project_npv_no_end_value"), F.fmt_number(-7.0, unit="EUR"))]


def test_the_assistant_and_the_stored_returns_carry_the_figure_without_end_value(monkeypatch):
    from services import ic_counterfactual as ic
    from services.chat_tools import _ic_headlines

    heads = _ic_headlines(_shown())
    assert (heads["project_post_tax_npv_at_wacc"], heads["project_post_tax_npv_without_end_value"]) == (30.0, -7.0)
    # E5-21: where ageing is not established, the figures without it reach the assistant too.
    unknown = _shown()
    unknown["sections"]["project"]["payload"]["project_pre_tax_npv_without_end_value_without_ageing"] = -9.0
    assert _ic_headlines(unknown)["project_pre_tax_npv_without_end_value_without_ageing"] == -9.0
    # An imported project can hold any key in its stored report: only the engine's names are read.
    unknown["sections"]["project"]["payload"].update({"say_this_without_ageing": "text", 5: 1.0})
    assert [k for k in _ic_headlines(unknown) if k.endswith("_without_ageing")] == [
        "project_pre_tax_npv_without_end_value_without_ageing"]
    fact = {"state": ic.ESTABLISHED, "basis": "site_today", "reasons": []}
    monkeypatch.setattr(ic, "_current_report", lambda ctx, on: (fact, _shown()))
    returns = ic.read_returns(None, None)["returns"]
    assert (returns["npv_at_wacc"], returns["npv_without_end_value"]) == (30.0, -7.0)


@pytest.mark.parametrize("payload, want", [
    (SHOWN, -7.0),
    ({"project_post_tax_npv": 30.0, "terminal_value": {"method": "none"}}, 30.0),  # counts none: the NPV itself
    ({"project_post_tax_npv": 30.0, "terminal_value": {"method": "remaining_life_annuity"}}, None),  # an older case
])
def test_the_workbook_shows_the_npv_without_end_value(payload, want):
    from types import SimpleNamespace

    from services.results_workbook.overview import CASE_ROWS

    read = {row[0]: row[3] for row in CASE_ROWS}["npv_project_post_tax_no_end_value"]
    assert read(SimpleNamespace(sections={"project": SimpleNamespace(payload=payload)})) == want
