"""What an investment case says about its two plans when the site has process units (E1-30, part 2; finance ruling 23
December 2026): how far the solver's precision reaches, and which plant the site as it stands cannot run, and why.

The two costs the case compares come from two solves, each stopped within a gap of the best plan. The gaps, added
and in EUR, say about how far the NPV could move; "about", since the NPV also counts price growth, its own rate and
tax."""

from __future__ import annotations

import math

import pandas as pd

from services.solver import process_uc, real_starts

PRECISION = "plan_precision_eur"
RELAXED = "plan_without_real_starts"
SITE_CHECK = "site_starts_check"
IDLE_LOAD = "site_plant_below_minimum"
IDLE_COST = "site_plant_not_run"


def gap_eur(n) -> float | None:
    """The gap the plan on ``n`` was stopped at, in EUR; None where it is not known."""
    gap = real_starts.plan_record(n).get("reached_gap")
    cost = getattr(n, "objective", None)
    if gap is None or cost is None or not math.isfinite(float(cost)):
        return None
    return float(gap) * abs(float(cost))


def _hours_on(n, unit: str) -> dict:
    """{period: hours the unit runs}; one period 0 on a network without investment periods."""
    status = n.links_t.status
    if unit not in status.columns:
        return {}
    on = status[unit] > 0.5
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
    """A flag per plant the site as it stands has and never runs in a period in which the plan does."""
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
            code = IDLE_LOAD if asked.get(period, math.inf) < least else IDLE_COST
            out.append(f"{code}:{unit}|{period}")
    return out


def check_flags(check: dict | None) -> list[str]:
    """What the check of the site as it stands with real starts and stops found: ``ok``, ``flagged`` or
    ``unverified``; none where no check ran."""
    if not check:
        return []
    # A flag stands also where part of the check found no answer.
    found = "flagged" if check.get("flagged") else "ok" if check.get("status") == "ok" else "unverified"
    return [f"{SITE_CHECK}:{found}"]


def flags(n, baseline) -> list[str]:
    """The flags of a case whose site has process units; none for any other case, or without a solved comparison."""
    if baseline is None or not len(process_uc.process_committable(n)):
        return []
    if real_starts.is_relaxed(n):
        return [RELAXED, *check_flags(baseline.starts_check)]
    gaps = [gap_eur(n), gap_eur(baseline.network)]
    said = [] if None in gaps else [f"{PRECISION}:{sum(gaps):.0f}"]
    return said + idle_flags(baseline.network, n)


def precision_eur(case_flags) -> float | None:
    """The possible error a case's flags name, in EUR."""
    for flag in case_flags or ():
        code, _sep, value = str(flag).partition(":")
        if code == PRECISION:
            return float(value)
    return None
