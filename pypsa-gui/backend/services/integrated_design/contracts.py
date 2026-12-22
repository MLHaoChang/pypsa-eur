# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The shared records of the integrated design (P0).

One run makes one ``Result``: the goal, the baseline, the least-cost upgrade that reaches the goal, the grid
compliance of exactly that design, and the verdict. Every step names the one ``DesignVersion`` it belongs to, and a
``Result`` whose steps name different ones cannot be built.

* ``DesignVersion``: the site's input fingerprints plus the units added, under one id made from both. Any change to
  either gives another id. The baseline belongs to the same version and holds the units it was judged with.
* ``Source``: where a figure comes from. The study chain's five provenances, plus ``calculated`` for an engine's
  output. Every candidate figure, index and target carries one.
* Open lists: an ``Index`` is named (``lole``, later outage frequency or energy) and has a scope and the outage
  types it counted; a ``Candidate`` has a kind (``KINDS``, electrical assets and switches included) and a ``stage``
  (its purchase year, None in a single-period project). Later packages add rows, not fields.

Pure: no pypsa, no route, no file. ``to_dict`` gives JSON, ``from_dict`` checks and rebuilds it.
"""

from __future__ import annotations

import dataclasses
import math
import types
import typing
from collections.abc import Mapping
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
    "transformer",
    "cable",
    "switchgear",
    "reactive",
    "switch",
)

DONE, STOPPED, FAILED, NOT_RUN = "done", "stopped", "failed", "not_run"
STEP_STATUSES = (DONE, STOPPED, FAILED, NOT_RUN)

#: ``Upgrade.proof``: ``proven`` when every cheaper set was simulated or ruled out by a larger one that missed;
#: ``unreachable`` when the largest offered set misses too.
PROVEN, UNREACHABLE = "proven", "unreachable"

NOT_VALIDATED, VALIDATED = "not_validated", "validated"

CHECK_STATUSES = ("pass", "fail", "unknown", "not_run")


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


def settled(low: float, high: float, limit: float) -> bool:
    """Whether a range decides a ``<=`` goal: all of it at or under the limit, or all of it over."""
    return high <= limit or low > limit


@dataclass(frozen=True)
class Source:
    """Where a figure comes from: a provenance and the words for it."""

    kind: str
    text: str

    def __post_init__(self):
        _need(self.kind in SOURCES, f"a source must be one of {', '.join(SOURCES)}")
        _text(self.text, "a source's text")


@dataclass(frozen=True)
class Target:
    """One limit of the goal, on one index. Only ``<=`` is judged today."""

    index: str
    scope: str
    rule: str
    limit: float
    unit: str
    source: Source

    def __post_init__(self):
        for what in ("index", "scope", "unit"):
            _text(getattr(self, what), f"a target's {what}")
        _need(self.rule == "<=", "a target's rule must be <=")
        _number(self.limit, "a target's limit")


@dataclass(frozen=True)
class Goal:
    """What is minimised, and the limits to hold."""

    minimise: str
    targets: tuple[Target, ...]

    def __post_init__(self):
        _text(self.minimise, "what is minimised")
        _need(bool(self.targets), "a goal needs at least one target")


@dataclass(frozen=True)
class Candidate:
    """One kind of unit on offer. Costs, size and outage data are per unit; ``sources`` is by field name."""

    id: str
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

    def __post_init__(self):
        for what in ("id", "component", "unit"):
            _text(getattr(self, what), f"a candidate's {what}")
        _need(
            self.kind in KINDS, f"a candidate's kind must be one of {', '.join(KINDS)}"
        )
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
class Index:
    """One reliability figure with its range. ``counted`` names the outage types in it (``unit``, ``grid``,
    ``feeder``, later ``common_cause``, ``maintenance``, ``switch``). ``settled``: the range decides its target;
    None when the goal sets none on it."""

    name: str
    scope: str
    value: float
    low: float
    high: float
    unit: str
    draws: int
    counted: tuple[str, ...]
    source: Source
    settled: bool | None = None

    def __post_init__(self):
        for what in ("name", "scope", "unit"):
            _text(getattr(self, what), f"an index's {what}")
        for what in ("value", "low", "high"):
            _number(getattr(self, what), f"an index's {what}")
        _need(
            self.low <= self.value <= self.high, "an index's range must hold its value"
        )
        _need(type(self.draws) is int and self.draws > 0, "an index needs its draws")


@dataclass(frozen=True)
class Evaluated:
    """One set of units with its cost and its reliability."""

    design_id: str
    units: UnitSet
    capex_eur: float
    annual_cost_eur: float
    indices: tuple[Index, ...]

    def __post_init__(self):
        _text(self.design_id, "a design version")
        _number(self.capex_eur, "a set's capex")
        _number(self.annual_cost_eur, "a set's annual cost")


@dataclass(frozen=True)
class Upgrade:
    """What the search found. ``chosen`` is the cheapest set that reaches the goal; when none does (``proof``
    ``unreachable``) it is the largest set, the nearest the offered units come. ``curve`` is the sets simulated
    that no other beats on both cost and reliability, cheapest first. ``settled``: the draws decide the choice.
    ``full_search``: a larger set came out worse, so every set was tried."""

    chosen: Evaluated
    curve: tuple[Evaluated, ...]
    proof: str
    settled: bool
    tried: int
    of: int
    full_search: bool = False

    def __post_init__(self):
        _need(self.proof in (PROVEN, UNREACHABLE), "an upgrade's proof is unknown")


@dataclass(frozen=True)
class Check:
    """One grid check of the design, as its engine reported it."""

    id: str
    label: str
    status: str
    detail: str
    source: Source
    value: float | None = None
    limit: float | None = None
    unit: str | None = None

    def __post_init__(self):
        _text(self.id, "a check's id")
        _text(self.label, "a check's label")
        _need(
            self.status in CHECK_STATUSES,
            f"a check's status must be one of {', '.join(CHECK_STATUSES)}",
        )


@dataclass(frozen=True)
class Compliance:
    """The grid checks of exactly ``units``."""

    design_id: str
    units: UnitSet
    status: str
    checks: tuple[Check, ...]

    def __post_init__(self):
        _need(self.status in CHECK_STATUSES, "a compliance status is unknown")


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
        _need(
            self.status in STEP_STATUSES,
            f"a step's status must be one of {', '.join(STEP_STATUSES)}",
        )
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
class Result:
    """One integrated design run (module docstring)."""

    design: DesignVersion
    goal: Goal
    candidates: tuple[Candidate, ...]
    baseline: Evaluated
    upgrade: Upgrade
    compliance: Compliance
    steps: tuple[Step, ...]
    verdict: Verdict
    left_out: tuple[LeftOut, ...]
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self):
        _need(
            self.schema_version == SCHEMA_VERSION,
            "the result was stored under another schema version",
        )
        rows = (self.baseline, self.upgrade.chosen, *self.upgrade.curve)
        for row in (*rows, self.compliance):
            _need(
                row.design_id == self.design.id,
                "every step must name the result's design version",
            )
        _need(
            self.compliance.units == self.upgrade.chosen.units == self.design.units,
            "compliance must be of the chosen units",
        )
        offered = {c.id for c in self.candidates}
        for row in rows:
            for cid in row.units.counts:
                _need(cid in offered, f"{cid} is not a candidate of this result")

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, raw: Mapping) -> Result:
        return _build(cls, raw, "a result")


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
