"""
US fuel cell credit and clean hydrogen credit (task 92, sites in the United States).

Law, opened 31 December 2026:
- Pub. L. 119-21 §70513(f), new 26 U.S.C. §48E(j): for qualified fuel cell property "the applicable
  percentage shall be 30 percent and such percentage shall not be increased or otherwise adjusted
  by any other provision of this section"; §70513(g)(4): for "property the construction of which
  begins after December 31, 2025".
- Pub. L. 119-21 §70511: "Section 45V(c)(3)(C) is amended by striking ``January 1, 2033'' and
  inserting ``January 1, 2028''" (a facility "the construction of which begins before").
"""
from __future__ import annotations

from datetime import date

import pytest

from models.finance import Incentive
from services.finance.case import AssetFinance
from tests.test_finance_incentives import US, _case, _run

BASIS = 1.1e6     # 1,000,000 installed plus 10 % contingency


def _one(kind, carrier, *, start, cod=None, pwa=True, rate=None, feoc=False):
    asset = AssetFinance("x", "Link", 1_000_000.0, 40.0, carrier=carrier)
    cod = cod or date(start.year + 1, 6, 1)
    inc, tl = _run(_case([Incentive(kind=kind, rate=rate, feoc_flag=feoc)], carrier=carrier,
                         start=start, close=start, cod=cod, pwa=pwa, assets=(asset,),
                         energy={"x": 1000.0}))
    return inc, tl


@pytest.mark.parametrize("carrier", ["fuel cell", "H2 Fuel Cell"])
@pytest.mark.parametrize("pwa", [True, False, None])
def test_a_fuel_cell_takes_30_percent_whatever_the_wage_rules(carrier, pwa):
    inc, _ = _one("itc", carrier, start=date(2026, 1, 1), pwa=pwa)
    assert inc.established(), inc.reasons
    assert inc.itc_amount == pytest.approx(0.30 * BASIS)
    assert inc.itc_assets == ("x",)
    assert "48E(j)" in inc.sources["fuel_cell_itc"] and "70513(f)" in inc.sources["fuel_cell_itc"]
    assert "fuel_cell_cap_of_section_48_not_confirmed_not_applied" in inc.flags
    assert "itc_bonus_adders_not_modelled" not in inc.flags


def test_a_fuel_cell_begun_by_31_december_2025_is_not_established():
    inc, _ = _one("itc", "fuel cell", start=date(2025, 12, 31), feoc=None)
    assert not inc.established() and inc.itc_amount == 0
    assert "fuel_cell_itc_construction_not_after_2025-12-31:0:itc:x" in inc.reasons


def test_a_stated_rate_on_a_fuel_cell_is_kept_and_the_phase_out_and_feoc_apply():
    inc, _ = _one("itc", "fuel cell", start=date(2026, 3, 1), rate=0.10)
    assert inc.itc_amount == pytest.approx(0.10 * BASIS)
    inc, _ = _one("itc", "fuel cell", start=date(2034, 2, 1))
    assert inc.itc_amount == pytest.approx(0.30 * BASIS * 0.75)
    inc, _ = _one("itc", "fuel cell", start=date(2026, 3, 1), feoc=True)
    assert inc.established() and inc.itc_amount == 0
    assert "incentive_ineligible:0:itc:feoc" in inc.flags
    inc, _ = _one("itc", "fuel cell", start=date(2026, 3, 1), feoc=None)
    assert "feoc_flag_missing:0:itc" in inc.reasons


def test_a_production_credit_on_a_fuel_cell_is_not_established():
    inc, _ = _one("ptc", "fuel cell", start=date(2026, 3, 1))
    assert not inc.established() and inc.ptc.sum() == 0
    assert "fuel_cell_ptc_not_established:0:ptc:x" in inc.reasons


def test_a_fuel_cell_beside_a_battery_keeps_each_rate():
    fc = AssetFinance("x", "Link", 1_000_000.0, 40.0, carrier="fuel cell")
    bess = AssetFinance("bess", "StorageUnit", 2_000_000.0, 40.0, carrier="battery")
    start = date(2026, 3, 1)
    inc, _ = _run(_case([Incentive(kind="itc", feoc_flag=False)], start=start, close=start,
                        cod=date(2027, 6, 1), pwa=False, assets=(fc, bess),
                        energy={"x": 1000.0, "bess": 0.0}))
    assert inc.established(), inc.reasons
    assert inc.itc_amount == pytest.approx(0.30 * BASIS + 0.06 * 2 * BASIS)


# ── clean hydrogen (§45V) ────────────────────────────────────────────────────


@pytest.mark.parametrize("start,eligible", [(date(2027, 12, 31), True), (date(2028, 1, 1), False),
                                            (date(2030, 5, 1), False)])
def test_the_hydrogen_credit_ends_for_construction_from_1_january_2028(start, eligible):
    inc, tl = _one("ptc", "electrolysis", start=start, rate=20.0)
    assert inc.established(), inc.reasons
    assert "45V(c)(3)(C)" in inc.sources["clean_hydrogen_credit"]
    if eligible:
        # A stated 20 USD per MWh of the asset's energy, 10 years, at 2 % a year.
        want = [20.0 * 1000.0 * 1.02 ** k for k in range(10)]
        c = tl.index(tl.cod_year)
        assert list(inc.ptc[c:c + 10]) == pytest.approx(want)
        assert inc.ptc.sum() == pytest.approx(sum(want))
        assert "hydrogen_credit_rate_stated" in inc.flags
    else:
        assert inc.ptc.sum() == 0
        assert ("incentive_ineligible:0:ptc:hydrogen_construction_begins_before_2028-01-01:x"
                in inc.flags)


def test_the_hydrogen_credit_without_a_stated_rate_is_not_established():
    inc, _ = _one("ptc", "electrolysis", start=date(2026, 3, 1))
    assert not inc.established() and "input_missing:hydrogen_credit_rate:0:ptc" in inc.reasons
    late, _ = _one("ptc", "electrolysis", start=date(2028, 3, 1))
    assert late.established() and late.ptc.sum() == 0       # after the date nothing is missing


def test_an_investment_credit_on_electrolysis_stays_ineligible():
    inc, _ = _one("itc", "electrolysis", start=date(2026, 3, 1))
    assert inc.established() and inc.itc_amount == 0
    assert "incentive_ineligible:0:itc:technology:x" in inc.flags


def test_the_pack_rows_carry_the_law():
    fc, h2 = US.rule("fuel_cell_itc"), US.rule("clean_hydrogen_credit")
    assert fc.status == "ok" and h2.status == "ok"
    assert fc.value == {"rate": 0.30, "construction_begins_after": "2025-12-31"}
    assert h2.value["construction_begins_before"] == "2028-01-01"
    assert h2.value["usd_per_kg"] == 0.60 and h2.value["term_years"] == 10
    assert h2.value["applicable_percentage_by_kg_co2e_per_kg"] == [
        {"from": 2.5, "to": 4.0, "share": 0.20}, {"from": 1.5, "to": 2.5, "share": 0.25},
        {"from": 0.45, "to": 1.5, "share": 0.334}, {"from": 0.0, "to": 0.45, "share": 1.0}]
    assert "70511" in h2.source and "70513(f)" in fc.source
    tech = US.rule("clean_electricity_technology").value
    assert tech["fuel_cell"] == ["fuel cell", "H2 Fuel Cell"]
    assert tech["clean_hydrogen"] == ["electrolysis"] and "electrolysis" not in tech["not_qualifying"]
