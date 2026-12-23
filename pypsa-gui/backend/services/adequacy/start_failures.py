# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-40: which generators of a study can fail to start, and how often.

Every fuel-fired generator with outage data has to start when it is called. How
often that fails is its ``start_failure_rate``, a chance per start; empty means
assumed, and 0 leaves the set out. A value makes any other generator a set too. Sets of one carrier can fail together
(``starts.Group``), unless the user's own common-cause groups say how.

The study runs on the assumed value (``START_FAILURE``) and once more on the
worst one measured (``START_FAILURE_HIGH``, ``Starts.high``), which the upper
end of its range must hold too. A value the user entered counts in both.
"""

from __future__ import annotations

import dataclasses
import math

from services.adequacy.bop import GAS_CARRIERS, OIL_CARRIERS
from services.adequacy.starts import (
    SHARED_RUNNING,
    SHARED_STARTS,
    Group,
    Starts,
    shares,
)

__all__ = [
    "CARRIERS",
    "COLUMN",
    "SOURCE",
    "START_FAILURE",
    "START_FAILURE_HIGH",
    "entered",
    "sets_of",
    "starts_of",
    "without_groups_of",
]

COLUMN = "start_failure_rate"

#: Chance per start that a standby diesel generator fails to: the average of the
#: best kept fleet measured (239 sets in the USA), and the top of the range of
#: the worst one (147 sets in Hong Kong, 1.65 % on average). S. Marqusee and
#: D. Jenket, "Reliability of emergency and standby diesel generators", Applied
#: Energy 268 (2020) 114918, table 3 (https://www.osti.gov/biblio/1659849).
START_FAILURE = 0.0013
START_FAILURE_HIGH = 0.0188
SOURCE = "Marqusee and Jenket 2020, table 3"

#: What burns a fuel on the site and stands still until it is called.
CARRIERS = GAS_CARRIERS | OIL_CARRIERS | {"biomass", "coal", "genset", "lignite"}


def entered(n, name: str) -> float | None:
    """The chance per start the user entered for generator ``name``."""
    if COLUMN not in n.generators.columns:
        return None
    try:
        p = float(n.generators.at[name, COLUMN])
    except (TypeError, ValueError):
        return None
    return p if math.isfinite(p) else None


def _carrier(n, name: str) -> str:
    return str(n.generators.at[name, "carrier"]).strip().lower()


def _has_to_start(n, name: str) -> bool:
    """A chance the user entered counts for any generator, 0 for none: it then
    fails as before, by itself and at any hour."""
    p = entered(n, name)
    return p > 0.0 if p is not None else _carrier(n, name) in CARRIERS


def _sets(n, units) -> list[tuple[int, str]]:
    """``(place, name)`` of the units that have to start. One without a single
    outage has no rate that failed starts could be a part of."""
    return [
        (i, u.name)
        for i, u in enumerate(units)
        if u.name in n.generators.index
        and float(u.q) > 0.0
        and _has_to_start(n, u.name)
    ]


def sets_of(n) -> list[str]:
    """The generators of ``n`` that have to start in a study."""
    from services.adequacy.copt import occurrence_units
    from services.adequacy.occurrence import resolve_outage_params

    q = resolve_outage_params(n, "generators")["rate"]
    return [
        name
        for name, _mw, _row in occurrence_units(n)
        if float(q[name]) > 0.0 and _has_to_start(n, name)
    ]


def starts_of(n, units) -> Starts | None:
    """The sets among ``units``, which begin with ``n``'s own generators, or
    None when nothing has to start."""
    own = _sets(n, units)

    def model(assumed: float, high: bool) -> Starts:
        sets = []
        for i, name in own:
            p = entered(n, name)
            sets.append((i, assumed if p is None else p))
        of: dict[str, list[int]] = {}
        for k, (_i, name) in enumerate(own):
            of.setdefault(_carrier(n, name), []).append(k)
        groups = tuple(
            Group(
                tuple(members),
                starts=shares(SHARED_STARTS, len(members), high=high),
                running=shares(SHARED_RUNNING, len(members), high=high),
            )
            for members in of.values()
            if len(members) > 1
        )
        return Starts(tuple(sets), groups=groups)

    if not own:
        return None
    return dataclasses.replace(
        model(START_FAILURE, False), high=model(START_FAILURE_HIGH, True)
    )


def without_groups_of(starts: Starts | None, taken) -> Starts | None:
    """``starts`` with the units ``taken`` (places in the fleet), which the
    user's own common-cause groups cover, sharing no cause here as well."""
    if starts is None or not starts.groups:
        return starts
    out = {k for k, (i, _p) in enumerate(starts.sets) if i in set(taken)}

    def left(model: Starts, table_high: bool) -> Starts:
        groups = []
        for g in model.groups:
            members = tuple(k for k in g.members if k not in out)
            if members == g.members:
                groups.append(g)
            elif len(members) > 1:
                groups.append(
                    Group(
                        members,
                        starts=shares(SHARED_STARTS, len(members), high=table_high),
                        running=shares(SHARED_RUNNING, len(members), high=table_high),
                    )
                )
        return dataclasses.replace(model, groups=tuple(groups), measured={})

    high = None if starts.high is None else left(starts.high, True)
    return dataclasses.replace(left(starts, False), high=high)
