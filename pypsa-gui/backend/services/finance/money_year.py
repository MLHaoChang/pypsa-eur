# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""One amount in another money year (owner decisions MONEY-YEAR-2 and MONEY-YEAR-3)."""

from __future__ import annotations

from dataclasses import dataclass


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


@dataclass(frozen=True)
class MoneyConversion:
    """One recorded cost of the case and what became of it. ``converted`` None = used as recorded, and
    ``note`` says why:

    * ``other_currency``: its currency is not the case's; read first, whatever its year;
    * ``no_money_year``: the cost records no money year (a person typed it, or its source states none);
    * ``no_currency``: its currency is not recorded;
    * ``no_case_year``: the case states no money year.

    On a converted cost ``note`` is None, or ``year_from_investment``: upkeep that records no year of its
    own, taken in the money year of the same asset's investment cost."""

    asset: str
    item: str
    amount: float
    currency: str | None
    money_year: int | None
    to_year: int | None
    rate: float | None = None
    converted: float | None = None
    note: str | None = None
    #: A cost in another currency: its unit price as the cost field shows it, and what it is per ("per kW").
    price: tuple[float, str] | None = None
    #: The operating template (period) a yearly amount belongs to; None when it holds in every one.
    period: str | None = None
