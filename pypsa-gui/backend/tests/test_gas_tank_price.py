# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""GAS-TANK-PRICE-1 (owner): the cost of a gas tank, by hand from its published points."""

from __future__ import annotations

import pytest

from services import gas_tank_price as P


@pytest.mark.parametrize(
    "volume, by_hand",
    [
        # 0.6 M€ x 128.75 / 107.78; 45 MSEK / 8.8503 x 128.75 / 98.05; 11 x 128.75 / 100.23;
        # 35 MUSD / 1.1235 x 128.75 / 100.
        (55.0, 0.7167e6),
        (500.0, 6.6766e6),
        (1400.0, 14.130e6),
        (4000.0, 40.109e6),
    ],
)
def test_the_curve_goes_through_each_published_cost_in_the_euros_of_2025(
    volume, by_hand
):
    usable = volume * 6.172 * 255 / 318
    assert P.volume_m3(usable) == pytest.approx(volume)
    assert P.cost(usable) == pytest.approx(by_hand, rel=1e-4)


def test_between_two_points_the_line_is_straight_on_log_axes():
    """The geometric mean of two sizes costs the geometric mean of their costs."""
    middle = (500.0 * 1400.0) ** 0.5 * 6.172 * 255 / 318
    assert P.cost(middle) == pytest.approx((6.6766e6 * 14.130e6) ** 0.5, rel=1e-4)


def test_the_tank_of_72_h_at_40_mw():
    """40 MW / 41 % x 72 h = 7,024 MWh: 1,419 m³, 642 t, 14.3 M€ (GK finance)."""
    usable = 40.0 / 0.41 * 72.0
    assert P.volume_m3(usable) == pytest.approx(1419, abs=1)
    assert P.tonnes_full(usable) == pytest.approx(642, abs=1)
    assert P.cost(usable) == pytest.approx(14.3e6, abs=0.05e6)
    assert P.seveso_level(usable) == 2


def test_no_price_outside_the_published_sizes():
    low, high = P.priced_mwh()
    assert (low, high) == (pytest.approx(272, abs=1), pytest.approx(19_797, abs=5))
    assert P.cost(low) and P.cost(high)
    assert P.cost(low * 0.99) is None and P.cost(high * 1.01) is None


@pytest.mark.parametrize(
    "tonnes, level", [(49.9, 0), (50.0, 1), (199.9, 1), (200.0, 2)]
)
def test_the_seveso_level_counts_the_full_tank(tonnes, level):
    assert P.seveso_level(tonnes * 49.1 / 3.6 * 255 / 318 * (1 + 1e-12)) == level
