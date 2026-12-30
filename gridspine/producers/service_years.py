"""
The years an element of a solved project is in service, as the app's solve
takes them (its `period_utils.in_service`). PyPSA's own mask takes a build year
of 0 and an endless lifetime as entered.
"""

import math

import pandas as pd

#: The rule below, as a run records it. A run without one read the years by PyPSA's own mask.
YEARS_RULE = 1


def assumed_life(n) -> float:
    """
    The years the solve took for an asset without an entered lifetime (the app's `period_utils.assumed_life`): 25
    where the project file holds no number above 0.
    """
    try:
        years = float((n.meta or {}).get("assumed_lifetime"))
    except (TypeError, ValueError, OverflowError):
        return 25.0
    return years if 0 < years < math.inf else 25.0


def start_and_life(n, static: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """
    The first year in service of each row of ``static`` and its years of life. One without a build year is in service
    from the first period, and one with an upfront cost and no lifetime for the years the solve assumed.
    """

    def numbers(column, without):
        if column not in static.columns:
            return pd.Series(without, index=static.index)
        return pd.to_numeric(static[column], errors="coerce").astype(float)

    built, life, cost = (
        numbers("build_year", 0.0),
        numbers("lifetime", math.inf),
        numbers("overnight_cost", math.nan),
    )
    life = life.where((life > 0) & (life < math.inf), math.inf)
    life = life.mask((life == math.inf) & cost.notna() & (cost != 0), assumed_life(n))
    start = built.where(
        (built > 0) & (built < math.inf), float(min(n.investment_periods))
    )
    return start, life


def in_service(n, static: pd.DataFrame, period) -> pd.Series:
    """Which rows of ``static`` are built and not retired in ``period`` (``start_and_life``)."""
    start, life = start_and_life(n, static)
    return (start <= period) & (period < start + life)


def activity_mask(n, component: str) -> pd.DataFrame:
    """PyPSA's ``get_activity_mask`` with these years: snapshots by elements, True where in service."""
    static, mask = n.c[component].static, n.c[component].get_activity_mask()
    if (
        static.empty
        or "build_year" not in static.columns
        or not isinstance(n.snapshots, pd.MultiIndex)
    ):
        return mask
    on = static["active"].astype(bool)
    rows = pd.DataFrame(
        {p: in_service(n, static, p) & on for p in n.investment_periods}
    ).T
    return rows.loc[n.snapshots.get_level_values(0), mask.columns].set_axis(n.snapshots)
