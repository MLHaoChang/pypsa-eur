# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""One amount in another money year (owner decisions MONEY-YEAR-2 and MONEY-YEAR-3)."""

from __future__ import annotations


def in_money_of(
    v: float | None, money_year: int, to_year: int, rate: float | None
) -> float | None:
    """``v``, stated in ``money_year`` money, in ``to_year`` money at ``rate`` a year. The value itself
    when the years agree. A missing rate is not established (None), never 0 %."""
    if v is None or money_year == to_year:
        return v
    if rate is None:
        return None
    return v * (1.0 + rate) ** (to_year - money_year)


def real_rate(nominal: float, inflation: float) -> float | None:
    """The rate for amounts in constant money (Fisher), as the sizing's `Rates.real` gives it; None where the
    inflation leaves none (below 0 an annuity has no meaning). Without inflation it is the nominal rate."""
    if inflation == 0:
        return float(nominal)
    if not inflation > -1:
        return None
    rate = (1.0 + nominal) / (1.0 + inflation) - 1.0
    return rate if 0 <= rate < float("inf") else None
