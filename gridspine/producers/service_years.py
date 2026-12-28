"""In which investment periods an asset of a saved project is in service, as the app's solve has it."""

import math

import pandas as pd


def _assumed_life(n) -> float:
    """
    The years the solve took for an asset without an entered lifetime (the app's `period_utils.assumed_life`): 25
    where the project file holds no number above 0.
    """
    try:
        years = float((n.meta or {}).get("assumed_lifetime"))
    except (TypeError, ValueError, OverflowError):
        return 25.0
    return years if 0 < years < math.inf else 25.0


def in_service(n, component: str, period) -> pd.Series:
    """
    Which assets of ``component`` are in service in ``period`` (the app's `period_utils.active_assets`). One without a
    build year is in service from the first period, and one with an upfront cost and no lifetime for the years the solve
    assumed. PyPSA's own `get_active_assets` takes the year 0 and the endless lifetime as entered.
    """
    c = n.c[component]
    df = c.static
    if "build_year" not in df.columns or df.empty:
        return c.get_active_assets(period)

    def years(attr, default):
        if attr not in df.columns:
            return pd.Series(default, index=df.index)
        return pd.to_numeric(df[attr], errors="coerce").astype(float)

    built, life = years("build_year", 0.0), years("lifetime", math.inf)
    cost = years("overnight_cost", math.nan)
    priced = cost.notna() & (cost != 0)
    entered = (life > 0) & (life < math.inf)
    life = life.where(entered, priced.map({True: _assumed_life(n), False: math.inf}))
    start = built.where(
        (built > 0) & (built < math.inf), float(min(n.investment_periods))
    )
    on = (start <= period) & (period < start + life)
    return on & df["active"].astype(bool) if "active" in df.columns else on


def in_service_by_hour(n, component: str) -> pd.DataFrame:
    """PyPSA's `get_activity_mask`, by the rule of `in_service`."""
    c = n.c[component]
    mask = c.get_activity_mask()
    if not c.has_investment_periods or c.static.empty:
        return mask
    by_period = {p: in_service(n, component, p) for p in n.investment_periods}
    rows = pd.DataFrame(by_period).T.reindex(mask.index.get_level_values(0))
    return rows.set_axis(mask.index).reindex(columns=mask.columns).astype(bool)
