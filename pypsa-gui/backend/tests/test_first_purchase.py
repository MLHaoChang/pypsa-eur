"""Issue 08: contingency and payment years of a first purchase in the sizing, equal to the finance step's."""

from types import SimpleNamespace

import pytest

from services.finance.timeline import Timeline
from services.solver.first_purchase import extra_share, yearly_share
from services.solver.periodized_costs import Rates

RATES = Rates(0.07, 0.02)
REAL = 1.07 / 1.02


def _fin(contingency=0.0, phasing=(1.0,), lead=1, growth=0.02):
    return SimpleNamespace(
        contingency_share=contingency,
        capex_phasing=list(phasing),
        stage_capex_lead_years=lead,
        escalation={} if growth is None else {"capex": growth},
    )


def _tl(close=2029, start=2030, base=2030, years=20):
    return Timeline(y0=close, cod_year=start, base_year=base, analysis_years=years)


def test_one_payment_a_year_before_the_start_adds_nothing():
    assert extra_share(_fin(), _tl(), RATES, 2030) == pytest.approx(0.0, abs=1e-12)


def test_a_contingency_alone_is_its_own_share():
    assert extra_share(_fin(0.05), _tl(), RATES, 2030) == pytest.approx(0.05)


def test_an_instalment_a_year_earlier_costs_one_real_year():
    got = extra_share(_fin(0.05, (0.4, 0.6)), _tl(close=2028), RATES, 2030)
    assert got == pytest.approx(1.05 * (0.4 * REAL + 0.6) - 1.0)


def test_a_later_stage_uses_its_lead_and_not_the_phasing():
    fin = _fin(0.05, (0.4, 0.6), lead=1)
    assert extra_share(fin, _tl(close=2028), RATES, 2035) == pytest.approx(0.05)
    assert extra_share(_fin(0.0, (0.4, 0.6), lead=3), _tl(close=2028), RATES, 2035) == pytest.approx(REAL**2 - 1.0)
    assert extra_share(_fin(0.0, lead=0), _tl(), RATES, 2035) == pytest.approx(1 / REAL - 1.0)


def test_the_yearly_cost_repays_the_extra_over_the_study_and_not_the_asset_life():
    fin, tl = _fin(0.05), _tl(years=20)
    paid = yearly_share(fin, tl, RATES, 2030)
    assert sum(paid / REAL**k for k in range(1, 21)) == pytest.approx(0.05)
    later = yearly_share(fin, tl, RATES, 2040)
    assert sum(later / REAL**k for k in range(1, 11)) == pytest.approx(0.05)


def test_prices_that_grow_faster_than_inflation_count():
    got = extra_share(_fin(growth=0.05), _tl(), RATES, 2035)
    assert got == pytest.approx((1.05 / 1.02) ** 4 - 1.0)


def test_what_finance_cannot_state_is_unknown_and_not_zero():
    assert extra_share(_fin(None), _tl(), RATES, 2030) is None
    assert extra_share(_fin(growth=None), _tl(), RATES, 2030) is None
    assert yearly_share(_fin(None), _tl(), RATES, 2030) is None
    # Nothing to convert: the payment is in the case's own year.
    assert extra_share(_fin(growth=None), _tl(base=2029), RATES, 2030) is not None
