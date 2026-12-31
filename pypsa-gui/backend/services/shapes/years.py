# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Shape "years and growth" (package A1, task 05): the expansion years, the growth of each energy type's load between
them, and the judged years of each stage.

It is read from what the project stores and keeps nothing of its own:

* **Stages.** The years are ``load_growth.effective_periods``, the periods the least-cost calculation solves. A site
  with one stage has one stage here too, in the year its time axis starts.
* **Judged years.** The list per stage of every year in which a check is made. Today it holds the stage's first year
  only, and each stage says so (``Stage.judged``); B2 adds the years in which load, units, connection or ageing could
  be hardest.
* **Growth.** One row per energy type and expansion year whose load is not the base load: the factor is the one the
  calculation scales the load with (``adequacy.demand.load_scale_factors``), so no rule is written twice. ``way``
  says how it is set: ``stays`` is a factor typed for the year (the load stays the same, then jumps), ``rate`` one that
  the stored rate per year gives. ``load_scalers_derived`` decides which, as ``load_growth`` says: a typed factor stays
  typed when it equals what a rate would give. ``even`` and ``own`` (``WAYS``) have no stored input yet.
* **Inside a stage** the load is that of the stage's first year (``FLAT``), so growth inside a stage is not judged.

* **Values by year** (``ByYear``, LIBRARY-YEARS-1): the place for a price, upkeep, efficiency or energy price that
  follows a projection per year. Nothing stores one yet, so the list is empty; task 33 fills it.

A stored value that cannot be read gives ``cannot_be_read`` for its part, never a stage, a factor or an error.

No engine reads this module in A1. Pure at import: no pypsa, no route, no file.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from services.shapes import common

KIND = "years"

STAYS, EVEN, RATE, OWN = "stays", "even", "rate", "own"
#: The four ways a load can change between two expansion years (GROWTH-PATH-1). Only the first and third are stored today.
WAYS = (STAYS, EVEN, RATE, OWN)
#: ``Growth.energy`` of a factor typed for every energy type at once (``load_scalers``).
OF_TYPE, OF_ALL_TYPES = "energy type", "all energy types"
#: ``Years.inside_stage``: the load of a stage is that of its first year.
FLAT = "flat"
ONLY_FIRST_YEAR = "Only the first year of this stage is judged."
INSIDE_NOT_JUDGED = "Growth inside a stage is not judged: every year of a stage has the load of the stage's first year."
STAGES, GROWTH = "expansion years", "growth"
#: The parts ``Years.cannot_be_read`` can name.
PARTS = (STAGES, GROWTH)
#: No more stages and no more growth rows than this are read; ``left_out`` counts the rest.
MOST_STAGES, MOST_GROWTH = 50, 500
_YEARS = range(1900, 2201)
_DAMAGED = (
    TypeError,
    ValueError,
    OverflowError,
    AttributeError,
    KeyError,
    IndexError,
    RecursionError,
)


@dataclass(frozen=True)
class Stage:
    """One expansion year with the years its checks are made in."""

    year: int
    judged_years: tuple[int, ...]
    judged: str = ONLY_FIRST_YEAR


@dataclass(frozen=True)
class Growth:
    """The load of ``energy`` in the stage of ``year``, as a multiple of its base load. ``set_for`` says whether the
    factor is the energy type's own or the one typed for all types; ``rate_pct`` and ``from_year`` only with ``rate``.
    ``rate_not_used_pct``: a rate stored for the energy type that the calculation does not use in this year, because
    a typed factor goes before it."""

    energy: str
    year: int
    factor: float
    way: str
    set_for: str = OF_TYPE
    rate_pct: float | None = None
    from_year: int | None = None
    rate_not_used_pct: float | None = None


#: The projections a value by year can follow (LIBRARY-YEARS-1).
PROJECTIONS = ("central", "low", "high", "constant", "own")


@dataclass(frozen=True)
class ByYear:
    """One value of ``what`` (of ``asset``, or of the site) in ``year``, with the projection it came from."""

    what: str
    year: int
    value: float
    unit: str
    projection: str
    asset: str | None = None


@dataclass(frozen=True)
class Years:
    stages: tuple[Stage, ...]
    growth: tuple[Growth, ...]
    by_year: tuple[ByYear, ...] = ()
    inside_stage: str = FLAT
    inside_stage_judged: str = INSIDE_NOT_JUDGED
    cannot_be_read: tuple[str, ...] = ()
    left_out: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


def _year(raw: Any) -> int:
    year = int(raw)
    if year not in _YEARS:
        raise ValueError("not a year")
    return year


def _stages(network, config) -> tuple[list[int], int]:
    from services.solver import load_growth

    years = sorted({_year(p) for p in load_growth.effective_periods(config, network)})
    if not years:
        first = network.snapshots[0]
        years = [_year((first[-1] if isinstance(first, tuple) else first).year)]
    return years[:MOST_STAGES], max(0, len(years) - MOST_STAGES)


def _mapping(raw: Any) -> dict:
    return raw if isinstance(raw, dict) else {}


def _growth(network, config, years: list[int]) -> tuple[list[Growth], int]:
    from services.adequacy import demand
    from services.integrated_design.words import _clean
    from services.solver import load_growth

    by_type = _mapping(getattr(config, "load_scalers_by_carrier", None))
    marks = load_growth.derived_marks(
        getattr(config, "load_scalers_derived", None), by_type
    )
    rates = load_growth.canonical_rates(
        _mapping(getattr(config, "load_growth_pct_per_year", None))
    )
    start = getattr(config, "load_growth_base_year", None)
    start = start if type(start) is int and start in _YEARS else None
    found: dict[tuple[int, str], float] = {}
    for period, _load, energy, factor in demand.load_scale_factors(network, config):
        found[(_year(period), str(energy))] = float(factor)
    rows = []
    for (year, energy), factor in sorted(found.items()):
        if year not in years:
            continue
        own = common.number(_mapping(by_type.get(energy)).get(str(year)))
        rate = common.number(rates.get(energy)) if start is not None else None
        name = _clean(energy)
        if rate is not None and own == factor and str(year) in marks.get(energy, ()):
            row = Growth(name, year, factor, RATE, rate_pct=rate, from_year=start)
        else:
            set_for = OF_TYPE if own == factor else OF_ALL_TYPES
            row = Growth(name, year, factor, STAYS, set_for, rate_not_used_pct=rate)
        rows.append(row)
    return rows[:MOST_GROWTH], max(0, len(rows) - MOST_GROWTH)


def of(network, config) -> Years:
    """The shape of a network with its settings, as they are."""
    try:
        years, more_stages = _stages(network, config)
    except _DAMAGED:
        return Years((), (), cannot_be_read=PARTS)
    stages = tuple(Stage(y, (y,)) for y in years)
    try:
        rows, more_rows = _growth(network, config, years)
    except _DAMAGED:
        return Years(stages, (), cannot_be_read=(GROWTH,), left_out=more_stages)
    return Years(stages, tuple(rows), left_out=more_stages + more_rows)


def read(source, *, offset: int = 0, only: str | None = None) -> dict:
    """The shape for the one read route and tool: every stage, and a page of the growth rows from ``offset``;
    ``only`` keeps the rows of that energy type. Settings that could not be opened are no settings without growth."""
    shape = of(source.network, source.config)
    out = shape.to_dict()
    if source.problems.get("solver settings") and GROWTH not in shape.cannot_be_read:
        out["growth"], out["cannot_be_read"] = [], [*shape.cannot_be_read, GROWTH]
    start = max(offset, 0)
    rows = [g for g in out["growth"] if only is None or g["energy"] == only]
    out["growth"] = rows[start : start + common.LIST_ITEMS]
    out["total"], out["offset"] = len(rows), start
    out["left_out"] = shape.left_out + max(len(rows) - start - len(out["growth"]), 0)
    return out
