"""What the finance step pays for a first purchase beyond its cost, as a yearly cost for the sizing (issue 08).

The sizing's yearly cost of an investment is its cost in the case's money, as if paid one year before its first
year of service. The finance step adds the contingency and pays in other years: the first stage by
`capex_phasing` from the financial close, a later stage `stage_capex_lead_years` before its start, each in its
payment year's money (`finance.money_year`). Both are one-time: replacements and the value at the end of the
study carry neither. So the difference is spread over the study's years, never over the asset's life, and is
never written into the network's stored costs, which the finance step reads."""

from __future__ import annotations

from services.finance.money_year import first_instalments, in_money_of
from services.finance.timeline import Timeline
from services.solver.periodized_costs import Rates, _annuity


def extra_share(fin, tl: Timeline, rates: Rates, start: int) -> float | None:
    """The one-time extra per unit of purchase cost of an asset that starts in `start`, in the case's money one
    year before that: 0.05 for a 5 % contingency paid in that year. None when finance cannot state it (no
    contingency given, or no `capex` growth rate for a payment in another year than the case's money)."""
    if fin.contingency_share is None:
        return None
    if start > tl.cod_year:
        year = start - fin.stage_capex_lead_years
        paid = [(year, in_money_of(1.0, tl.base_year, year, fin.escalation.get("capex")))]
    else:
        paid = first_instalments(fin, tl)
    if any(v is None for _y, v in paid):
        return None
    counted = start - 1
    worth = sum(v * (1.0 + rates.nominal) ** (counted - y) for y, v in paid)
    in_case_money = worth / (1.0 + rates.inflation) ** (counted - tl.base_year)
    return (1.0 + fin.contingency_share) * in_case_money - 1.0


def yearly_share(fin, tl: Timeline, rates: Rates, start: int) -> float | None:
    """`extra_share` as a yearly cost over the asset's operating years in the study, at the real rate."""
    extra = extra_share(fin, tl, rates, start)
    years = tl.cod_year + tl.analysis_years - start
    return None if extra is None or years < 1 else extra * _annuity(rates.real(), years)
