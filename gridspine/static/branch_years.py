"""
The years a campus's transformers and cables are in service.

A branch with a ``build_year`` in the campus file is in service in period ``p``
when ``build_year <= p < build_year + lifetime``, as PyPSA's
``get_active_assets`` counts it. ``at_period`` puts a campus into one period:
its net then has every other branch out of service, like one that stands open,
and no relay of such a branch.

``needs_period`` stops a calculation on a campus that has such years and is in
no period: it would count a branch that is not built yet.
"""

import copy
import dataclasses

from gridspine.schema.contracts import ContractError


def in_service(years, period) -> bool:
    """Whether a branch with ``years`` = ``(build year, years of life)`` stands in ``period``."""
    build, life = years
    return build <= period < build + life


def outside(campus, period) -> frozenset:
    """The names of the transformers and cables that are not in service in ``period``."""
    return frozenset(
        b for b, years in campus.branch_years.items() if not in_service(years, period)
    )


def not_there(campus) -> dict:
    """``{branch: years}`` of the branches the period of ``campus`` leaves out, for a text that names them."""
    if campus.period is None:
        return {}
    return {b: campus.branch_years[b] for b in sorted(outside(campus, campus.period))}


def years_text(years) -> str:
    """``from 2040``, ``until 2035`` or ``2030 to 2035``: the years a branch is in service, the end not included."""
    build, life = years
    end = "" if life == float("inf") else f"{build + life:g}"
    if not build:
        return f"until {end}" if end else "always"
    return f"{build} to {end}" if end else f"from {build}"


def at_period(campus, period):
    """
    A copy of ``campus`` in ``period`` (module docstring); ``campus`` itself,
    which is not changed, where no branch has years or it is there already.
    """
    if not campus.branch_years or campus.period == period:
        return campus
    if campus.period is not None:
        raise ContractError(f"{campus.name} is in period {campus.period}, not {period}")
    out = outside(campus, period)
    new = dataclasses.replace(
        campus,
        net=copy.deepcopy(campus.net),
        period=int(period),
        relays=campus.relays[~campus.relays["branch"].astype(str).isin(out)],
    )
    for table in ("trafo", "line"):
        t = new.net[table]
        known = t["name"].astype(str).isin(campus.branch_years)
        t.loc[known, "in_service"] = ~t.loc[known, "name"].astype(str).isin(out)
    return new


def per_period(campus, periods) -> dict:
    """``{period: the campus in it}``."""
    return {p: at_period(campus, p) for p in periods}


def differs(campus, periods) -> bool:
    """Whether a period of ``periods`` leaves a branch out."""
    return any(outside(campus, p) for p in periods)


def needs_period(campus) -> None:
    """Refuse a campus whose branches have years and that is in no period."""
    if campus.branch_years and campus.period is None:
        raise ContractError(
            f"{campus.name}: transformers and cables have build years, so this "
            "calculation needs the period it is for"
        )
