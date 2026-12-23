# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""IRR-NOTE-1: an IRR that hangs on a very small first payment is marked (finance ruling)."""

import numpy as np
import pytest
from scipy.optimize import brentq

from services.finance.irr_note import first_year_irr, note
from services.finance.metrics import irr


def _case(first, year1):
    """100 invested, `first` of it now and the rest in year 4, which then earns 16 a year. The
    first payment earns `year1` in its first year and 0.5 after that."""
    cash = np.array([-first, year1, 0.5, 0.5, 16 - (100 - first)] + [16.0] * 20)
    investment = np.array([first, 0, 0, 0, 100 - first] + [0.0] * 20)
    return cash, investment, irr(cash)[0]


def _npv(rate, cash):
    return sum(c / (1 + rate) ** t for t, c in enumerate(cash))


def test_a_tiny_payment_with_a_large_first_year_is_marked():
    cash, investment, value = _case(3, 30)
    found = first_year_irr(cash, investment, value)
    assert found["first_payment_share"] == pytest.approx(0.03)
    left = found["irr_without_first_year"]
    # 899 % with the first year, 18 % without.
    assert value == pytest.approx(8.99, abs=0.01) and left == pytest.approx(
        0.18, abs=0.001
    )
    assert _npv(left, [-3, 0, 0.5, 0.5, -81] + [16] * 20) == pytest.approx(0, abs=1e-6)


def test_the_same_payment_with_even_cash_is_not():
    assert first_year_irr(*_case(3, 0.5)) is None


@pytest.mark.parametrize("first, marked", [(9.9, True), (10.1, False)])
def test_the_share_limit(first, marked):
    cash, investment, value = _case(first, 60)
    left = irr(np.where(np.arange(len(cash)) == 1, 0.0, cash))[0]
    assert value - left > 0.25 * value  # so only the share decides
    assert (first_year_irr(cash, investment, value) is not None) is marked


@pytest.mark.parametrize("fall, marked", [(0.24, False), (0.26, True)])
def test_the_fall_limit(fall, marked):
    """The first year's cash that makes the IRR fall by just this share without it."""
    left = _case(3, 0)[2]

    def gap(year1):
        return 1 - left / _case(3, year1)[2] - fall

    year1 = brentq(gap, 1, 14)
    assert (first_year_irr(*_case(3, year1)) is not None) is marked


def test_no_irr_left_is_marked():
    """Without the first year the cash never turns positive."""
    found = first_year_irr([-1.0, 5.0, -19.0], [1, 0, 19], 3.0)
    assert found["irr_without_first_year"] is None
    assert note(found, 3.0, npv_established=False) == (
        "The first payment is 5.0 % of all investment. Without the first year's cash "
        "there would be no IRR instead of 300.0 %."
    )


@pytest.mark.parametrize("value", [None, -0.05, 0.0])
def test_only_an_irr_above_zero(value):
    cash, investment, _ = _case(3, 30)
    assert first_year_irr(cash, investment, value) is None


def test_the_words():
    found = {"first_payment_share": 0.03, "irr_without_first_year": 0.09}
    assert note(found, 0.24, npv_established=True) == (
        "The first payment is 3.0 % of all investment. Without the first year's cash the IRR "
        "would be 9.0 % instead of 24.0 %. The net present value is the better guide."
    )
    assert "net present value" not in note(found, 0.24, npv_established=False)
