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
