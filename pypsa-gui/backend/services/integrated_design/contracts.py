# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The shared records of the integrated design (P0), for every site type.

One run makes one ``Result``: the site, the goal, the baseline, the least-cost upgrade that reaches the goal, the
grid compliance of exactly that design, and the verdict. Every step names the one ``DesignVersion`` it belongs to,
and a ``Result`` whose steps name different ones cannot be built.

* ``Site``: facts, never a template name to branch on: how the grid is connected, the investment periods, and the
  parts this site does not have (``Absent``), each with its reason.
* ``Goal``: any number of targets. A target has a subject (all load, the critical load, a product, export, the
  site) and an index; ``INDICES`` says which subjects an index has a meaning for, and any other pair is refused.
* ``Index``: one figure with its range, per period. One that was not judged, not run or does not apply has a reason
  and no value, so it can never read as 0. ``causes`` keeps the outage types apart, combinations included.
* ``goal_state``: reached, not reached, or not decided (the range contains the limit, or a figure is missing). It is
  worked out from the figures, and a stored one that differs is refused.
* ``DesignVersion``: the site's input fingerprints plus the units added, under one id made from both.
* ``Source``: where a figure comes from. The study chain's five provenances, plus ``calculated``.

Pure: no pypsa, no route, no file. ``to_dict`` gives JSON, ``from_dict`` checks and rebuilds it.
"""

from __future__ import annotations

import dataclasses
import math
import types
import typing
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from harness.guards import fingerprint
from services.study_chain.record import PROVENANCES

SCHEMA_VERSION = 1

ASSUMED = "assumed"
CALCULATED = "calculated"
SOURCES = (*PROVENANCES, CALCULATED)

KINDS = (
    "generator",
    "storage",
    "conversion",
    "transformer",
    "cable",
    "switchgear",
    "reactive",
    "switch",
)

GRID_CONNECTED, GRID_EXPORT, GRID_ABSENT = "connected", "connected_export", "absent"
GRIDS = (GRID_CONNECTED, GRID_EXPORT, GRID_ABSENT)

ALL_LOAD, CRITICAL_LOAD, PRODUCT, EXPORT, WHOLE_SITE = (
    "all_load",
    "critical_load",
    "product",
    "export",
    "site",
)
_LOADS = (ALL_LOAD, CRITICAL_LOAD)
_GOODS = (PRODUCT, EXPORT)
#: Every index: the subjects it has a meaning for, and its unit. ``None``: the unit is the subject's own (tonnes of
#: a product, MWh of export). A new index is a new row.
INDICES: dict[str, tuple[tuple[str, ...], str | None]] = {
    "lole": (_LOADS, "h/yr"),
    "eens": (_LOADS, "MWh/yr"),
    "outage_frequency": ((*_LOADS, EXPORT), "1/yr"),
    "outage_hours": ((CRITICAL_LOAD,), "h/yr"),
    "hours_below_contract": (_GOODS, "h/yr"),
    "not_delivered": (_GOODS, None),
    "share_delivered": (_GOODS, "share"),
    "co2": ((WHOLE_SITE,), "t/yr"),
}
RULES = AT_MOST, AT_LEAST = "<=", ">="

#: Interruptions of any length, or only the long or the short ones (``Result.short_interruption`` is the boundary).
ANY_LENGTH, LONG, SHORT = "any", "long", "short"
DURATIONS = (ANY_LENGTH, LONG, SHORT)

#: The period of a project with one investment period.
SINGLE_PERIOD = "all"

DONE, STOPPED, FAILED, NOT_RUN = "done", "stopped", "failed", "not_run"
STEP_STATUSES = (DONE, STOPPED, FAILED, NOT_RUN)

JUDGED, NOT_JUDGED, DOES_NOT_APPLY = "judged", "not_judged", "does_not_apply"
INDEX_STATES = (JUDGED, NOT_JUDGED, NOT_RUN, DOES_NOT_APPLY)

REACHED, NOT_REACHED, NOT_DECIDED, NO_GOAL = (
    "reached",
    "not_reached",
    "not_decided",
    "no_goal",
)

FIRST_DIMENSIONED, AS_IS, BARE_SITE = "first_dimensioned", "as_is", "bare_site"
BASELINES = (FIRST_DIMENSIONED, AS_IS, BARE_SITE)

#: ``Upgrade.outcome``. ``not_needed``: the baseline reaches the goal. ``proven``: every cheaper set was simulated
#: or ruled out by a larger one that missed. ``unreachable``: the largest offered set misses too. ``undecided``: the
#: draws do not settle which set is the cheapest that reaches it. ``no_goal``: nothing to search for.
NOT_NEEDED, PROVEN, UNREACHABLE, UNDECIDED = (
    "not_needed",
    "proven",
    "unreachable",
    "undecided",
)
OUTCOMES = (NOT_NEEDED, PROVEN, UNREACHABLE, UNDECIDED, NO_GOAL)
#: The goal states of the chosen set that each outcome allows.
_OUTCOME_STATES = {
    NOT_NEEDED: (REACHED,),
    PROVEN: (REACHED,),
    UNREACHABLE: (NOT_REACHED,),
    UNDECIDED: (REACHED, NOT_REACHED, NOT_DECIDED),
    NO_GOAL: (NO_GOAL,),
}

NOT_VALIDATED, VALIDATED = "not_validated", "validated"

CHECK_STATUSES = ("pass", "fail", "unknown", NOT_RUN, DOES_NOT_APPLY)


class ContractError(ValueError):
    """A record that does not satisfy the contract."""


def _need(cond: bool, message: str) -> None:
    if not cond:
        raise ContractError(message)


def _text(value: Any, what: str) -> None:
    _need(isinstance(value, str) and bool(value.strip()), f"{what} must be a text")


def _number(value: Any, what: str) -> None:
    _need(
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0,
        f"{what} must be a finite number of at least 0",
    )


def _one_of(value: Any, allowed: tuple[str, ...], what: str) -> None:
    _need(value in allowed, f"{what} must be one of {', '.join(allowed)}")


@dataclass(frozen=True)
class Source:
    """Where a figure comes from: a provenance and the words for it."""

    kind: str
    text: str

    def __post_init__(self):
        _need(self.kind in SOURCES, f"a source must be one of {', '.join(SOURCES)}")
        _text(self.text, "a source's text")


@dataclass(frozen=True)
class Period:
    """One investment period and the years it stands for."""

    name: str
    years: float

    def __post_init__(self):
        _text(self.name, "a period's name")
        _number(self.years, "a period's years")
        _need(self.years > 0, "a period needs its years")


@dataclass(frozen=True)
class Absent:
    """A part this site does not have (a transformer, an electrical model, island data), and what follows."""

    part: str
    reason: str

    def __post_init__(self):
        _text(self.part, "an absent part")
        _text(self.reason, "why a part is absent")


@dataclass(frozen=True)
class Site:
    """The facts of the site. ``type`` is for display only: nothing may decide on it."""

    type: str
    grid: str
    critical_loads: tuple[str, ...] = ()
    periods: tuple[Period, ...] = (Period(SINGLE_PERIOD, 1.0),)
    absent: tuple[Absent, ...] = ()

    def __post_init__(self):
        _text(self.type, "a site's type")
        _one_of(self.grid, GRIDS, "a site's grid")
        names = [p.name for p in self.periods]
        _need(bool(names), "a site needs at least one period")
        _need(len(set(names)) == len(names), "a site's periods must differ")


@dataclass(frozen=True)
class Product:
    """What the site promises to deliver besides power, and whether a store may bridge an outage of it."""

    id: str
    label: str
    unit: str
    contract: float
    contract_unit: str
    store_may_bridge: bool
    source: Source

    def __post_init__(self):
        for what in ("id", "label", "unit", "contract_unit"):
            _text(getattr(self, what), f"a product's {what}")
        _number(self.contract, "a product's contract")


def _check_index(what: str, x: Any) -> None:
    """The index, subject, unit and product of a target or a figure ``x`` fit together."""
    _need(x.index in INDICES, f"{what} has an index nobody knows: {x.index}")
    subjects, unit = INDICES[x.index]
    _need(x.subject in subjects, f"{x.index} has no meaning for {x.subject}")
    _text(x.unit, f"{what}'s unit")
    _need(unit is None or x.unit == unit, f"{x.index} is given in {unit}")
    _need(
        (x.product is not None) == (x.subject == PRODUCT),
        f"{what} names a product exactly when its subject is one",
    )
    _one_of(x.duration, DURATIONS, f"{what}'s duration")


@dataclass(frozen=True)
class Target:
    """One limit of the goal. It holds in every period; there is no average over periods."""

    index: str
    subject: str
    rule: str
    limit: float
    unit: str
    source: Source
    product: str | None = None
    duration: str = ANY_LENGTH

    def __post_init__(self):
        _check_index("a target", self)
        _one_of(self.rule, RULES, "a target's rule")
        _number(self.limit, "a target's limit")


@dataclass(frozen=True)
class Goal:
    """What is minimised, and the limits to hold. No target: the project has set none."""

    minimise: str
    targets: tuple[Target, ...] = ()
    products: tuple[Product, ...] = ()

    def __post_init__(self):
        _text(self.minimise, "what is minimised")
        known = {p.id for p in self.products}
        for t in self.targets:
            _need(
                t.product is None or t.product in known,
                f"{t.product} is not a product of this goal",
            )


@dataclass(frozen=True)
class Candidate:
    """One kind of unit on offer. Costs, size and outage data are per unit; ``sources`` is by field name. A unit
    offered in several purchase years is one candidate per year (``stage``), each with that year's cost."""

    id: str
    label: str
    component: str
    kind: str
    unit_size: float
    unit: str
    max_units: int
    capex_eur: float
    annual_cost_eur: float
    outage_rate: float | None
    repair_h: float | None
    sources: Mapping[str, Source]
    stage: str | None = None
    common_cause_group: str | None = None

    def __post_init__(self):
        for what in ("id", "label", "component", "unit"):
            _text(getattr(self, what), f"a candidate's {what}")
        _one_of(self.kind, KINDS, "a candidate's kind")
        for what in ("unit_size", "capex_eur", "annual_cost_eur"):
            _number(getattr(self, what), f"a candidate's {what}")
        _need(self.unit_size > 0, "a candidate's unit_size must be above 0")
        for what in ("outage_rate", "repair_h"):
            if getattr(self, what) is not None:
                _number(getattr(self, what), f"a candidate's {what}")
        _need(
            type(self.max_units) is int and self.max_units >= 0,
            "a candidate's max_units must be a whole number",
        )
        names = {f.name for f in dataclasses.fields(self)}
        for key in self.sources:
            _need(key in names, f"the source of {key} names no field of a candidate")


@dataclass(frozen=True)
class UnitSet:
    """How many units of each candidate. A count of 0 is left out, so equal sets compare equal."""

    counts: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self):
        for cid, k in self.counts.items():
            _text(cid, "a candidate id")
            _need(
                type(k) is int and k >= 0, f"the count of {cid} must be a whole number"
            )
        object.__setattr__(
            self, "counts", {c: k for c, k in sorted(self.counts.items()) if k}
        )

    def __hash__(self) -> int:
        return hash(tuple(self.counts.items()))

    def covers(self, other: UnitSet) -> bool:
        """Whether this set has at least as many of every unit as ``other``."""
        return all(self.counts.get(c, 0) >= k for c, k in other.counts.items())


def _design_id(site: Mapping[str, str], units: UnitSet) -> str:
    return fingerprint(
        {"site": dict(sorted(site.items())), "units": dict(units.counts)}
    )


@dataclass(frozen=True)
class DesignVersion:
    """The one design a result is about: ``site`` is the fingerprint of each input it was made from (network,
    settings, goal, island file ...), ``units`` what the upgrade adds. ``id`` is made from both and checked."""

    id: str
    site: Mapping[str, str]
    units: UnitSet

    def __post_init__(self):
        _need(bool(self.site), "a design version needs its site's fingerprints")
        for k, v in self.site.items():
            _text(k, "a site input")
            _text(v, f"the fingerprint of {k}")
        _need(
            self.id == _design_id(self.site, self.units),
            "the design version's id does not match its content",
        )


def design_version(site: Mapping[str, str], units: UnitSet) -> DesignVersion:
    return DesignVersion(_design_id(site, units), dict(site), units)


@dataclass(frozen=True)
class Cause:
    """The part of a figure during which exactly these outage types were present together. One type alone is a cause
    of its own; two at once are a third, so nothing is counted twice."""

    types: tuple[str, ...]
    value: float
    low: float
    high: float

    def __post_init__(self):
        _need(
            bool(self.types) and len(set(self.types)) == len(self.types),
            "a cause needs its outage types, each once",
        )
        for what in ("value", "low", "high"):
            _number(getattr(self, what), f"a cause's {what}")
        _need(
            self.low <= self.value <= self.high, "a cause's range must hold its value"
        )


@dataclass(frozen=True)
class Index:
    """One figure of one design in one period. ``state`` other than ``judged`` has a reason and no value.
    ``draws`` is None for a figure that is not from draws. ``counted`` names the outage types in it (``unit``,
    ``grid``, ``feeder``, later ``common_cause``, ``maintenance``, ``switch``); ``covered`` the share of the outage
    states that were judged, None when not worked out; ``assumed`` the inputs behind it that are assumed."""

    index: str
    subject: str
    unit: str
    source: Source
    value: float | None = None
    low: float | None = None
    high: float | None = None
    period: str = SINGLE_PERIOD
    product: str | None = None
    duration: str = ANY_LENGTH
    state: str = JUDGED
    reason: str | None = None
    draws: int | None = None
    counted: tuple[str, ...] = ()
    causes: tuple[Cause, ...] = ()
    covered: float | None = None
    assumed: tuple[str, ...] = ()

    def __post_init__(self):
        _check_index("a figure", self)
        _text(self.period, "a figure's period")
        _one_of(self.state, INDEX_STATES, "a figure's state")
        if self.state != JUDGED:
            _text(self.reason, f"the reason a figure is {self.state}")
            _need(
                self.value is None and self.low is None and self.high is None,
                f"a figure that is {self.state} has no value",
            )
            return
        for what in ("value", "low", "high"):
            _number(getattr(self, what), f"a figure's {what}")
        _need(
            self.low <= self.value <= self.high, "a figure's range must hold its value"
        )
        _need(
            self.draws is None or (type(self.draws) is int and self.draws > 0),
            "a figure's draws must be a whole number above 0",
        )
        if self.covered is not None:
            _number(self.covered, "the covered share")
            _need(self.covered <= 1, "the covered share is at most 1")

    def answers(self, target: Target) -> bool:
        return (self.index, self.subject, self.product, self.duration) == (
            target.index,
            target.subject,
            target.product,
            target.duration,
        )


def target_state(target: Target, low: float, high: float) -> str:
    """Reached when the whole range is on the right side of the limit, not reached when none of it is."""
    if target.rule == AT_MOST:
        good, bad = high <= target.limit, low > target.limit
    else:
        good, bad = low >= target.limit, high < target.limit
    return REACHED if good else NOT_REACHED if bad else NOT_DECIDED


def goal_state(goal: Goal, indices: Iterable[Index], periods: Iterable[Period]) -> str:
    """Every target in every period: one missed misses the goal; a missing or unsettled one leaves it undecided."""
    if not goal.targets:
        return NO_GOAL
    indices, states = tuple(indices), set()
    for target in goal.targets:
        for period in periods:
            rows = [
                i
                for i in indices
                if i.period == period.name and i.answers(target) and i.state == JUDGED
            ]
            states.update(target_state(target, i.low, i.high) for i in rows)
            if not rows:
                states.add(NOT_DECIDED)
    for state in (NOT_REACHED, NOT_DECIDED):
        if state in states:
            return state
    return REACHED


@dataclass(frozen=True)
class Evaluated:
    """One set of units with its cost and its figures. ``goal_state`` is worked out (``evaluated``) and checked."""

    design_id: str
    units: UnitSet
    capex_eur: float
    annual_cost_eur: float
    indices: tuple[Index, ...]
    goal_state: str

    def __post_init__(self):
        _text(self.design_id, "a design version")
        _number(self.capex_eur, "a set's capex")
        _number(self.annual_cost_eur, "a set's annual cost")


def evaluated(
    design: DesignVersion,
    site: Site,
    goal: Goal,
    units: UnitSet,
    capex_eur: float,
    annual_cost_eur: float,
    indices: Iterable[Index],
) -> Evaluated:
    rows = tuple(indices)
    return Evaluated(
        design.id,
        units,
        capex_eur,
        annual_cost_eur,
        rows,
        goal_state(goal, rows, site.periods),
    )


@dataclass(frozen=True)
class Dimensioned:
    """One asset that first dimensioning adds, so that the load is served when nothing fails."""

    asset: str
    amount: float
    unit: str
    capex_eur: float
    source: Source

    def __post_init__(self):
        _text(self.asset, "a dimensioned asset")
        _text(self.unit, "a dimensioned asset's unit")
        _number(self.amount, "a dimensioned asset's amount")
        _number(self.capex_eur, "a dimensioned asset's capex")


@dataclass(frozen=True)
class Baseline:
    """The site without upgrades, and which of the three meanings of that was used. One that could not be worked
    out has a reason and no figures."""

    kind: str
    note: str
    result: Evaluated | None
    dimensioned: tuple[Dimensioned, ...] = ()
    reason: str | None = None

    def __post_init__(self):
        _one_of(self.kind, BASELINES, "a baseline's kind")
        _text(self.note, "a baseline's note")
        if self.result is None:
            _text(self.reason, "why a baseline has no figures")


@dataclass(frozen=True)
class Upgrade:
    """What the search found. ``chosen`` is the cheapest set that reaches the goal, or the nearest one when none is
    known to (``outcome``). ``simulated`` is every set simulated, cheapest first; ``curve`` the places in it of the
    sets no other beats on both cost and reliability. ``full_search``: a larger set came out worse, so the
    shortcut was dropped and every set tried."""

    chosen: Evaluated
    simulated: tuple[Evaluated, ...]
    curve: tuple[int, ...]
    outcome: str
    of: int
    full_search: bool = False

    def __post_init__(self):
        _one_of(self.outcome, OUTCOMES, "an upgrade's outcome")
        _need(
            self.chosen.goal_state in _OUTCOME_STATES[self.outcome],
            f"an upgrade that is {self.outcome} cannot hold a goal that is {self.chosen.goal_state}",
        )
        _need(
            self.outcome != NOT_NEEDED or not self.chosen.units.counts,
            "an upgrade that is not needed adds no unit",
        )
        _need(self.chosen in self.simulated, "the chosen set must have been simulated")
        _need(len(self.simulated) <= self.of, "more sets simulated than there are")
        for k in self.curve:
            _need(
                type(k) is int and 0 <= k < len(self.simulated),
                "the curve names a set that was not simulated",
            )


@dataclass(frozen=True)
class Check:
    """One grid check of the design, as its engine reported it. ``remedy``: what would make a failed one pass."""

    id: str
    label: str
    status: str
    detail: str
    engine: str
    source: Source
    value: float | None = None
    limit: float | None = None
    unit: str | None = None
    period: str = SINGLE_PERIOD
    remedy: str | None = None

    def __post_init__(self):
        for what in ("id", "label", "engine"):
            _text(getattr(self, what), f"a check's {what}")
        _one_of(self.status, CHECK_STATUSES, "a check's status")


@dataclass(frozen=True)
class Compliance:
    """The grid checks of exactly ``units``. It never passes over a failed or an open check."""

    design_id: str
    units: UnitSet
    status: str
    checks: tuple[Check, ...]
    reason: str | None = None

    def __post_init__(self):
        _one_of(self.status, CHECK_STATUSES, "a compliance status")
        if self.status in (NOT_RUN, DOES_NOT_APPLY):
            _text(self.reason, f"the reason compliance is {self.status}")
        found = {c.status for c in self.checks}
        _need(
            self.status == "fail" or "fail" not in found,
            "compliance with a failed check is a fail",
        )
        _need(
            self.status != "pass" or bool(found) and found <= {"pass", DOES_NOT_APPLY},
            "compliance passes only when every check does",
        )


@dataclass(frozen=True)
class Step:
    """One step of the run: which engine did it, how long it took, what it contributed."""

    name: str
    status: str
    engine: str
    seconds: float
    contributed: str = ""
    reason: str | None = None

    def __post_init__(self):
        _text(self.name, "a step's name")
        _text(self.engine, "a step's engine")
        _one_of(self.status, STEP_STATUSES, "a step's status")
        _number(self.seconds, "a step's seconds")
        if self.status != DONE:
            _text(self.reason, f"the reason a step is {self.status}")


@dataclass(frozen=True)
class LeftOut:
    """Something the result does not count, in words the user reads, and which way it can move the figures."""

    id: str
    text: str
    effect: str

    def __post_init__(self):
        for what in ("id", "text", "effect"):
            _text(getattr(self, what), f"what is left out needs its {what}")


@dataclass(frozen=True)
class Verdict:
    state: str
    reasons: tuple[str, ...]

    def __post_init__(self):
        _need(self.state in (VALIDATED, NOT_VALIDATED), "a verdict is unknown")
        _need(
            bool(self.reasons) == (self.state == NOT_VALIDATED),
            "a verdict has a reason exactly when it is not validated",
        )


@dataclass(frozen=True)
class TimeBasis:
    """The hours the model covers, and whether the yearly figures are scaled up from them."""

    hours: int
    scaled_to_year: bool

    def __post_init__(self):
        _need(type(self.hours) is int and self.hours > 0, "a model covers some hours")


@dataclass(frozen=True)
class InputValue:
    """One input as it was at the run, so a later reader can say what changed and from which value."""

    id: str
    label: str
    value: str | float | None
    unit: str = ""

    def __post_init__(self):
        _text(self.id, "an input's id")
        _text(self.label, "an input's label")


@dataclass(frozen=True)
class Boundary:
    """The longest interruption that still counts as short, in minutes."""

    minutes: float
    source: Source

    def __post_init__(self):
        _number(self.minutes, "the boundary of short interruptions")


@dataclass(frozen=True)
class Result:
    """One integrated design run (module docstring). ``other_baselines`` holds the two other meanings of "without
    upgrades" when they were worked out."""

    design: DesignVersion
    site: Site
    goal: Goal
    candidates: tuple[Candidate, ...]
    baseline: Baseline
    upgrade: Upgrade
    compliance: Compliance
    steps: tuple[Step, ...]
    verdict: Verdict
    left_out: tuple[LeftOut, ...]
    time: TimeBasis
    inputs: tuple[InputValue, ...] = ()
    other_baselines: tuple[Baseline, ...] = ()
    short_interruption: Boundary | None = None
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self):
        _need(
            self.schema_version == SCHEMA_VERSION,
            "the result was stored under another schema version",
        )
        baselines = (self.baseline, *self.other_baselines)
        kinds = [b.kind for b in baselines]
        _need(len(set(kinds)) == len(kinds), "each kind of baseline appears once")
        rows = [b.result for b in baselines if b.result is not None]
        rows += [self.upgrade.chosen, *self.upgrade.simulated]
        for row in (*rows, self.compliance):
            _need(
                row.design_id == self.design.id,
                "every step must name the result's design version",
            )
        _need(
            self.compliance.units == self.upgrade.chosen.units == self.design.units,
            "compliance must be of the chosen units",
        )
        offered = {c.id: c.max_units for c in self.candidates}
        periods = {p.name for p in self.site.periods}
        products = {p.id for p in self.goal.products}
        for row in rows:
            for cid, k in row.units.counts.items():
                _need(cid in offered, f"{cid} is not a candidate of this result")
                _need(k <= offered[cid], f"more of {cid} than are offered")
            for i in row.indices:
                _need(i.period in periods, f"{i.period} is not a period of this site")
                _need(
                    i.product is None or i.product in products,
                    f"{i.product} is not a product of this goal",
                )
            _need(
                row.goal_state == goal_state(self.goal, row.indices, self.site.periods),
                "a stored goal state does not match its figures",
            )
        _need(
            self.verdict.state == NOT_VALIDATED
            or (
                self.compliance.status == "pass"
                and self.upgrade.chosen.goal_state == REACHED
                and all(s.status == DONE for s in self.steps)
            ),
            "a design is validated only when it reaches its goal, passes every check and every step is done",
        )

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, raw: Mapping) -> Result:
        return _build(cls, raw, "a result")


def curve_of(sets: Iterable[Evaluated], target: Target) -> tuple[int, ...]:
    """The places of the sets no other beats on both capex and the target's index, in the order given (cheapest
    first). The worst period counts. A set without a judged figure is left out."""
    sign = 1 if target.rule == AT_MOST else -1
    out, best = [], math.inf
    for k, s in enumerate(sets):
        values = [
            sign * i.value for i in s.indices if i.answers(target) and i.state == JUDGED
        ]
        if values and max(values) < best:
            best = max(values)
            out.append(k)
    return tuple(out)


def _build(tp: Any, raw: Any, what: str) -> Any:
    """``raw`` (JSON) as ``tp``: the dataclasses, tuples and maps of this module only."""
    origin, args = typing.get_origin(tp), typing.get_args(tp)
    if dataclasses.is_dataclass(tp):
        _need(isinstance(raw, Mapping), f"{what} must be an object")
        hints = typing.get_type_hints(tp)
        fields = {f.name: f for f in dataclasses.fields(tp)}
        _need(set(raw) <= set(fields), f"{what} has a field this version does not know")
        missing = [
            n
            for n, f in fields.items()
            if n not in raw
            and f.default is dataclasses.MISSING
            and f.default_factory is dataclasses.MISSING
        ]
        _need(not missing, f"{what} is missing {', '.join(missing)}")
        return tp(**{k: _build(hints[k], v, k) for k, v in raw.items()})
    if origin is tuple:
        _need(isinstance(raw, (list, tuple)), f"{what} must be a list")
        return tuple(_build(args[0], v, what) for v in raw)
    if origin in (dict, Mapping):
        _need(isinstance(raw, Mapping), f"{what} must be an object")
        return {k: _build(args[1], v, what) for k, v in raw.items()}
    if origin in (typing.Union, types.UnionType):
        inner = next(a for a in args if a is not type(None))
        return None if raw is None else _build(inner, raw, what)
    return raw
