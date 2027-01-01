# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-40: which generators of a study can fail to start, and how often.

Every fuel-fired generator with outage data has to start when it is called. How
often that fails is its ``start_failure_rate``, a chance per start; empty means
assumed, and 0 leaves the set out. A value makes any other generator a set too. A generator that stands for several
units is as many sets. Sets of one carrier can fail together
(``starts.Group``), unless the user's own common-cause groups say how.

The study runs on the assumed value (``START_FAILURE``) and once more on the
worst one measured (``START_FAILURE_HIGH``, ``Starts.high``), which the upper
end of its range must hold too. A value the user entered counts in both.
"""

from __future__ import annotations

import dataclasses
import math

from services.adequacy.bop import GAS_CARRIERS, OIL_CARRIERS
from services.adequacy.joint_unit_failures import joint_shares
from services.adequacy.occurrence import (
    RANGE_SOURCE,
    is_repair_time,
    resolve_outage_params,
)
from services.adequacy.starts import Group, Starts

__all__ = [
    "CARRIERS",
    "COLUMN",
    "REPAIR_COL",
    "SOURCE",
    "SOURCE_HIGH",
    "START_FAILURE",
    "START_FAILURE_HIGH",
    "START_REPAIR_HOURS",
    "entered",
    "repair_of",
    "sets_of",
    "with_starts",
    "without_groups_of",
]

COLUMN = "start_failure_rate"

#: Chance per start that a well kept standby diesel generator fails to start or
#: to take the load, as NREL advises: NREL/TP-7A40-83132 (2023), p. 19, from the
#: fleet of one US supplier. The 0.13 % of 2020 rest on 35 of 239 sets.
START_FAILURE = 0.0094
#: The top of the range of the worst kept fleet measured (147 sets in Hong Kong,
#: 1.65 % on average). S. Marqusee and D. Jenket, "Reliability of emergency and
#: standby diesel generators", Applied Energy 268 (2020) 114918, table 3
#: (https://www.osti.gov/biblio/1659849).
START_FAILURE_HIGH = 0.0188
SOURCE = "NREL 2023, TP-7A40-83132, p. 19"
SOURCE_HIGH = "Marqusee and Jenket 2020, table 3"
#: Hours a set is out after a failed start where its failure data are assumed,
#: or its own repair time if that is shorter (GK A2): US Army data with the waits
#: for parts, in NREL's report, table A-2, p. 20. They are for all failures of
#: those sets; no figure for failed starts alone was found. The bad end of an
#: assumed range has the longest repair of any survey (478 h), which doesn't fit
#: a start that failed.
START_REPAIR_HOURS = 37.3
#: The same beside a case's typed rate, on the copy a case runs on only
#: (``range_certificate.network_at``, as ``assumed_ranges.MACHINE_COL``). 0 where the case says that it never fails.
REPAIR_COL = "_start_repair_hours"


class CaseHours(float):
    """What ``REPAIR_COL`` holds. No file can store it, so a column that comes in with a project counts for nothing."""


#: What burns a fuel on the site and stands still until it is called.
CARRIERS = GAS_CARRIERS | OIL_CARRIERS | {"biomass", "coal", "genset", "lignite"}


def entered(n, name: str) -> float | None:
    """The chance per start the user entered for generator ``name``."""
    if COLUMN not in n.generators.columns:
        return None
    try:
        p = float(n.generators.at[name, COLUMN])
    except (OverflowError, TypeError, ValueError):
        return None
    return p if math.isfinite(p) else None


def repair_of(row, hours: float, source: str = "") -> float:
    """Hours out after a failed start of the generator ``row`` whose outages last ``hours``, a figure from ``source``
    (``mttr_source``): one the user entered, or gave as a range of their own, counts for both. ``START_REPAIR_HOURS`` where there is no repair time."""
    from services.adequacy.assumed_ranges import CLASS_COL, OWN

    if not is_repair_time(hours):
        return START_REPAIR_HOURS
    own = source == RANGE_SOURCE and str(row.get(CLASS_COL)).strip() == OWN
    return hours if source == "asset" or own else min(hours, START_REPAIR_HOURS)


def _repairs(n, names: list[str]) -> dict[str, float]:
    known, out = resolve_outage_params(n, "generators"), {}
    for name in names:
        hours, source = known.loc[name, ["mttr_hours", "mttr_source"]]
        out[name] = repair_of(n.generators.loc[name], float(hours), source)
        case = _case_hours(n, name)
        out[name] = out[name] if case is None else float(case)
    return out


def _case_hours(n, name: str) -> CaseHours | None:
    """What a case of the assumed failure data says of ``name``; None outside of one."""
    if REPAIR_COL not in n.generators.columns:
        return None
    case = n.generators.at[name, REPAIR_COL]
    return case if isinstance(case, CaseHours) else None


def _carrier(n, name: str) -> str:
    return str(n.generators.at[name, "carrier"]).strip().lower()


def _nothing_to_start(n, name: str) -> bool:
    """Sun and wind give what they give: no chance entered there counts."""
    from services.adequacy.assumed_ranges import machine_mw_of
    from services.profile_gen.families import is_weather_carrier

    return is_weather_carrier(_carrier(n, name)) or bool(
        machine_mw_of(n.generators.loc[name])
    )


def without_a_start(n, names) -> list[str]:
    """Those of ``names`` whose entered chance doesn't count, as they have nothing to start."""
    return [
        x
        for x in names
        if x in n.generators.index and entered(n, x) and _nothing_to_start(n, x)
    ]


def _has_to_start(n, name: str) -> bool:
    """A chance the user entered counts for any generator but sun and wind, 0 for none: it then
    fails as before, by itself and at any hour. One without a single outage while it runs can fail to start as well,
    but not where a case of the assumed failure data says that it never fails."""
    if _nothing_to_start(n, name):
        return False
    if _case_hours(n, name) == 0.0:
        return False
    p = entered(n, name)
    return p > 0.0 if p is not None else _carrier(n, name) in CARRIERS


def any_to_start(n) -> bool:
    """Whether ``n`` has a generator that has to start, also one that a plan may still size."""
    return any(_has_to_start(n, name) for name in n.generators.index)


def _sets(n, units) -> list[tuple[int, str]]:
    """``(place, name)`` of the units that have to start."""
    return [
        (i, u.name)
        for i, u in enumerate(units)
        if u.name in n.generators.index and _has_to_start(n, u.name)
    ]


def sets_of(n) -> list[str]:
    """The generators of ``n`` that have to start in a study."""
    from services.adequacy.copt import occurrence_units

    return [name for name, _mw, _row in occurrence_units(n) if _has_to_start(n, name)]


def _group(members: tuple, inputs, high: bool) -> Group:
    """The units of one row already fail together while running (``plant_chain``,
    E4-56), so only their starts are left to share; with another row beside, all
    of them share both here. One that never fails while it runs shares its starts alone."""
    sets = inputs.starts.sets
    fail = [k for k in members if float(inputs.units[sets[k][0]].q) > 0.0]
    several = len({sets[k][0] for k in fail}) > 1
    return Group(
        members,
        starts=joint_shares(len(members), "start", high=high).of_one(),
        running=joint_shares(len(fail), "run", high=high).of_one() if several else (),
        spared=tuple(k for k in members if k not in fail),
    )


def _with_groups(inputs, groups: list[tuple]):
    """``inputs`` with the sets of each of ``groups`` sharing causes, and no
    failure while running counted by the row and by its group."""

    def grouped(model: Starts, high: bool) -> Starts:
        made = tuple(_group(g, inputs, high) for g in groups if len(g) > 1)
        return dataclasses.replace(model, groups=made, measured={})

    own = inputs.starts
    high = None if own.high is None else grouped(own.high, True)
    starts = dataclasses.replace(grouped(own, False), high=high)
    beside = {starts.sets[k][0] for g in starts.groups if g.running for k in g.failing}
    units = list(inputs.units)
    for i in {i for i, _p in starts.sets}:
        if getattr(units[i], "shares", ()):
            units[i] = dataclasses.replace(
                units[i], joint="" if i in beside else units[i].joint or "mean"
            )
    return dataclasses.replace(inputs, units=tuple(units), starts=starts)


def _refuse_impossible(n, units) -> None:
    from services.adequacy.occurrence import OutageRateError
    from services.adequacy.scope_statements import shown_name

    chances = {
        u.name: entered(n, u.name) for u in units if u.name in n.generators.index
    }
    bad = {
        name: p for name, p in chances.items() if p is not None and not 0.0 <= p < 1.0
    }
    if bad:
        named = ", ".join(
            f"“{shown_name(name)}” ({100 * p:g} %)" for name, p in list(bad.items())[:5]
        )
        if len(bad) > 5:
            named += f" and {len(bad) - 5} more"
        raise OutageRateError(
            f"The chance to fail at a start must be at least 0 % and below 100 %. It isn't on: {named}. "
            "Correct the value, or clear it so that the assumed one applies."
        )


def with_starts(n, inputs):
    """``inputs`` with the generators of ``n`` that have to start, each unit of a
    plant by itself; unchanged when nothing has to. A chance outside ``[0, 1)``
    is refused as an outage rate is: a file can carry one, the form cannot."""
    _refuse_impossible(n, inputs.units)
    own = [
        (i, name, j)
        for i, name in _sets(n, inputs.units)
        for j in range(len(getattr(inputs.units[i], "shares", ())) or 1)
    ]
    if not own:
        return inputs

    repairs = _repairs(n, list(dict.fromkeys(name for _i, name, _j in own)))

    def model(assumed: float) -> Starts:
        chance = {name: entered(n, name) for _i, name, _j in own}
        return Starts(
            tuple(
                (i, assumed if chance[name] is None else chance[name])
                for i, name, _j in own
            ),
            unit=tuple(j for _i, _name, j in own)
            if len({i for i, _name, _j in own}) < len(own)
            else (),
            repair=tuple(repairs[name] for _i, name, _j in own),
        )

    of: dict[str, list[int]] = {}
    for k, (_i, name, _j) in enumerate(own):
        of.setdefault(_carrier(n, name), []).append(k)
    starts = dataclasses.replace(model(START_FAILURE), high=model(START_FAILURE_HIGH))
    return _with_groups(
        dataclasses.replace(inputs, starts=starts), [tuple(x) for x in of.values()]
    )


def without_groups_of(inputs, taken):
    """``inputs`` with the units ``taken`` (places in the fleet), which the
    user's own common-cause groups cover, sharing no cause with other rows here
    as well. The units of one row still do."""
    starts, taken = inputs.starts, set(taken)
    if starts is None or not starts.groups:
        return inputs
    groups = []
    for g in starts.groups:
        kept = tuple(k for k in g.members if starts.sets[k][0] not in taken)
        groups.append(kept)
        groups += [
            tuple(k for k in g.members if starts.sets[k][0] == i)
            for i in sorted({starts.sets[k][0] for k in g.members} & taken)
        ]
    return _with_groups(inputs, groups)
