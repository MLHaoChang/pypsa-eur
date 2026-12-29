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


def typed_close_kept(fin, tl) -> bool:
    """Whether the first investment keeps the money of the year typed as financial close although the
    axis pays it a year earlier (engine check E5-12): the costs are stated in that year's money and no
    `capex` growth rate moves them. That rate was never needed, so its absence refuses nothing."""
    return (
        fin.financial_close.year > tl.y0
        and fin.financial_close.year == tl.base_year
        and fin.escalation.get("capex") is None
    )


def first_instalments(fin, tl) -> tuple[tuple[int, float | None], ...]:
    """(year, money paid per unit of the case's first investment) per construction year: the phasing
    share moved from the case's money (`Timeline.base_year`, in which every overnight cost is stated)
    to the year it is paid, at the `capex` growth rate, as a later stage and a replacement are (engine
    check E5-24). None without that rate, unless the two years agree. The assets keep their cost in the
    case's money, so nothing is moved twice."""
    rate = 0.0 if typed_close_kept(fin, tl) else fin.escalation.get("capex")
    return tuple(
        (y, in_money_of(share, tl.base_year, y, rate))
        for y, share in zip(tl.construction_years or [tl.y0], fin.capex_phasing)
    )


def first_investment_factor(fin, tl) -> float | None:
    """The money paid for the first investment per unit of its cost in the case's money; None when an
    instalment is not established."""
    paid = [v for _y, v in first_instalments(fin, tl)]
    return None if None in paid else float(sum(paid))
