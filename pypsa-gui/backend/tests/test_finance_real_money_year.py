"""The real LCOE and LCOS are in the money of the base year (E5-19, owner decision REAL-LCOE-1)."""

import dataclasses
from datetime import date

import pytest

from services.finance.engine import run_case
from tests import test_finance_basis_and_lcos as B
from tests.test_finance_engine import LAYER, _case

INFLATION = 0.02


def _base_year(case, year):
    """The same nominal cash, its money called the money of another year."""
    back = {
        cls: (1.0 + g) ** (year - case.base_year)
        for cls, g in case.inputs.escalation.items()
    }
    assert set(back.values()) == {1.0}, "the hand case has no escalation"
    return dataclasses.replace(case, base_year=year)


@pytest.mark.parametrize("year", [2029, 2030, 2032])
def test_the_real_lcoe_is_the_price_that_inflation_carries_to_the_nominal_one(year):
    """Sold at p in base-year money and raised by inflation each year from the base year,
    the energy is worth what it is worth at the nominal LCOE."""
    r = run_case(_base_year(_case(), year), layers=LAYER)
    m = r.metrics
    energy = r.lcoe_inputs["energy_mwh"]
    years = range(2030, 2030 + len(energy))
    at_nominal = sum(
        m["lcoe_nominal_per_mwh"] * e / 1.09**k for k, e in enumerate(energy)
    )
    at_real = sum(
        m["lcoe_real_per_mwh"] * (1 + INFLATION) ** (y - year) * e / 1.09**k
        for k, (y, e) in enumerate(zip(years, energy))
    )
    assert at_real == pytest.approx(at_nominal, rel=1e-12)


def test_two_years_from_close_to_base_year_are_two_years_of_inflation():
    close, later = (
        run_case(_base_year(_case(), y), layers=LAYER).metrics for y in (2030, 2032)
    )
    assert later["lcoe_real_per_mwh"] == pytest.approx(
        close["lcoe_real_per_mwh"] * 1.02**2, rel=1e-12
    )
    for same in ("lcoe_nominal_per_mwh", "equity_post_tax_npv", "equity_post_tax_irr"):
        assert later[same] == close[same]


def test_the_storage_cost_follows_per_asset_and_in_total():
    r = run_case(B._case(), layers=LAYER)
    want = B._hand_lcos(real_infl=INFLATION) * 1.02  # closed 2030, base year 2031
    assert r.lcos["assets"]["bess"]["lcos_real_per_mwh"] == pytest.approx(want)
    assert r.metrics["lcos_real_per_mwh"] == pytest.approx(want)
    assert r.case.inputs.financial_close == date(2030, 1, 1)


def test_a_case_in_constant_money_keeps_one_figure():
    fin = {"price_basis": "real", "inflation": INFLATION}
    m = run_case(_base_year(_case(fin_over=fin), 2032), layers=LAYER).metrics
    assert m["lcoe_real_per_mwh"] == m["lcoe_nominal_per_mwh"]
