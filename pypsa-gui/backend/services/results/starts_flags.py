"""What an investment case says about its two plans when the site has process units (E1-30, part 2; finance ruling 23
December 2026): how far the solver's precision reaches, and which plant the site as it stands cannot run, and why.

The two costs the case compares come from two solves, each stopped within a gap of the best plan. The gaps, added
and in EUR over the years the case counts, say about how far the NPV could move; "about", since the NPV also counts
price growth, its own rate and tax."""

from __future__ import annotations

import math

import pandas as pd

from services.solver import process_uc, real_starts

PRECISION = "plan_precision_eur"
PRECISION_UNKNOWN = "plan_precision_unknown"
PRECISION_SHARED = "plan_precision_shared"
RELAXED = "plan_without_real_starts"
SITE_CHECK = "site_starts_check"
IDLE_LOAD = "site_plant_below_minimum"
IDLE_COST = "site_plant_not_run"


def _hours_on(n, unit: str) -> dict:
    """{period: hours the unit runs}; one period 0 on a network without investment periods. Read off the flow: a
    plan without real starts has no on and off."""
    flow = n.links_t.p0
    if unit not in flow.columns:
        return {}
    on = flow[unit].abs() > 1e-6 * max(1.0, float(n.links.at[unit, "p_nom"]))
    if isinstance(on.index, pd.MultiIndex):
        return on.groupby(level=0).sum().to_dict()
    return {0: int(on.sum())}


def _delivered(n, bus: str) -> dict:
    """{period: the mean load on a bus}."""
    loads = n.loads.index[n.loads["bus"] == bus]
    total = n.get_switchable_as_dense("Load", "p_set")[loads].sum(axis=1)
    if isinstance(total.index, pd.MultiIndex):
        return total.groupby(level=0).mean().to_dict()
    return {0: float(total.mean())}


def idle_flags(site, plan) -> list[str]:
    """A flag per process unit the site as it stands has and never runs in a period in which the plan does. Too small
    a delivery is a reason only where both ran with real starts and stops."""
    exact = not real_starts.is_relaxed(site)
    out = []
    for unit in process_uc.process_committable(site):
        if unit not in plan.links.index:
            continue
        there, here = _hours_on(plan, unit), _hours_on(site, unit)
        row = site.links.loc[unit]
        least = float(row["p_min_pu"]) * float(row["p_nom"]) * float(row["efficiency"])
        asked = _delivered(site, str(row["bus1"]))
        for period, hours in here.items():
            if hours or not there.get(period):
                continue
            code = (
                IDLE_LOAD
                if exact and asked.get(period, math.inf) < least
                else IDLE_COST
            )
            out.append(f"{code}:{unit}|{period}")
    return out


def check_flags(check: dict | None) -> list[str]:
    """What the check of the site as it stands with real starts and stops found: ``ok``, ``flagged`` or
    ``unverified``; none where no check ran."""
    if not check:
        return []
    # A flag stands also where part of the check found no answer.
    found = (
        "flagged"
        if check.get("flagged")
        else "ok"
        if check.get("status") == "ok"
        else "unverified"
    )
    return [f"{SITE_CHECK}:{found}"]


def reach(said) -> float | None:
    """How far the gaps can move the case's NPV, read back from its flags; None where that is not known or the site
    has no process unit."""
    for flag in said if isinstance(said, (list, tuple)) else ():
        code, _sep, eur = str(flag).partition(":")
        if code == PRECISION:
            try:
                got = float(eur)
            except ValueError:  # stored with the project: any text can stand here
                return None
            return got if math.isfinite(got) else None
    return None


def _modelled_years(n) -> float:
    """The years the plan's cost covers: a plan in periods covers their years, any other its hours."""
    if isinstance(n.snapshots, pd.MultiIndex):
        return float(n.investment_period_weightings["years"].sum())
    return float(n.snapshot_weightings["objective"].sum()) / 8760.0


def _gap_over(n, years: float | None) -> float | None:
    """The gap of the plan on ``n`` in EUR, over the ``years`` the case counts: the plan's cost covers the years it
    models, and each further year can be off by as much again. Not discounted, so it errs on the wide side."""
    eur = real_starts.gap_eur(n)
    if eur is None or years is None:
        return eur
    modelled = _modelled_years(n)
    if not (math.isfinite(modelled) and modelled > 0):
        return None
    return eur * max(1.0, float(years) / modelled)


def flags(
    n, baseline, years: float | None = None, *, shared: bool = False
) -> list[str]:
    """The flags of a case whose site has process units; none for any other case, or without a solved comparison.
    ``years``: how many years the case counts (`analysis_years`). ``shared``: the site's cost is split between
    several parties; a gap bounds the site's whole cost, not one party's part of it, so the case says that instead
    of a figure."""
    if baseline is None or not len(process_uc.process_committable(n)):
        return []
    if real_starts.is_relaxed(n):
        return [
            RELAXED,
            *check_flags(baseline.starts_check),
            *idle_flags(baseline.network, n),
        ]
    gaps = [_gap_over(n, years), _gap_over(baseline.network, years)]
    if None in gaps:
        said = [PRECISION_UNKNOWN]
    elif shared:
        said = [PRECISION_SHARED]
    else:
        said = [f"{PRECISION}:{sum(gaps):.0f}"]
    return said + idle_flags(baseline.network, n)
