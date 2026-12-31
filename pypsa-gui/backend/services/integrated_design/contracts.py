# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The shared records of the integrated design (P0), for every site type.

One run makes one ``Result``: the site, the goal, the baseline, the least-cost upgrade that reaches the goal, the
grid compliance of exactly that design, and the verdict. A ``Result`` that contradicts itself cannot be built, so
neither can one be read from a file.

* ``Site``: facts, never a template name to branch on. A part it does not have is ``Absent``, with its reason.
* ``Goal``: any number of targets, one per scope, each with its own state in every row (``target_states``). A target
  has a subject (all load, the critical load, heat, a product, export, the site) and an index; ``INDICES`` says which
  subjects an index has a meaning for, its unit, and which way is better. "All load" is the whole electrical load, the
  critical load included; heat is no part of it.
* ``Index``: one figure with its range, per period. It comes from draws (``Draws``) or is exact and says why
  (``proof``). One that was not judged, not run or does not apply has a reason and no value, so it never reads as 0.
* ``target_state``: reached when the whole range is on the right side of the limit, not reached when none of it is,
  else not decided. What was not judged has to be inside the range (``unjudged``), and what the figure is held back by
  can keep both states from being shown (``held_back``). A share judged below 1 without what the rest adds: not
  decided.
* ``SiteVersion`` and ``DesignVersion``: one id for the site's inputs, the same in every row, and one per row from
  the site, the baseline it starts from with its sizes, and its own units.
* ``Upgrade``: every set simulated, cheapest first. What it found (``outcome``), the curves and the goal states are
  worked out again from the rows; a stored one that differs is refused. A unit without a price is never free: a sum
  names it (``unpriced``), and nothing is proven while a set that may cost less is open.
* ``Verdict``: "validated" only when this run left nothing out (``left_out``), every effect of known size is in the
  figures (``Index.sized``), and the model covers the year. What no run counts (``not_modelled``) stands beside it.
* ``Source``: where a figure comes from. The study chain's five provenances, plus ``calculated``.

Not compared, so a contradiction there is accepted: the ranges (not the values) of related figures with each other,
the hours below a contract with the amount not delivered, the outage hours of the critical load with its missing
energy or its hours short, the long interruptions of the critical load with all interruptions of all load, a share
delivered with the amount not delivered, whether a set serves its load when nothing fails with its hours short, grid
outages counted with whether the site has a grid connection, a target on the critical load with whether the site names
one, the yearly cost of a set with ``Candidate.annual_cost_eur``, the kind of a battery the baseline already has with
how it is treated, and whether the engine ran what its words say.

Pure: no pypsa, no route, no file. ``to_dict`` gives JSON, ``from_dict`` checks and rebuilds it and fails only with
``ContractError``.
"""

from __future__ import annotations

import dataclasses
import functools
import math
import types
import typing
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from harness.guards import fingerprint
from services.study_chain.record import PROVENANCES

#: Raised by every change of a field: a stored result is read only when it has exactly the fields of its version.
SCHEMA_VERSION = 5
#: No whole number in a record is larger: a JSON reader in the browser is exact up to here.
MAX_WHOLE = 2**53 - 1
#: No amount in a record is as large, so sums and products of them stay finite.
LARGEST = 1e15
#: More sets than this are not walked through to show that every cheaper one was simulated.
MAX_SETS = 100_000
#: Reading a design goes through every goal and product for every figure, so their number is bounded.
MAX_TARGETS = MAX_PRODUCTS = 50

ASSUMED = "assumed"
CALCULATED = "calculated"
SOURCES = (*PROVENANCES, CALCULATED)

KINDS = (
    "generator",
    "storage",
    "ups",
    "conversion",
    "product_storage",
    "transformer",
    "feeder",
    "grid_connection",
    "cable",
    "switchgear",
    "reactive",
    "switch",
)

#: The kinds with a battery in them.
BATTERIES = ("storage", "ups")
#: How a design treats a battery at an overloaded branch or a full grid connection: ``held``, so it does not help;
#: ``controlled``, counted because the project states an automatic control (``Control``); ``off_grid``, counted because
#: the site has no grid connection; ``connection_unknown``, where the figure holds it and the range spans both figures;
#: ``not_counted``, a UPS, which serves no hours.
BATTERY_HELD, BATTERY_CONTROLLED, BATTERY_OFF_GRID = "held", "controlled", "off_grid"
BATTERY_UNKNOWN, BATTERY_NOT_COUNTED = "connection_unknown", "not_counted"
BATTERY_USES = (
    BATTERY_HELD,
    BATTERY_CONTROLLED,
    BATTERY_OFF_GRID,
    BATTERY_UNKNOWN,
    BATTERY_NOT_COUNTED,
)
#: The codes of a battery for which the project states no control.
NOTHING_STATED = ("no_control_stated", "no_control")
#: The codes for why, for the uses that have a reason.
BATTERY_CODES = {
    BATTERY_HELD: (
        *NOTHING_STATED,
        "control_incomplete",
        "connection_not_watched",
        # Stated, but the engine does not count one yet.
        "control_not_counted",
    ),
    BATTERY_UNKNOWN: ("connection_unknown",),
    BATTERY_NOT_COUNTED: ("ups",),
}
#: The ids of the figure beside (``Beside``) where the treatment of a battery matters: with the help of every battery,
#: where one is held or the connection is not known, else with none of them controlled.
BATTERY_HELP, WITHOUT_CONTROL = "battery_help", "without_control"

GRID_CONNECTED, GRID_EXPORT, GRID_ABSENT = "connected", "connected_export", "absent"
GRIDS = (GRID_CONNECTED, GRID_EXPORT, GRID_ABSENT)
#: The parts a site can lack.
PARTS = ("transformer", "campus_file", "electrical_model", "island_data")

ALL_LOAD, CRITICAL_LOAD, HEAT = "all_load", "critical_load", "heat"
PRODUCT, EXPORT, WHOLE_SITE = "product", "export", "site"
_LOADS = (ALL_LOAD, CRITICAL_LOAD, HEAT)
_GOODS = (PRODUCT, EXPORT)

AT_MOST, AT_LEAST = "<=", ">="


class IndexKind(NamedTuple):
    """The subjects an index has a meaning for, its unit (None: the subject's own, tonnes of a product or MWh of
    export), the rule of a target on it, which is also the way that is better, and what a share can be a share of."""

    subjects: tuple[str, ...]
    unit: str | None
    rule: str = AT_MOST
    shares_of: tuple[str, ...] = ()


SHARE = "share"
#: What a share is a share of. A delivered one: the contracted yearly amount, or a fixed amount (``Index.reference``),
#: what the baseline as first dimensioned delivers when nothing fails; an upgraded plant can deliver more than that.
#: Energy not supplied: the yearly electricity demand of the same loads as simulated, before any of it is shifted
#: (``Index.reference``, in MWh/yr). Load served later in its allowed time is not missing; load cut by a price or a
#: contract is not in it either and stands on a line of its own.
OF_CONTRACT, OF_NO_FAILURES, OF_DEMAND = "contract", "no_failures", "demand"
#: Every index. A new one is a new row.
INDICES: dict[str, IndexKind] = {
    "lole": IndexKind(_LOADS, "h/yr"),
    "eens": IndexKind(_LOADS, "MWh/yr"),
    "eens_share": IndexKind((ALL_LOAD, CRITICAL_LOAD), SHARE, shares_of=(OF_DEMAND,)),
    # An outage already running when a modelled period starts is no event; its hours count.
    "outage_frequency": IndexKind((*_LOADS, EXPORT), "1/yr"),
    "outage_hours": IndexKind((CRITICAL_LOAD,), "h/yr"),
    "hours_below_contract": IndexKind(_GOODS, "h/yr"),
    "not_delivered": IndexKind(_GOODS, None),
    "share_delivered": IndexKind(
        _GOODS, SHARE, AT_LEAST, (OF_CONTRACT, OF_NO_FAILURES)
    ),
    "co2": IndexKind((WHOLE_SITE,), "t/yr"),
}
#: The indices no engine can judge yet: today's count takes an outage already running for a new one (issue 04).
NOT_YET_JUDGED = ("outage_frequency",)
#: The most hours a yearly figure can count.
HOURS_A_YEAR = 8760
#: Interruptions of any length, or only the long or the short ones (``Result.short_interruption`` is the boundary).
ANY_LENGTH, LONG, SHORT = "any", "long", "short"
DURATIONS = (ANY_LENGTH, LONG, SHORT)

#: The period of a project with one investment period.
SINGLE_PERIOD = "all"

CAPEX, LIFETIME_COST = "capex", "lifetime_cost"
MINIMISE = (CAPEX, LIFETIME_COST)
#: What a yearly cost contains: the investment in the row's units spread over their life, their fixed O&M, the running
#: cost (fuel, energy bought, CO2), the wear of battery cells (no payment: the extra for replacing them before the end of
#: their stated life) and the income from sales, which is negative.
CAPITAL, FIXED_OM, OPERATION, SALES = ("capital", "fixed_om", "operation", "sales")
CELL_WEAR = "cell_wear"
COST_PARTS = (CAPITAL, FIXED_OM, OPERATION, CELL_WEAR, SALES)
#: Whether a lifetime cost counts the cost of outages, such as the value of unserved energy.
OUTAGES_COUNTED, OUTAGES_LEFT_OUT = "counted", "left_out"
OUTAGE_COSTS = (OUTAGES_COUNTED, OUTAGES_LEFT_OUT)
#: Whose yearly cost it is: the whole site's, or the difference to the baseline.
OF_SITE, OF_DIFFERENCE = "site", "difference"
ANNUAL_OF = (OF_SITE, OF_DIFFERENCE)

#: A run that was cancelled or failed stores no result, so a step knows only these.
DONE, NOT_RUN = "done", "not_run"
STEP_STATUSES = (DONE, NOT_RUN)
#: The steps of a run, all of them in every result, in this order.
BASELINE, UPGRADE, OUTAGE_LOAD_FLOW, COMPLIANCE = STEPS = (
    "baseline",
    "upgrade",
    "outage_load_flow",
    "compliance",
)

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

#: Whether the site serves its load with this set when nothing fails. A solve stopped by a limit is no answer.
SERVED, NOT_SERVED, NOT_SOLVED = "served", "not_served", "not_solved"
DISPATCHES = (SERVED, NOT_SERVED, NOT_SOLVED)

HELD, BROKEN = "held", "broken"
LIMIT_STATES = (HELD, BROKEN, NOT_JUDGED)

#: ``Upgrade.outcome``. ``not_needed``: the baseline reaches the goal. ``proven``: the chosen set reaches it and every
#: cheaper one was simulated and does not. ``unreachable``: every offered set was simulated and none does.
#: ``no_goal``: nothing to search for. ``undecided``: anything else.
NOT_NEEDED, PROVEN, UNREACHABLE, UNDECIDED = (
    "not_needed",
    "proven",
    "unreachable",
    "undecided",
)
OUTCOMES = (NOT_NEEDED, PROVEN, UNREACHABLE, UNDECIDED, NO_GOAL)

NOT_VALIDATED, VALIDATED = "not_validated", "validated"

PASS, FAIL, OPEN = "pass", "fail", "unknown"
CHECK_STATUSES = (PASS, FAIL, OPEN, NOT_RUN, DOES_NOT_APPLY)

#: Why compliance was not run. A step that crashes on a usable model is a failed run, not one of these.
MODEL_ABSENT, MODEL_OUTDATED = "model_absent", "model_outdated"
NOT_RUN_CAUSES = (MODEL_ABSENT, MODEL_OUTDATED)

#: Which way something left out can move the figures.
WORSE, BETTER, EITHER = "worse", "better", "either"
EFFECTS = (WORSE, BETTER, EITHER)
#: The outage type of one event that takes several units (``Index.counted``).
COMMON_CAUSE = "common_cause"
#: Why a figure is not decided although its machines without failure data have a good and a bad case (``AssumedRange``):
#: some machines each change the answer alone; no single one does; no bad case is published; one of the two cases is
#: not decided by itself; not every machine was tried alone. The words of ``adequacy.assumed_ranges.Bracket.cause``.
ONE_ALONE, SEVERAL_TOGETHER, NO_BAD_CASE = "units", "several", "no_bad_end"
CASE_NOT_DECIDED, NOT_ALL_TRIED = "draws", "not_looked"
RANGE_CAUSES = (
    ONE_ALONE,
    SEVERAL_TOGETHER,
    NO_BAD_CASE,
    CASE_NOT_DECIDED,
    NOT_ALL_TRIED,
)
INDEPENDENT, OTHER_CAUSES = "independent_outages", "other_common_causes"
#: Lines of ``NOT_MODELLED`` that hold only for some studies: a site with a must-stay-on bus, and
#: maintenance windows on hours that stand for the whole year. The engine names them where they apply.
MUST_STAY_ON = ("must_stay_on_return", "must_stay_on_one_way")
MAINTENANCE_SEASON = "maintenance_season"
#: Reasons of a verdict that only sum up the grid checks: the page names each check instead.
CHECKS_FAIL = "At least one grid check fails"
CHECKS_OPEN = "Not every grid check is decided"
#: What no run counts and has no size for, in the words the user reads. It stands right beside the word "validated"
#: and does not refuse it (VALIDATED-1). ``OTHER_CAUSES`` applies where a common cause is stated, else ``INDEPENDENT``.
NOT_MODELLED = {
    "voltage_dips": "Voltage dips during a fault in the grid or on the site",
    # A relay or breaker that fails to clear a fault, and a trip without a fault, have library values:
    # they are counted, ``Sized``, or left out by the run, which refuses the word.
    "protection_settings": "Wrong protection settings that cut off more than the faulty part",
    "operating_errors": "Operating errors",
    "outside_events": "Events that the failure data do not include, such as a flood or a storm",
    INDEPENDENT: "One cause that takes out several units at the same time: units are taken to fail independently",
    OTHER_CAUSES: "Common causes other than the ones counted in this run",
    "must_stay_on_return": "What a must-stay-on bus sends back to the hub is not limited by the size of its feeders",
    "must_stay_on_one_way": "In the simulation, power can flow both ways through a feeder of a must-stay-on bus, even if the feeder runs one way only",
    MAINTENANCE_SEASON: "The modelled hours have no season, so a maintenance window has none either",
}
#: ``Sized.id`` of the faults of the switchgear that the units share, which the page names beside the answer.
SWITCHGEAR = "switchgear_faults"
#: The one type of the ``Cause`` that holds what was not split.
NOT_SPLIT = "not_split"
#: The ``LeftOut.id`` a result needs when no load flow says which share of the outage states was judged.
COVERAGE = "covered_share"

#: What a site version names. ``NONE`` is a value of the optional ones only.
SITE_INPUTS = (
    "network",
    "settings",
    "goal",
    "outage_data",
    "reliability_rules",
    "island_file",
    "grid_code",
)
NONE = "none"
OPTIONAL_INPUTS = ("island_file", "grid_code")


class ContractError(ValueError):
    """A record that does not satisfy the contract."""


def _need(cond: bool, message: str) -> None:
    if not cond:
        raise ContractError(message)


def _text(value: Any, what: str) -> None:
    _need(isinstance(value, str) and bool(value.strip()), f"{what} must be a text")


def _finite(value: Any, what: str) -> None:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    # Compared, not converted: a whole number too large for a float would raise OverflowError.
    _need(ok and -LARGEST < value < LARGEST, f"{what} must be a finite number")


def _number(value: Any, what: str) -> None:
    _finite(value, what)
    _need(value >= 0, f"{what} must be at least 0")


def _whole(value: Any, what: str, least: int = 0) -> None:
    _need(
        type(value) is int and least <= value <= MAX_WHOLE,
        f"{what} must be a whole number of at least {least}",
    )


def _share(value: Any, what: str) -> None:
    _number(value, what)
    _need(value <= 1, f"{what} is at most 1")


def _one_of(value: Any, allowed: tuple[str, ...], what: str) -> None:
    _need(value in allowed, f"{what} must be one of {', '.join(allowed)}")


def _once(items: Iterable[Any], what: str) -> None:
    items = list(items)
    _need(len(set(items)) == len(items), f"{what} appears once")


def _texts(items: tuple, what: str) -> None:
    """Texts a page shows as a list: none blank, none twice."""
    for x in items:
        _text(x, what)
    _once(items, what)


def _same(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6)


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
    """A part this site does not have, and why."""

    part: str
    reason: str

    def __post_init__(self):
        _one_of(self.part, PARTS, "an absent part")
        _text(self.reason, "why a part is absent")


@dataclass(frozen=True)
class Site:
    """The facts of the site. ``type`` is for display only: nothing may decide on it."""

    type: str | None
    grid: str
    critical_loads: tuple[str, ...] = ()
    periods: tuple[Period, ...] = (Period(SINGLE_PERIOD, 1.0),)
    absent: tuple[Absent, ...] = ()

    def __post_init__(self):
        if self.type is not None:
            _text(self.type, "a site's type")
        _one_of(self.grid, GRIDS, "a site's grid")
        _texts(self.critical_loads, "each critical load")
        _need(bool(self.periods), "a site needs at least one period")
        _once((p.name for p in self.periods), "each of a site's periods")
        _once((a.part for a in self.absent), "each absent part")


@dataclass(frozen=True)
class Product:
    """What the site promises to deliver besides power, whether a store may bridge an outage of it, and whether a
    bought-in amount counts as delivered. ``contract_by_period``, by the period's name, when the contract is not the same
    in every period: it names every period of the site, and ``contract`` is the first one's (``Result`` checks both)."""

    id: str
    label: str
    unit: str
    contract: float
    contract_unit: str
    store_may_bridge: bool
    source: Source
    bought_in_counts: bool = False
    contract_by_period: Mapping[str, float] | None = None

    def __post_init__(self):
        for what in ("id", "label", "unit", "contract_unit"):
            _text(getattr(self, what), f"a product's {what}")
        _number(self.contract, "a product's contract")
        if self.contract_by_period is None:
            return
        _need(bool(self.contract_by_period), "a contract by period names its periods")
        for period, contract in self.contract_by_period.items():
            _text(period, "a period of a product's contract")
            _number(contract, f"a product's contract in {period}")
            _need(
                contract > 0,
                f"a product without a contract in {period} is not supported: it would be a product that starts or ends "
                "with a period",
            )
        object.__setattr__(self, "contract_by_period", dict(self.contract_by_period))

    def __hash__(self) -> int:
        return hash((self.id, self.contract))


@dataclass(frozen=True)
class MakeUp:
    """How long after an outage a missing amount may still be made up, from real spare production."""

    days: float = 30.0
    source: Source = Source(ASSUMED, "one month, the app's default")

    def __post_init__(self):
        _number(self.days, "a make-up period")


def _check_index(what: str, x: Any) -> None:
    """The index, subject, unit, product and share of a target or a figure ``x`` fit together."""
    _need(x.index in INDICES, f"{what} has an index nobody knows: {x.index}")
    kind = INDICES[x.index]
    _need(x.subject in kind.subjects, f"{x.index} has no meaning for {x.subject}")
    _text(x.unit, f"{what}'s unit")
    _need(kind.unit in (None, x.unit), f"{x.index} is given in {kind.unit}")
    _need(
        (x.product is not None) == (x.subject == PRODUCT),
        f"{what} names a product exactly when its subject is one",
    )
    _one_of(x.duration, DURATIONS, f"{what}'s duration")
    _need(
        (x.share_of is not None) == (kind.unit == SHARE),
        f"{what} says what it is a share of exactly when it is one",
    )
    if x.share_of is not None:
        _one_of(x.share_of, kind.shares_of, f"what {what} is a share of")


@dataclass(frozen=True)
class Target:
    """One limit of the goal, for one scope. It holds in every period; there is no average over periods.
    ``make_up`` belongs to a product target only and is filled with the default when it is left out."""

    index: str
    subject: str
    rule: str
    limit: float
    unit: str
    source: Source
    product: str | None = None
    duration: str = ANY_LENGTH
    share_of: str | None = None
    make_up: MakeUp | None = None

    def __post_init__(self):
        _check_index("a target", self)
        rule = INDICES[self.index].rule
        _need(self.rule == rule, f"a target on {self.index} is a limit with {rule}")
        _number(self.limit, "a target's limit")
        if self.share_of in (OF_CONTRACT, OF_DEMAND):
            _share(self.limit, f"a target on a share of the {self.share_of}")
        if self.subject == PRODUCT and self.make_up is None:
            object.__setattr__(self, "make_up", MakeUp())
        _need(
            self.make_up is None or self.subject == PRODUCT,
            "only a product can be made up later",
        )

    @property
    def scope(self) -> tuple:
        return self.index, self.subject, self.product, self.duration


@dataclass(frozen=True)
class Goal:
    """What is minimised, and the limits to hold, one per scope. No target: the project has set none."""

    minimise: str
    targets: tuple[Target, ...] = ()
    products: tuple[Product, ...] = ()

    def __post_init__(self):
        _one_of(self.minimise, MINIMISE, "what is minimised")
        _need(
            len(self.targets) <= MAX_TARGETS,
            f"a goal has at most {MAX_TARGETS} limits",
        )
        _need(
            len(self.products) <= MAX_PRODUCTS,
            f"a goal has at most {MAX_PRODUCTS} products",
        )
        _once((p.id for p in self.products), "each product")
        _once((t.scope for t in self.targets), "a limit for each scope")
        known = {p.id: p for p in self.products}
        for t in self.targets:
            if t.product is None:
                continue
            _need(t.product in known, f"{t.product} is not a product of this goal")
            _need(
                INDICES[t.index].unit is not None
                or t.unit == known[t.product].contract_unit,
                f"a target on {t.product} is given in its contract's unit",
            )


@dataclass(frozen=True)
class Candidate:
    """One kind of unit on offer. Costs, size and outage data are per unit; ``sources`` has the source of every one
    that is set, by field name. Outages are either ``failures_per_year`` or ``unavailability`` (the share of the time
    a unit is out), with the repair time; ``common_cause_share`` is the share of its failures that take the whole
    ``common_cause_group``. One without a price has neither cost. One without outage data is not one that never fails:
    every set with it is held back (``Result``). A unit offered in several purchase years is one candidate per year (``stage``, a period of the
    site).
    ``annual_cost_eur`` is for display only: the yearly cost of a set comes from its own run (``Evaluated``)."""

    id: str
    label: str
    component: str
    kind: str
    unit_size: float
    unit: str
    max_units: int
    capex_eur: float | None
    annual_cost_eur: float | None
    sources: Mapping[str, Source]
    failures_per_year: float | None = None
    unavailability: float | None = None
    repair_h: float | None = None
    stage: str | None = None
    common_cause_group: str | None = None
    common_cause_share: float | None = None

    def __post_init__(self):
        for what in ("id", "label", "component", "unit"):
            _text(getattr(self, what), f"a candidate's {what}")
        _one_of(self.kind, KINDS, "a candidate's kind")
        _whole(self.max_units, "a candidate's max_units")
        figures = {
            k: getattr(self, k)
            for k in (
                "unit_size",
                "capex_eur",
                "annual_cost_eur",
                "failures_per_year",
                "unavailability",
                "repair_h",
                "common_cause_share",
            )
        }
        for what, value in figures.items():
            if value is not None or what == "unit_size":
                _number(value, f"a candidate's {what}")
        _need(self.unit_size > 0, "a candidate's unit_size must be above 0")
        for what in ("unavailability", "common_cause_share"):
            if figures[what] is not None:
                _share(figures[what], f"a candidate's {what}")
        _need(
            (self.capex_eur is None) == (self.annual_cost_eur is None),
            "a candidate has both its prices or neither",
        )
        rates = [self.failures_per_year, self.unavailability]
        _need(None in rates, "a candidate has one failure rate, not two")
        _need(
            (rates != [None, None]) == (self.repair_h is not None),
            "a failure rate comes with a repair time",
        )
        _need(
            (self.common_cause_group is None) == (self.common_cause_share is None),
            "a common-cause group comes with its share of the failures",
        )
        missing = [
            k for k, v in figures.items() if v is not None and k not in self.sources
        ]
        _need(not missing, f"a candidate has no source for {', '.join(missing)}")
        for key in self.sources:
            _need(
                figures.get(key) is not None,
                f"the source of {key} names no figure of this candidate",
            )


@dataclass(frozen=True)
class UnitSet:
    """How many units of each candidate. A count of 0 is left out, so equal sets compare equal."""

    counts: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self):
        for cid, k in self.counts.items():
            _text(cid, "a candidate id")
            _whole(k, f"the count of {cid}")
        object.__setattr__(
            self, "counts", {c: k for c, k in sorted(self.counts.items()) if k}
        )

    def __hash__(self) -> int:
        return hash(tuple(self.counts.items()))


@dataclass(frozen=True)
class SiteVersion:
    """The site a result is about: the fingerprint of each input it was made from (``SITE_INPUTS`` at least), under
    one id made from them and checked."""

    id: str
    inputs: Mapping[str, str]

    def __post_init__(self):
        missing = [k for k in SITE_INPUTS if k not in self.inputs]
        _need(not missing, f"a site version does not name {', '.join(missing)}")
        for k, v in self.inputs.items():
            _text(k, "a site input")
            _text(v, f"the fingerprint of {k}")
            _need(v != NONE or k in OPTIONAL_INPUTS, f"a site always has its {k}")
        _need(
            self.id == fingerprint(dict(self.inputs)),
            "the site version's id does not match its content",
        )


def site_version(inputs: Mapping[str, str]) -> SiteVersion:
    return SiteVersion(fingerprint(dict(inputs)), dict(inputs))


@dataclass(frozen=True)
class Amount:
    """An amount above 0 and its unit: the size of a unit, or the fixed amount that a share is a share of."""

    value: float
    unit: str

    def __post_init__(self):
        _number(self.value, "an amount")
        _need(self.value > 0, "an amount is above 0")
        _text(self.unit, "an amount's unit")


def _design_id(
    site_id: str,
    baseline: str,
    sizes: str,
    units: UnitSet,
    unit_sizes: Mapping[str, Amount],
) -> str:
    return fingerprint(
        {
            "site": site_id,
            "baseline": baseline,
            "sizes": sizes,
            "units": {
                c: [k, unit_sizes[c].value, unit_sizes[c].unit]
                for c, k in units.counts.items()
            },
        }
    )


@dataclass(frozen=True)
class DesignVersion:
    """One design: the site, the baseline it starts from with its ``sizes`` (``sizes_id``), the units added to that and
    the size of one of each. ``id`` is made from the five and checked."""

    id: str
    site_id: str
    baseline: str
    sizes: str
    units: UnitSet
    unit_sizes: Mapping[str, Amount]

    def __post_init__(self):
        _text(self.site_id, "a design's site id")
        _one_of(self.baseline, BASELINES, "a design's baseline")
        _text(self.sizes, "the sizes a design starts from")
        _need(
            set(self.unit_sizes) == set(self.units.counts),
            "a design has the size of each of its units",
        )
        made = _design_id(
            self.site_id, self.baseline, self.sizes, self.units, self.unit_sizes
        )
        _need(self.id == made, "the design version's id does not match its content")


def design_version(
    site: SiteVersion,
    baseline: str,
    units: UnitSet,
    candidates: Iterable[Candidate],
    sizes: str = NONE,
) -> DesignVersion:
    unit_sizes = {
        c.id: Amount(c.unit_size, c.unit) for c in candidates if c.id in units.counts
    }
    made = _design_id(site.id, baseline, sizes, units, unit_sizes)
    return DesignVersion(made, site.id, baseline, sizes, units, unit_sizes)


@dataclass(frozen=True)
class Draws:
    """How a sampled figure came about. ``looks``: how often the range was looked at, fixed beforehand; the
    ``confidence`` holds over all of them together."""

    count: int
    seed: int
    confidence: float
    looks: int

    def __post_init__(self):
        _whole(self.count, "the number of draws", 1)
        _whole(self.seed, "a seed")
        _need(0 < self.confidence < 1, "a confidence level is between 0 and 1")
        _whole(self.looks, "the number of looks", 1)


def _check_range(x: Any, what: str) -> None:
    for name in ("value", "low", "high"):
        _number(getattr(x, name), f"{what}'s {name}")
    _need(x.low <= x.value <= x.high, f"{what}'s range must hold its value")


@dataclass(frozen=True)
class Cause:
    """The part of a figure during which exactly these outage types were present together. One type alone is a cause
    of its own; two at once are a third, so nothing is counted twice. What was not split is one of its own too, with
    ``NOT_SPLIT`` as its only type. ``sampled``: from draws, else from a formula."""

    types: tuple[str, ...]
    value: float
    low: float
    high: float
    sampled: bool

    def __post_init__(self):
        _need(bool(self.types), "a cause needs its outage types")
        _once(self.types, "each outage type of a cause")
        _need(
            NOT_SPLIT not in self.types or len(self.types) == 1,
            "what was not split is a line of its own",
        )
        _check_range(self, "a cause")


@dataclass(frozen=True)
class Unjudged:
    """Something that could not be judged, and the most it can make the figure worse by, in the figure's unit."""

    reason: str
    adds: float

    def __post_init__(self):
        _text(self.reason, "the reason something was not judged")
        _number(self.adds, "what was not judged")
        _need(self.adds > 0, "what was not judged adds something")


@dataclass(frozen=True)
class Sized:
    """An effect that is not simulated but has a known size: the most it can make the figure worse by, in the figure's
    unit. A size for one figure is none for another; 0 is a size."""

    id: str
    text: str
    adds: float
    source: Source

    def __post_init__(self):
        _text(self.id, "an effect of known size")
        _text(self.text, "the words for an effect of known size")
        _number(self.adds, "an effect of known size")


@dataclass(frozen=True)
class Beside:
    """A second figure shown beside the one that counts, in its unit: with a help that the project does not state as
    certain (``BATTERY_HELP``, output shifted between running units), so nothing is decided on it. It can be better or
    worse. Without a value it has the reason it was not worked out."""

    id: str
    text: str
    value: float | None = None
    low: float | None = None
    high: float | None = None
    reason: str | None = None

    def __post_init__(self):
        _text(self.id, "a figure beside")
        _text(self.text, "the text of a figure beside")
        if self.reason is None:
            _check_range(self, "a figure beside")
            return
        _text(self.reason, "why a figure beside was not worked out")
        _need(
            self.value is None and self.low is None and self.high is None,
            "a figure beside that was not worked out has no value",
        )


@dataclass(frozen=True)
class Control:
    """An automatic control the project states, a requirement of every design that counts it: which battery relieves
    what, how fast, and the chance that it fails when it is needed."""

    battery: str
    protects: str
    response_s: float
    failure_chance: float
    source: Source

    def __post_init__(self):
        _text(self.battery, "the battery of a control")
        _text(self.protects, "what a control protects")
        _number(self.response_s, "a control's response time")
        _share(self.failure_chance, "a control's chance to fail")


@dataclass(frozen=True)
class BatteryUse:
    """How a design treats one of its batteries (``BATTERY_USES``), with the code (``BATTERY_CODES``) and the words for
    why where it does not count for sure."""

    battery: str
    use: str
    code: str | None = None
    reason: str | None = None

    def __post_init__(self):
        _text(self.battery, "a battery")
        _one_of(self.use, BATTERY_USES, "how a design treats a battery")
        if self.use in BATTERY_CODES:
            _one_of(self.code, BATTERY_CODES[self.use], f"why a battery is {self.use}")
            _text(self.reason, f"the words for why a battery is {self.use}")
        else:
            _need(
                self.code is None and self.reason is None,
                f"a battery that is {self.use} needs no reason",
            )


@dataclass(frozen=True)
class LeftOut:
    """Something not counted, in words the user reads, and which way it can move the figures."""

    id: str
    text: str
    effect: str

    def __post_init__(self):
        _text(self.id, "what is left out")
        _text(self.text, "the words for what is left out")
        _one_of(self.effect, EFFECTS, "the effect of what is left out")


@dataclass(frozen=True)
class Machine:
    """One machine, by its name in the network and its ``component``; a unit on offer has none, and its ``name`` is
    the id of the candidate."""

    name: str
    component: str | None = None

    def __post_init__(self):
        _text(self.name, "a machine's name")
        if self.component is not None:
            _text(self.component, "a machine's component")


@dataclass(frozen=True)
class AssumedRange:
    """The machines behind a figure whose failure data are a range, from an assumed good to an assumed bad case.
    ``cause`` (``RANGE_CAUSES``): why that leaves the figure undecided, None when both cases agree. ``deciding``: the
    machines it names, in groups of exactly alike ones. For ``ONE_ALONE`` that is every one that changes the answer
    alone, not only the one with the largest effect. The value of the figure is that of the bad case.
    ``good_only``: the machines without a published bad case, whatever the cause. They stand at their good one, so the
    figure may be too good: it reaches no goal, and shows no set better than another. No default, so that no engine
    forgets them; with ``NO_BAD_CASE`` they are the deciding ones."""

    machines: tuple[Machine, ...]
    cause: str | None = None
    deciding: tuple[tuple[Machine, ...], ...] = ()
    good_only: tuple[Machine, ...] = field(kw_only=True)

    def __post_init__(self):
        _need(self.machines, "an assumed range names its machines")
        _once(self.machines, "each machine with an assumed range")
        if self.cause is not None:
            _one_of(self.cause, RANGE_CAUSES, "why an assumed range is not decided")
        _need(
            bool(self.deciding) == (self.cause in (ONE_ALONE, NO_BAD_CASE)),
            "machines are named as deciding exactly when they are the cause",
        )
        _need(all(self.deciding), "a group of deciding machines is not empty")
        named = [m for group in self.deciding for m in group]
        _once(named, "each deciding machine")
        _need(
            set(named) <= set(self.machines),
            "a deciding machine is one with an assumed range",
        )
        _once(self.good_only, "each machine without a bad case")
        _need(
            set(self.good_only) <= set(self.machines),
            "a machine without a bad case is one with an assumed range",
        )
        _need(
            self.cause != NO_BAD_CASE or set(named) == set(self.good_only),
            "the machines without a bad case are the deciding ones when that is the cause",
        )


@dataclass(frozen=True)
class Index:
    """One figure of one design in one period.

    ``state`` other than ``judged`` has a reason and no value. A judged one has either ``draws`` and a range that goes
    beyond its value on the bad side, or ``proof``: the words for why it is exact. ``counted`` names the outage types in it (``unit``, ``grid``,
    ``feeder``, ``common_cause``, ``maintenance``, ``switch``) as inputs of the run, also where one adds nothing to this
    figure; ``causes`` splits it by them. ``covered`` is the share
    of the outage states a load flow judged, None without one. ``unjudged``, together, lies inside the range on the bad
    side, and so does ``sized``, the effects of known size that are not simulated. ``held_back``: what it does not count, so that it shows no goal reached, and a missed one only when all of
    that can only make it worse. ``reference``: what a share of a fixed amount is a share of.
    ``worst``: the most an energy can be, all of the demand, where the engine knows it. ``beside``: figures
    shown beside it. ``battery_matters``: whether in some draw a battery was held or its control was needed, so
    that the other treatment would have changed what it does; None without a battery and for the site as a whole. ``assumed``: the inputs behind it that are assumed.
    ``assumed_range``: its machines with an assumed good and bad case, None without one; with a ``cause`` it decides
    no goal."""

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
    share_of: str | None = None
    state: str = JUDGED
    reason: str | None = None
    draws: Draws | None = None
    proof: str | None = None
    counted: tuple[str, ...] = ()
    causes: tuple[Cause, ...] = ()
    covered: float | None = None
    unjudged: tuple[Unjudged, ...] = ()
    held_back: tuple[LeftOut, ...] = ()
    assumed: tuple[str, ...] = ()
    reference: Amount | None = None
    worst: float | None = None
    beside: tuple[Beside, ...] = ()
    battery_matters: bool | None = None
    sized: tuple[Sized, ...] = ()
    assumed_range: AssumedRange | None = None

    def __post_init__(self):
        _check_index("a figure", self)
        _text(self.period, "a figure's period")
        _one_of(self.state, INDEX_STATES, "a figure's state")
        _texts(self.counted, "each outage type a figure counts")
        _texts(self.assumed, "each assumed input behind a figure")
        if self.state != JUDGED:
            _text(self.reason, f"the reason a figure is {self.state}")
            _need(
                all(
                    x is None
                    for x in (
                        self.value,
                        self.low,
                        self.high,
                        self.draws,
                        self.proof,
                        self.covered,
                    )
                )
                and not self.unjudged
                and not self.sized
                and not self.causes
                and not self.beside
                and self.battery_matters is None
                and self.assumed_range is None,
                f"a figure that is {self.state} has no value",
            )
            return
        _need(self.index not in NOT_YET_JUDGED, f"no engine can judge {self.index} yet")
        _check_range(self, "a figure")
        if self.share_of in (OF_CONTRACT, OF_DEMAND):
            _share(self.high, f"a share of the {self.share_of}")
        _need(
            self.unit != "h/yr" or self.high <= HOURS_A_YEAR,
            f"a year has at most {HOURS_A_YEAR} hours",
        )
        if self.worst is not None:
            _need(
                self.index == "eens" and self.high <= self.worst,
                "only an energy names the most it can be, and never lies above it",
            )
        _need(
            (self.reference is not None)
            == (self.share_of in (OF_NO_FAILURES, OF_DEMAND)),
            "a figure names its reference exactly when it is a share of a fixed amount",
        )
        _need(
            self.share_of != OF_DEMAND or self.reference.unit == "MWh/yr",
            "the demand is given in MWh/yr",
        )
        _need(
            (self.draws is None) != (self.proof is None),
            "a figure has its draws, or the proof that it is exact",
        )
        if self.draws is None:
            _text(self.proof, "why a figure is exact")
        _once((x.id for x in self.held_back), "each thing a figure is held back by")
        _once((x.id for x in self.beside), "each figure beside")
        _need(
            self.battery_matters is None or self.subject != WHOLE_SITE,
            "a battery matters only for a figure of the outages",
        )
        self._check_coverage()
        self._check_causes()

    def _at_worst(self, value: float) -> bool:
        """Whether ``value`` cannot be worse: nothing delivered, every hour short, or no demand supplied."""
        if INDICES[self.index].rule == AT_LEAST:
            return value <= 0
        most = {"h/yr": HOURS_A_YEAR, SHARE: 1}.get(self.unit, self.worst)
        return most is not None and value >= most

    def _check_coverage(self) -> None:
        if self.covered is not None:
            _share(self.covered, "the covered share")
        _once((x.reason for x in self.unjudged), "each reason of what was not judged")
        _once((x.id for x in self.sized), "each effect of known size")
        _need(
            self.covered != 1 or not self.unjudged,
            "nothing is left unjudged when every outage state was",
        )
        adds = math.fsum(x.adds for x in (*self.unjudged, *self.sized))
        at_most = INDICES[self.index].rule == AT_MOST
        good = self.low if at_most else self.high
        # A share can be above 1, but no failure seen is exactly 1.
        best = 0 if at_most else 1
        _need(
            self.draws is None or good != self.value or self.value == best,
            "the range of a figure from draws goes beyond its value on the good side",
        )
        _need(
            # Where a battery's connection is not known, the range spans two figures (``Evaluated``).
            self.draws is not None
            or adds > 0
            or self.battery_matters
            or self.low == self.high,
            "an exact figure with nothing open has no range",
        )
        end = self.high if at_most else self.low
        room = self.high - self.value if at_most else self.value - self.low
        if self._at_worst(end):
            return
        _need(
            room >= adds or _same(room, adds),
            "the range must hold what was not judged and the effects of known size",
        )
        _need(
            # More than rounding above it.
            self.draws is None or room > adds * (1 + 1e-9),
            "the range of a figure from draws goes beyond its value on the bad side, and beyond what was not judged and the effects of known size",
        )

    def _check_causes(self) -> None:
        if not self.causes:
            return
        _need(INDICES[self.index].rule == AT_MOST, "a delivered share has no causes")
        _need(
            self.draws is not None or not any(c.sampled for c in self.causes),
            "an exact figure has no sampled cause",
        )
        _once((frozenset(c.types) for c in self.causes), "each cause")
        named = {t for c in self.causes for t in c.types}
        unknown = named - {*self.counted, NOT_SPLIT}
        _need(not unknown, "a cause names an outage type the figure does not count")
        _need(
            _same(math.fsum(c.value for c in self.causes), self.value),
            "the causes must add up to the figure",
        )

    @property
    def scope(self) -> tuple:
        return self.index, self.subject, self.product, self.duration

    def answers(self, target: Target) -> bool:
        return (*self.scope, self.unit, self.share_of) == (
            *target.scope,
            target.unit,
            target.share_of,
        )


def target_state(target: Target, figure: Index) -> str:
    """The state of ``target`` by ``figure`` alone (module docstring)."""
    if figure.state != JUDGED:
        return NOT_DECIDED
    if figure.covered not in (None, 1) and not figure.unjudged:
        return NOT_DECIDED
    assumed = figure.assumed_range
    if assumed is not None and assumed.cause is not None:
        return NOT_DECIDED
    if target.rule == AT_MOST:
        good, bad = figure.high <= target.limit, figure.low > target.limit
    else:
        good, bad = figure.low >= target.limit, figure.high < target.limit
    # Held back: never reached, and missed only when the rest can only make it worse.
    if figure.held_back and (good or {x.effect for x in figure.held_back} != {WORSE}):
        return NOT_DECIDED
    if good and assumed is not None and assumed.good_only:
        return NOT_DECIDED
    return REACHED if good else NOT_REACHED if bad else NOT_DECIDED


def _worst(states: Iterable[str]) -> str:
    states = set(states)
    return next((s for s in (NOT_REACHED, NOT_DECIDED) if s in states), REACHED)


def target_states(
    goal: Goal, indices: Iterable[Index], periods: Iterable[Period]
) -> tuple[str, ...]:
    """The state of each target, in the goal's order: missed in one period is missed, and a period without a figure
    leaves it undecided."""
    indices, periods, out = tuple(indices), tuple(periods), []
    for target in goal.targets:
        found = {
            i.period: target_state(target, i) for i in indices if i.answers(target)
        }
        out.append(_worst(found.get(p.name, NOT_DECIDED) for p in periods))
    return tuple(out)


@dataclass(frozen=True)
class LimitCheck:
    """Whether a set of units holds one of the project's own limits (``Result.limits``), and what it would take."""

    limit: str
    state: str
    reason: str = ""
    value: float | None = None
    needed: float | None = None
    unit: str | None = None

    def __post_init__(self):
        _text(self.limit, "a limit's id")
        _one_of(self.state, LIMIT_STATES, "a limit's state")
        if self.state != HELD:
            _text(self.reason, f"why a limit is {self.state}")
        for what in ("value", "needed"):
            if getattr(self, what) is not None:
                _finite(getattr(self, what), f"a limit's {what}")


@dataclass(frozen=True)
class Evaluated:
    """One set of units with its cost and its figures. The states are worked out (``evaluated``) and checked.
    ``annual_parts`` splits the yearly cost (``COST_PARTS``) and ``annual_of`` says whose it is; a saving or an income
    makes it negative, and the lifetime cost too. ``controls``: the automatic controls its figures count, which the
    design needs. ``batteries``: how each of its batteries is treated. A lifetime cost says whether it counts the cost of outages
    (``OUTAGE_COSTS``); one that does has a range, as has any other with something drawn in it. ``unpriced`` names the units without a price, by candidate: with one, every cost
    of this set is only the part that is known, and the set costs more than that. A set whose yearly cost is not known,
    because it or the site without upgrades is not served, has none and no parts."""

    design: DesignVersion
    capex_eur: float
    annual_cost_eur: float | None
    annual_parts: Mapping[str, float]
    indices: tuple[Index, ...]
    target_states: tuple[str, ...]
    goal_state: str
    lifetime_cost_eur: float | None = None
    dispatch: str = SERVED
    dispatch_reason: str | None = None
    limits: tuple[LimitCheck, ...] = ()
    unpriced: tuple[str, ...] = ()
    controls: tuple[Control, ...] = ()
    annual_of: str = OF_SITE
    lifetime_cost_low: float | None = None
    lifetime_cost_high: float | None = None
    outage_cost: str | None = None
    batteries: tuple[BatteryUse, ...] = ()

    def __post_init__(self):
        _number(self.capex_eur, "a set's capex")
        if self.annual_cost_eur is not None:
            _finite(self.annual_cost_eur, "a set's annual cost")
        _need(
            bool(self.annual_parts) == (self.annual_cost_eur is not None),
            "a yearly cost says what it contains",
        )
        for part, amount in self.annual_parts.items():
            _one_of(part, COST_PARTS, "a part of a yearly cost")
            _finite(amount, f"the {part} part of a yearly cost")
            _need(
                amount >= 0 or part in (OPERATION, CELL_WEAR, SALES),
                f"the {part} part of a yearly cost is not negative",
            )
        _need(
            self.annual_cost_eur is None
            or _same(math.fsum(self.annual_parts.values()), self.annual_cost_eur),
            "the parts of a yearly cost add up to it",
        )
        _one_of(self.annual_of, ANNUAL_OF, "whose yearly cost it is")
        self._check_lifetime()
        _one_of(self.dispatch, DISPATCHES, "a set's dispatch")
        if self.dispatch != SERVED:
            _text(self.dispatch_reason, f"why a set is {self.dispatch}")
        _once(((*i.scope, i.period) for i in self.indices), "a figure for each scope")
        _once((x.limit for x in self.limits), "each limit of a set")
        _once(((x.battery, x.protects) for x in self.controls), "each control")
        self._check_batteries()
        self._check_figures()

    def _check_batteries(self) -> None:
        _once((x.battery for x in self.batteries), "each battery")
        _need(
            {x.battery for x in self.controls}
            == {x.battery for x in self.batteries if x.use == BATTERY_CONTROLLED},
            "a set names a control for exactly the batteries that count by one",
        )
        uses = {x.use for x in self.batteries}
        held = uses & {BATTERY_HELD, BATTERY_UNKNOWN}
        beside = BATTERY_HELP if held else WITHOUT_CONTROL
        for i in self.indices:
            if i.state == JUDGED and i.subject != WHOLE_SITE:
                _need(
                    (i.battery_matters is not None) == bool(self.batteries),
                    "a figure says whether a battery matters exactly when the design has one",
                )
            _need(
                not i.battery_matters or held or BATTERY_CONTROLLED in uses,
                "a battery that is never held and has no control does not matter",
            )
            _need(
                {x.id for x in i.beside} & {BATTERY_HELP, WITHOUT_CONTROL}
                <= ({beside} if i.battery_matters else set()),
                "beside a figure stands the other treatment of its batteries, and only where it matters",
            )
            _need(
                BATTERY_UNKNOWN in uses
                or i.draws is not None
                or i.unjudged
                or any(x.adds for x in i.sized)
                or i.low == i.high,
                "only an unknown connection gives an exact figure with nothing open a range",
            )
            # The help is beside, so with no battery held the connection of one is unknown.
            if BATTERY_HELD not in uses:
                _need(
                    all(
                        i.low <= x.value <= i.high
                        for x in i.beside
                        if x.id == BATTERY_HELP and x.reason is None
                    ),
                    "where a connection is unknown, the range spans both figures",
                )

    def _check_figures(self) -> None:
        """The figures of one period against each other."""
        value = {
            (*i.scope, i.period): i.value for i in self.indices if i.state == JUDGED
        }
        for (index, subject, product, duration, period), own in value.items():
            if INDICES[index].rule == AT_MOST and duration == ANY_LENGTH:
                parts = math.fsum(
                    value.get((index, subject, product, d, period), 0.0)
                    for d in (LONG, SHORT)
                )
                _need(
                    parts <= own or _same(parts, own),
                    "long and short interruptions are no more than all of them",
                )
                both = all(
                    (index, subject, product, d, period) in value for d in (LONG, SHORT)
                )
                _need(
                    not both or _same(parts, own),
                    "long and short interruptions are together all of them",
                )
            energy = value.get(("eens", subject, product, duration, period))
            _need(
                index != "lole" or energy is None or (energy > 0) == (own > 0),
                "energy is missing exactly when hours are short",
            )
        for i in self.indices:
            if i.state != JUDGED or i.index != "eens_share":
                continue
            energy = value.get(("eens", *i.scope[1:], i.period))
            _need(
                energy is None or _same(energy, i.value * i.reference.value),
                "the share of the demand and the missing energy are the same figure",
            )
        self._check_critical()

    def _check_critical(self) -> None:
        """All load contains the critical load, so the critical load is not short while all load is served."""
        judged = {(*i.scope, i.period): i for i in self.indices if i.state == JUDGED}
        for i in judged.values():
            whole = judged.get((i.index, ALL_LOAD, i.product, i.duration, i.period))
            if whole is None or i.subject != CRITICAL_LOAD or i.duration == SHORT:
                continue
            # A share of the smaller demand of the critical load can be the larger share, so the energy is compared.
            part = i.reference.value / whole.reference.value if i.reference else 1.0
            _need(
                part <= 1 or _same(part, 1.0),
                "the demand of the critical load is part of all demand",
            )
            if i.index == "outage_frequency":
                # One long outage of the whole site can hold several short ones of the critical load.
                fits = i.duration != ANY_LENGTH or whole.value > 0 or i.value == 0
            elif i.draws and whole.draws:
                own = i.value * part
                fits = own <= whole.value or _same(own, whole.value)
            else:
                own = i.low * part
                fits = own <= whole.high or _same(own, whole.high)
            _need(
                fits,
                "the critical load is short only while all load is, which contains it",
            )

    def _check_lifetime(self) -> None:
        cost, ends = (
            self.lifetime_cost_eur,
            (self.lifetime_cost_low, self.lifetime_cost_high),
        )
        _need(
            (self.outage_cost in OUTAGE_COSTS)
            if cost is not None
            else self.outage_cost is None,
            "a lifetime cost says whether it counts the cost of outages",
        )
        if cost is not None:
            _finite(cost, "a set's lifetime cost")
        if ends == (None, None):
            _need(
                self.outage_cost != OUTAGES_COUNTED,
                "a lifetime cost with the cost of outages has a range",
            )
            return
        _need(None not in ends, "the range of a lifetime cost has both ends")
        _need(cost is not None, "a set has the range of a lifetime cost it has")
        low, high = ends
        for end in ends:
            _finite(end, "an end of a lifetime cost")
        _need(low <= cost <= high, "a lifetime cost's range must hold its value")
        _need(
            self.outage_cost != OUTAGES_COUNTED
            or high > cost
            or not any(i.draws for i in self.indices)
            # The baseline does not differ from itself.
            or (self.annual_of == OF_DIFFERENCE and not self.units.counts),
            "the range of a lifetime cost with drawn outages goes beyond its value",
        )

    @property
    def units(self) -> UnitSet:
        return self.design.units

    @property
    def breaks(self) -> tuple[str, ...]:
        """The project's limits this set breaks."""
        return tuple(x.limit for x in self.limits if x.state == BROKEN)

    def fits(self, ignore_limits: bool = False) -> bool | None:
        """Whether this set is an answer: it reaches the goal, serves the load when nothing fails and holds the
        project's limits. None: not known."""
        limits = () if ignore_limits else tuple(x.state for x in self.limits)
        missed = self.goal_state == NOT_REACHED or self.dispatch == NOT_SERVED
        if missed or BROKEN in limits:
            return False
        if (
            self.goal_state == REACHED
            and self.dispatch == SERVED
            and NOT_JUDGED not in limits
        ):
            return True
        return None


def evaluated(
    design: DesignVersion,
    site: Site,
    goal: Goal,
    capex_eur: float,
    annual_parts: Mapping[str, float] | None,
    indices: Iterable[Index],
    **more: Any,
) -> Evaluated:
    """``annual_parts``: None where the yearly cost is not known."""
    rows = tuple(indices)
    states = target_states(goal, rows, site.periods)
    return Evaluated(
        design,
        capex_eur,
        None if annual_parts is None else math.fsum(annual_parts.values()),
        annual_parts or {},
        rows,
        states,
        _worst(states) if states else NO_GOAL,
        **more,
    )


@dataclass(frozen=True)
class Dimensioned:
    """One asset that first dimensioning adds, so that the load is served when nothing fails."""

    asset: str
    amount: float
    unit: str
    capex_eur: float | None
    source: Source

    def __post_init__(self):
        _text(self.asset, "a dimensioned asset")
        _text(self.unit, "a dimensioned asset's unit")
        _number(self.amount, "a dimensioned asset's amount")
        if self.capex_eur is not None:
            _number(self.capex_eur, "a dimensioned asset's capex")


def sizes_id(dimensioned: Iterable[Dimensioned]) -> str:
    """The sizes a design starts from: ``NONE``, or the fingerprint of what first dimensioning adds. What the site has
    already is in its network."""
    sizes = {x.asset: [x.amount, x.unit] for x in dimensioned}
    return fingerprint(sizes) if sizes else NONE


@dataclass(frozen=True)
class Baseline:
    """The site without upgrades, and which of the three meanings of that was used. One that could not be worked
    out has a reason and no figures. ``batteries`` and ``no_outage_data`` name the units it already has that are
    batteries, and those without outage data; both are always stated, so nothing passes by being forgotten."""

    kind: str
    note: str
    result: Evaluated | None
    batteries: tuple[str, ...]
    no_outage_data: tuple[str, ...]
    dimensioned: tuple[Dimensioned, ...] = ()
    reason: str | None = None

    def __post_init__(self):
        _one_of(self.kind, BASELINES, "a baseline's kind")
        _text(self.note, "a baseline's note")
        _once((x.asset for x in self.dimensioned), "each dimensioned asset")
        _once(self.batteries, "each battery of a baseline")
        _once(self.no_outage_data, "each unit without outage data")
        if self.result is None:
            _text(self.reason, "why a baseline has no figures")
            return
        _need(
            self.result.design.baseline == self.kind,
            "a baseline's figures are of its own kind",
        )
        _need(
            self.result.design.sizes == sizes_id(self.dimensioned),
            "a baseline's figures are of its own sizes",
        )
        _need(not self.result.units.counts, "a baseline adds no unit")


@dataclass(frozen=True)
class SearchLimit:
    """Why not every offered set was simulated: more than ``sets`` take too long, as measured (``reason``)."""

    sets: int
    reason: str

    def __post_init__(self):
        _whole(self.sets, "the limit of a search", 1)
        _text(self.reason, "how the limit of a search was measured")


@dataclass(frozen=True)
class Cut:
    """The stored rows are not all: ``simulated`` sets were simulated, ``cheaper`` of them may cost less than the
    chosen one."""

    simulated: int
    cheaper: int

    def __post_init__(self):
        _whole(self.simulated, "the sets simulated", 1)
        _whole(self.cheaper, "the cheaper sets")


@dataclass(frozen=True)
class Upgrade:
    """What the search found. ``simulated`` is every set simulated, in the order of ``cost_key``; ``chosen`` and
    ``without_limits`` are places in it. ``chosen``: the cheapest set that is an answer, or when none is known to be,
    one that no other is closer to the goal than. ``without_limits``: the cheapest one when the project's own limits are ignored. ``confirmed``: the
    chosen set again on fresh draws, needed when it is an answer from draws; the goal state is then this one's. ``curves``: per target, the places of the sets no other
    beats on both cost and that target. ``of``: how many sets are on offer."""

    chosen: int
    simulated: tuple[Evaluated, ...]
    curves: tuple[tuple[int, ...], ...]
    outcome: str
    of: int
    confirmed: Evaluated | None = None
    without_limits: int | None = None
    limit: SearchLimit | None = None
    cut: Cut | None = None

    def __post_init__(self):
        _one_of(self.outcome, OUTCOMES, "an upgrade's outcome")
        _whole(self.of, "the sets on offer", 1)
        for k in (self.chosen, self.without_limits):
            if k is not None:
                _whole(k, "a place among the simulated sets")
                _need(k < len(self.simulated), "that set was not simulated")
        if self.cut is not None:
            _need(
                self.count > len(self.simulated)
                and self.chosen <= self.cut.cheaper < self.count,
                "the numbers of a cut result do not fit its rows",
            )
        _need(self.count <= self.of, "more sets simulated than there are")
        _need(
            self.count == self.of
            or (self.limit is not None and self.of > self.limit.sets),
            "sets are left out only above a measured limit, which the result names",
        )

    @property
    def count(self) -> int:
        """How many sets were simulated, stored or not."""
        return self.cut.simulated if self.cut else len(self.simulated)

    @property
    def row(self) -> Evaluated:
        return self.simulated[self.chosen]

    @property
    def answer(self) -> Evaluated:
        """The chosen set with the figures that count: those on fresh draws when there are any."""
        return self.confirmed or self.row


def _prices(candidates: Iterable[Candidate]) -> dict[str, float | None]:
    return {c.id: c.capex_eur for c in candidates}


def _missing(units: UnitSet, prices: Mapping[str, float | None]) -> dict[str, int]:
    """The units of a set that have no price."""
    return {c: k for c, k in units.counts.items() if prices[c] is None}


def _capex(units: UnitSet, prices: Mapping[str, float | None]) -> float:
    """The part of a set's capex that is known."""
    return math.fsum(k * (prices[c] or 0.0) for c, k in units.counts.items())


def cost_key(units: UnitSet, cost: float, missing: int = 0) -> tuple:
    """The order of the sets: by the number of units without a price (``missing``), by cost to the cent, then by the
    number of units, then by their names."""
    counts = units.counts
    return missing, round(cost, 2), sum(counts.values()), tuple(counts.items())


def capex_key(units: UnitSet, prices: Mapping[str, float | None]) -> tuple:
    return cost_key(units, _capex(units, prices), sum(_missing(units, prices).values()))


def goal_key(goal: Goal, prices: Mapping[str, float | None], row: Evaluated) -> tuple:
    if goal.minimise == CAPEX:
        return capex_key(row.units, prices)
    missing, cost = sum(_missing(row.units, prices).values()), row.lifetime_cost_eur
    _need(cost is not None or missing, "a set has no lifetime cost")
    # Without a price even the known part can be open: nothing is known to be cheaper then.
    return cost_key(row.units, -math.inf if cost is None else cost, missing)


def _may_cost_less(key: tuple, units: UnitSet, than: tuple, needs: dict) -> bool:
    """Whether a set (``key``, ``units``) comes before another (its key ``than``, its units without a price ``needs``)
    for some value of the missing prices."""
    return (
        key < than
        or key[1] < than[1]
        or -math.inf in (key[1], than[1])
        or any(units.counts.get(c, 0) < k for c, k in needs.items())
    )


def _offered_before(
    candidates: tuple[Candidate, ...], chosen: UnitSet
) -> set[UnitSet] | None:
    """Every offered set that may cost less than ``chosen`` by capex; None when there are too many to walk through."""
    prices = _prices(candidates)
    needs = _missing(chosen, prices)
    than = capex_key(chosen, prices)
    # With a price missing in the chosen set, a set without that unit may cost less whatever its own cost is.
    most = math.inf if needs else than[1] + 0.01
    found = [({}, 0.0)]
    for c in candidates:
        grown = []
        for counts, cost in found:
            for k in range(c.max_units + 1):
                total = cost + k * (c.capex_eur or 0.0)
                if total > most:
                    break
                grown.append(({**counts, c.id: k}, total))
                if len(grown) > MAX_SETS:
                    return None
        found = grown
    out = set()
    for counts, _ in found:
        u = UnitSet(counts)
        if _may_cost_less(capex_key(u, prices), u, than, needs):
            out.add(u)
    return out


def _ranges_overlap(row: Evaluated, upgrade: Upgrade) -> bool:
    """Whether the lifetime cost of ``row`` may lie below the answer's, by their ranges. The answer has two when it was
    confirmed on fresh draws, and the one that ends higher counts."""
    ends = [r.lifetime_cost_high for r in (upgrade.row, upgrade.answer)]
    if None in (row.lifetime_cost_low, *ends):
        return False
    return row.lifetime_cost_low < max(ends)


def _before(goal: Goal, candidates: Iterable[Candidate], upgrade: Upgrade) -> list[int]:
    """The places of the simulated sets that may cost less than the chosen one."""
    prices = _prices(candidates)
    than = goal_key(goal, prices, upgrade.row)
    needs = _missing(upgrade.row.units, prices)
    return [
        k
        for k, r in enumerate(upgrade.simulated)
        if k != upgrade.chosen
        and (
            _may_cost_less(goal_key(goal, prices, r), r.units, than, needs)
            or (goal.minimise == LIFETIME_COST and _ranges_overlap(r, upgrade))
        )
    ]


def search_outcome(
    goal: Goal, candidates: tuple[Candidate, ...], upgrade: Upgrade
) -> str:
    """What the rows of ``upgrade`` show, whatever it says itself."""
    if not goal.targets:
        return NO_GOAL
    row, fresh = upgrade.row, upgrade.confirmed
    fits = [r.fits() for r in upgrade.simulated]
    if True not in fits:
        done = None not in fits and upgrade.count == upgrade.of
        return UNREACHABLE if done else UNDECIDED
    if (fresh or row).goal_state != REACHED or (
        fresh is None and any(i.draws for i in row.indices)
    ):
        return UNDECIDED
    before = _before(goal, candidates, upgrade)
    if any(fits[k] is not False for k in before):
        return UNDECIDED
    if goal.minimise != CAPEX:
        # Only the simulation gives a lifetime cost, so a set left out could be cheaper.
        if upgrade.count < upgrade.of:
            return UNDECIDED
    elif upgrade.cut is not None or upgrade.count < upgrade.of:
        offered = _offered_before(candidates, row.units)
        if offered is None:
            return UNDECIDED
        if upgrade.cut is not None:
            if len(offered) != upgrade.cut.cheaper:
                return UNDECIDED
        elif offered != {upgrade.simulated[k].units for k in before}:
            return UNDECIDED
    return PROVEN if row.units.counts else NOT_NEEDED


@dataclass(frozen=True)
class Check:
    """One grid check of the design, as its engine reported it. ``low_limit`` and ``high_limit``: the lowest and the
    highest value allowed. ``remedy``: what would make a failed one pass. ``assumed``: the inputs behind it that are
    assumed, in the words of ``Index.assumed``; None when that is not known, said by the engine and never by default."""

    id: str
    label: str
    status: str
    detail: str
    engine: str
    source: Source
    value: float | None = None
    low_limit: float | None = None
    high_limit: float | None = None
    unit: str | None = None
    period: str = SINGLE_PERIOD
    remedy: str | None = None
    assumed: tuple[str, ...] | None = field(kw_only=True)

    def __post_init__(self):
        if self.assumed is not None:
            _texts(self.assumed, "each assumed input behind a check")
        for what in ("id", "label", "engine", "period"):
            _text(getattr(self, what), f"a check's {what}")
        _one_of(self.status, CHECK_STATUSES, "a check's status")
        if self.status not in (PASS, FAIL):
            _text(self.detail, f"the reason a check is {self.status}")
        for what in ("value", "low_limit", "high_limit"):
            if getattr(self, what) is not None:
                _finite(getattr(self, what), f"a check's {what}")
        low, high = self.low_limit, self.high_limit
        _need(
            low is None or high is None or low <= high,
            "a check's lowest value is not above its highest",
        )
        if (low is None and high is None) or self.status not in (PASS, FAIL):
            return
        _need(
            self.status == FAIL or self.value is not None,
            "a check that passes a limit has its value",
        )
        if self.value is not None:
            inside = (low is None or self.value >= low) and (
                high is None or self.value <= high
            )
            _need(
                inside == (self.status == PASS),
                "a check does not pass beyond its limit, and does not fail inside it",
            )


@dataclass(frozen=True)
class Pinned:
    """Something a step ran with, by name and content."""

    name: str
    fingerprint: str

    def __post_init__(self):
        _text(self.name, "what a step ran with")
        _text(self.fingerprint, "the fingerprint of what a step ran with")


@dataclass(frozen=True)
class Compliance:
    """The grid checks of exactly ``design``, with the grid code and the control strategy they ran with. It never
    passes over a failed or an open check. One that was not run has its ``cause`` (``NOT_RUN_CAUSES``) and the
    reason."""

    design: DesignVersion
    status: str
    checks: tuple[Check, ...]
    grid_code: Pinned | None = None
    strategy: Pinned | None = None
    reason: str | None = None
    cause: str | None = None

    def __post_init__(self):
        _one_of(self.status, CHECK_STATUSES, "a compliance status")
        if self.status in (NOT_RUN, DOES_NOT_APPLY):
            _text(self.reason, f"the reason compliance is {self.status}")
            _need(not self.checks, f"compliance that is {self.status} has no checks")
        else:
            _need(self.strategy is not None, "compliance names its control strategy")
        _need(
            (self.cause is not None) == (self.status == NOT_RUN),
            "compliance has a cause exactly when it was not run",
        )
        if self.cause is not None:
            _one_of(self.cause, NOT_RUN_CAUSES, "why compliance was not run")
        if self.reason is not None:
            _text(self.reason, "the reason beside a compliance status")
        _once(((c.id, c.period) for c in self.checks), "each check of a period")
        found = {c.status for c in self.checks}
        _need(
            (self.status == FAIL) == (FAIL in found),
            "compliance is a fail exactly when it has a failed check",
        )
        _need(
            self.status != PASS or PASS in found and found <= {PASS, DOES_NOT_APPLY},
            "compliance passes only when every check does",
        )
        _need(
            self.status != OPEN or self.reason or found & {OPEN, NOT_RUN},
            "compliance is unknown because of an open check, or says why",
        )


@dataclass(frozen=True)
class Step:
    """One step of the run: which engine did it, in which version, how long it took, what it contributed."""

    name: str
    status: str
    engine: str
    version: str
    seconds: float
    contributed: str = ""
    reason: str | None = None

    def __post_init__(self):
        _one_of(self.name, STEPS, "a step's name")
        _text(self.engine, "a step's engine")
        _text(self.version, "a step's engine version")
        _one_of(self.status, STEP_STATUSES, "a step's status")
        _number(self.seconds, "a step's seconds")
        if self.status != DONE:
            _text(self.reason, f"the reason a step is {self.status}")


@dataclass(frozen=True)
class Verdict:
    state: str
    reasons: tuple[str, ...]

    def __post_init__(self):
        _one_of(self.state, (VALIDATED, NOT_VALIDATED), "a verdict")
        _need(
            bool(self.reasons) == (self.state == NOT_VALIDATED),
            "a verdict has a reason exactly when it is not validated",
        )
        _texts(self.reasons, "each of a verdict's reasons")


@dataclass(frozen=True)
class TimeBasis:
    """The hours the model covers, and whether the yearly figures are scaled up from them. ``same_all_year``: no input
    changes over the year, so the hours stand for all of it; with the reason. ``repeated_series``: the inputs whose year
    is a shorter run in copies, by name; without a default, so that a run that never looked cannot pass for one that
    found none."""

    hours: int
    scaled_to_year: bool
    repeated_series: tuple[str, ...]
    same_all_year: bool = False
    reason: str | None = None

    def __post_init__(self):
        _whole(self.hours, "the hours a model covers", 1)
        _need(
            self.scaled_to_year or self.hours >= HOURS_A_YEAR,
            "yearly figures from a part of the year are scaled up",
        )
        _texts(self.repeated_series, "each series that repeats")
        _need(
            not (self.same_all_year and self.repeated_series),
            "a series that repeats is one that changes over the year",
        )
        if self.same_all_year:
            _text(self.reason, "why the hours stand for the whole year")


@dataclass(frozen=True)
class InputValue:
    """One input as it was at the run, so a later reader can say what changed and from which value. ``source``: None when
    it is not known, said by the engine and never by default. One that the user only confirmed stays "assumed"."""

    id: str
    label: str
    value: str | float | None
    unit: str = ""
    source: Source | None = field(kw_only=True)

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
class ProjectLimit:
    """A limit the project itself sets (its island rule), which the search keeps to."""

    id: str
    label: str
    source: Source

    def __post_init__(self):
        _text(self.id, "a project limit's id")
        _text(self.label, "a project limit's label")


@dataclass(frozen=True)
class Result:
    """One integrated design run (module docstring). ``other_baselines`` can hold the other meanings of "without
    upgrades", each with its figures or the reason it has none. ``left_out``: what this run left out. ``not_modelled``: what
    no run counts (ids of ``NOT_MODELLED``), as it applied to this one. Amounts are in ``currency`` of ``money_year``. A run
    that was cancelled or failed has no result; a search that ended at its limit is done, with the outcome undecided."""

    site_version: SiteVersion
    site: Site
    goal: Goal
    candidates: tuple[Candidate, ...]
    baseline: Baseline
    upgrade: Upgrade
    compliance: Compliance
    steps: tuple[Step, ...]
    verdict: Verdict
    left_out: tuple[LeftOut, ...]
    not_modelled: tuple[str, ...]
    time: TimeBasis
    money_year: int
    limits: tuple[ProjectLimit, ...] = ()
    inputs: tuple[InputValue, ...] = ()
    other_baselines: tuple[Baseline, ...] = ()
    short_interruption: Boundary | None = None
    currency: str = "EUR"
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self):
        _need(
            self.schema_version == SCHEMA_VERSION,
            "the result was stored under another schema version",
        )
        _one_of(self.currency, ("EUR",), "a result's currency")
        _whole(self.money_year, "a result's money year", 1900)
        for items, what in (
            (self.candidates, "each candidate"),
            (self.limits, "each project limit"),
            (self.inputs, "each input"),
            (self.left_out, "each thing left out"),
        ):
            _once((x.id for x in items), what)
        _need(
            {c.stage for c in self.candidates}
            <= {None, *(p.name for p in self.site.periods)},
            "a candidate is bought in a period of the site",
        )
        _need(
            tuple(s.name for s in self.steps) == STEPS,
            f"a result has its steps in order: {', '.join(STEPS)}",
        )
        self._check_steps()
        baselines = (self.baseline, *self.other_baselines)
        _once((b.kind for b in baselines), "each kind of baseline")
        for row in self._rows():
            self._check_row(row)
        self._check_together()
        self._check_upgrade()
        self._check_compliance()
        self._check_validated()

    def _rows(self) -> list[Evaluated]:
        found = [b.result for b in (self.baseline, *self.other_baselines)]
        found += [*self.upgrade.simulated, self.upgrade.confirmed]
        return [r for r in found if r is not None]

    def _ran(self, name: str) -> bool:
        return self.steps[STEPS.index(name)].status == DONE

    def _check_steps(self) -> None:
        for name in (BASELINE, UPGRADE):
            _need(self._ran(name), f"a stored result has its {name} step done")
        _need(
            self._ran(COMPLIANCE) == (self.compliance.status != NOT_RUN),
            "compliance was run exactly when its step is done",
        )
        no_model = "electrical_model" in {a.part for a in self.site.absent}
        _need(
            no_model == (self.compliance.cause == MODEL_ABSENT),
            "compliance is not run for a missing electrical model exactly when the site has none",
        )
        _need(
            self.compliance.status != DOES_NOT_APPLY or self.site.grid == GRID_ABSENT,
            "compliance applies to every site with a grid connection",
        )
        _need(
            self._ran(COMPLIANCE) or not self._ran(OUTAGE_LOAD_FLOW),
            "no load flow without an electrical model to use",
        )

    def _check_together(self) -> None:
        """What has to be the same in every row, and what the load flow of the outage states has to have judged."""
        names = [p.name for p in self.site.periods]
        for product in self.goal.products:
            by_period = product.contract_by_period
            if by_period is not None:
                _need(
                    set(by_period) == set(names),
                    f"the contract of {product.id} by period names every period of the site and no other",
                )
                _need(
                    by_period[names[0]] == product.contract,
                    f"the contract of {product.id} is the one of the site's first period",
                )
        rows = self._rows()
        priced = [r for r in rows if r.annual_cost_eur is not None]
        _need(
            len({r.annual_of for r in rows}) == 1
            and len({frozenset(r.annual_parts) for r in priced}) <= 1,
            "the yearly cost contains the same parts in every row",
        )
        living = [r for r in rows if r.lifetime_cost_eur is not None]
        _need(
            len({(r.outage_cost, r.lifetime_cost_low is None) for r in living}) <= 1,
            "the lifetime cost counts the cost of outages in every row or in none, and has a range in every row or in none",
        )
        first_row = self.baseline.result
        _need(
            first_row is None
            or first_row.annual_of == OF_SITE
            or (
                _same(first_row.annual_cost_eur or 0, 0)
                and all(
                    _same(x or 0, 0)
                    for x in (
                        first_row.lifetime_cost_eur,
                        first_row.lifetime_cost_low,
                        first_row.lifetime_cost_high,
                    )
                )
            ),
            "the baseline does not differ from itself",
        )
        for i in (i for r in (first_row, self.upgrade.answer) if r for i in r.indices):
            _need(
                not i.battery_matters
                or {x.id for x in i.beside} & {BATTERY_HELP, WITHOUT_CONTROL},
                "where a battery matters, the baseline and the answer show the other figure beside",
            )
        references: dict[tuple, Amount] = {}
        for i in (i for r in rows for i in r.indices if i.reference is not None):
            first = references.setdefault((*i.scope, i.period), i.reference)
            _need(
                i.reference == first,
                "a share has the same reference in every row of a period",
            )

        counted: dict[tuple, frozenset] = {}
        for i in (i for r in rows for i in r.indices if i.state == JUDGED):
            same = frozenset(i.counted)
            _need(
                counted.setdefault((*i.scope, i.period), same) == same,
                "a figure counts the same outages in every row of a period",
            )

        first = self.baseline.result
        start = first.indices if first else ()
        there = {(*i.scope, i.period): i for i in self.upgrade.answer.indices}
        for i in start:
            after = there.get((*i.scope, i.period))
            _need(
                after is None
                or after.state != JUDGED
                or {x.id for x in i.sized} <= {x.id for x in after.sized},
                "an effect of known size that the site has is also in the answer",
            )
        confidence: dict[tuple, float] = {}
        for i in (
            i for r in rows if r is not self.upgrade.confirmed for i in r.indices
        ):
            _need(
                i.draws is None
                or confidence.setdefault((*i.scope, i.period), i.draws.confidence)
                == i.draws.confidence,
                "a figure from draws has one confidence in every row of a period",
            )
        controls: dict[tuple, Control] = {}
        for x in (x for r in rows for x in r.controls):
            _need(
                controls.setdefault((x.battery, x.protects), x) == x,
                "the project states the same control in every row",
            )
        without = {
            x.battery for r in rows for x in r.batteries if x.code in NOTHING_STATED
        }
        _need(
            not without & {battery for battery, _ in controls},
            "a battery with no control is controlled in none of the rows",
        )

        def shares(some: Iterable[Evaluated]) -> set[float | None]:
            return {
                i.covered
                for r in some
                for i in r.indices
                if i.state == JUDGED and i.subject != WHOLE_SITE
            }

        if self._ran(OUTAGE_LOAD_FLOW):
            _need(
                None not in shares([self.upgrade.answer]),
                "after a load flow the answer says which share it judged",
            )
            return
        _need(shares(rows) <= {None}, "without a load flow no share was judged")
        _need(
            COVERAGE in {x.id for x in self.left_out},
            "without a load flow the share judged is named as left out",
        )

    def _check_row(self, row: Evaluated) -> None:
        _need(
            row.design.site_id == self.site_version.id,
            "every row must be of the result's site version",
        )
        offered = {c.id: c for c in self.candidates}
        for cid, k in row.units.counts.items():
            _need(cid in offered, f"{cid} is not a candidate of this result")
            _need(k <= offered[cid].max_units, f"more of {cid} than are offered")
        prices = _prices(self.candidates)
        _need(
            _same(row.capex_eur, _capex(row.units, prices)),
            "a set costs the sum of its units",
        )
        _need(
            row.unpriced == tuple(_missing(row.units, prices)),
            "a set names the units without a price",
        )
        _need(
            all(
                size == Amount(offered[c].unit_size, offered[c].unit)
                for c, size in row.design.unit_sizes.items()
            ),
            "a design has units of the size on offer",
        )
        start = next(
            (
                b
                for b in (self.baseline, *self.other_baselines)
                if b.kind == row.design.baseline
            ),
            None,
        )
        _need(start is not None, "every set starts from a baseline of the result")
        no_data = {c for c in row.units.counts if offered[c].repair_h is None}
        no_data |= set(start.no_outage_data)
        batteries = {c for c in row.units.counts if offered[c].kind in BATTERIES}
        batteries |= set(start.batteries)
        _need(
            {x.battery for x in row.batteries} == batteries,
            "a set says how each of its batteries is treated, and of no other",
        )
        for x in row.batteries:
            _need(
                x.battery not in offered
                or (offered[x.battery].kind == "ups") == (x.use == BATTERY_NOT_COUNTED),
                "a UPS serves no hours, and is the only battery that is not counted",
            )
            _need(
                x.use == BATTERY_NOT_COUNTED
                or (x.use == BATTERY_OFF_GRID) == (self.site.grid == GRID_ABSENT),
                "a battery is off the grid exactly on a site without a grid connection",
            )
        periods = {p.name for p in self.site.periods}
        products = {p.id for p in self.goal.products}
        for i in row.indices:
            _need(i.period in periods, f"{i.period} is not a period of this site")
            _need(
                i.product is None or i.product in products,
                f"{i.product} is not a product of this goal",
            )
            if i.state == JUDGED and i.subject != WHOLE_SITE:
                open_ = no_data - {x.id for x in i.held_back}
                _need(
                    not open_,
                    f"{', '.join(sorted(open_))} has no outage data, so the figure is held back by it",
                )
            if i.assumed_range is not None:
                own = {m.name for m in i.assumed_range.machines if m.component is None}
                _need(
                    own <= set(row.units.counts),
                    "an assumed range names a unit on offer that the set does not have",
                )
        for t in self.goal.targets:
            have = {i.period for i in row.indices if i.answers(t)}
            _need(have == periods, "a figure is missing for a target in a period")
        _need(
            self.short_interruption is not None
            or all(
                x.duration == ANY_LENGTH for x in (*row.indices, *self.goal.targets)
            ),
            "long and short interruptions need the boundary between them",
        )
        states = target_states(self.goal, row.indices, self.site.periods)
        _need(
            row.target_states == states
            and row.goal_state == (_worst(states) if states else NO_GOAL),
            "a stored goal state does not match its figures",
        )
        known = {x.id for x in self.limits}
        _need({x.limit for x in row.limits} <= known, "a set names an unknown limit")

    def _check_upgrade(self) -> None:
        up, base = self.upgrade, self.baseline.result
        _need(
            up.of == math.prod(c.max_units + 1 for c in self.candidates),
            "the number of sets on offer does not match the candidates",
        )
        prices = _prices(self.candidates)
        keys = [goal_key(self.goal, prices, r) for r in up.simulated]
        _need(
            all(a < b for a, b in zip(keys, keys[1:])),
            "the simulated sets are cheapest first, each once",
        )
        known = {x.id for x in self.limits}
        start = self.baseline.kind, sizes_id(self.baseline.dimensioned)
        for row in up.simulated:
            _need(
                (row.design.baseline, row.design.sizes) == start,
                "every set starts from the result's baseline",
            )
            _need(
                {x.limit for x in row.limits} == known, "a set was not held to a limit"
            )
            _need(
                bool(row.units.counts) or base is None or row == base,
                "the set without upgrades is the baseline",
            )
            _need(
                base is not None
                or row.units.counts
                or all(i.state != JUDGED for i in row.indices),
                "a baseline without figures has none as a simulated set either",
            )
        _need(
            up.curves == tuple(curve_of(up.simulated, t) for t in self.goal.targets),
            "a curve does not match the simulated sets",
        )
        self._check_confirmed()
        fits = [r.fits() for r in up.simulated]
        if True in fits:
            _need(
                up.chosen == fits.index(True),
                "the chosen set is the cheapest that is an answer",
            )
        elif self.goal.targets:
            _need(
                not up.row.breaks or all(r.breaks for r in up.simulated),
                "the chosen set breaks a limit of the project that others hold",
            )
            _need(
                not any(
                    closer(r, up.row, self.goal)
                    for r in up.simulated
                    if bool(r.breaks) == bool(up.row.breaks)
                ),
                "another set is closer to the goal than the chosen one",
            )
        free = [r.fits(ignore_limits=True) for r in up.simulated]
        first = free.index(True) if self.limits and True in free else None
        _need(
            up.without_limits == first,
            "the cheapest set without the project's limits does not match the rows",
        )
        found = search_outcome(self.goal, self.candidates, up)
        if base is None:
            found = UNDECIDED
        _need(up.outcome == found, f"the simulated sets show {found}, not {up.outcome}")
        _need(
            found != NO_GOAL or not up.row.units.counts,
            "without a goal there is nothing to add",
        )

    def _check_confirmed(self) -> None:
        up = self.upgrade
        if up.confirmed is None:
            return
        _need(
            up.confirmed.design == up.row.design,
            "the confirmation is of the chosen set",
        )
        figures = ["indices", "target_states", "goal_state"]
        if up.row.outage_cost == OUTAGES_COUNTED:
            figures += ["lifetime_cost_eur", "lifetime_cost_low", "lifetime_cost_high"]
        _need(
            dataclasses.replace(
                up.confirmed, **{k: getattr(up.row, k) for k in figures}
            )
            == up.row,
            "the confirmation differs from the chosen set only in its figures",
        )
        _need(up.row.fits() is True, "only an answer is confirmed")
        drawn = {(*i.scope, i.period) for i in up.row.indices if i.draws}
        _need(
            all(
                i.draws or i.state != JUDGED or (*i.scope, i.period) not in drawn
                for i in up.confirmed.indices
            ),
            "the confirmation needs fresh draws",
        )
        before = {(*i.scope, i.period): i for i in up.row.indices}
        for i in up.confirmed.indices:
            was = before.get((*i.scope, i.period))
            _need(
                was is None or was.state != JUDGED or set(was.sized) == set(i.sized),
                "the confirmation shows the effects of known size of the chosen set",
            )
            if was is not None and was.proof is not None:
                # A load flow of the answer alone judges what was left open, and changes nothing else.
                free = {"low", "high", "covered", "unjudged"}
                if was.unjudged:
                    free |= {"value", "causes", "beside", "battery_matters"}
                _need(
                    all(
                        getattr(i, f.name) == getattr(was, f.name)
                        for f in dataclasses.fields(Index)
                        if f.name not in free
                    ),
                    "a figure that is exact is the same in the confirmation",
                )
                _need(
                    was.low <= i.value <= was.high
                    or _same(i.value, was.low)
                    or _same(i.value, was.high),
                    "a figure that is exact stays inside its range in the confirmation",
                )
            if was is not None and was.draws and i.draws:
                _need(
                    i.draws.count >= was.draws.count
                    and i.draws.confidence >= was.draws.confidence,
                    "the confirmation has no fewer draws and no less confidence",
                )
        used = {i.draws.seed for r in up.simulated for i in r.indices if i.draws}
        fresh = {i.draws.seed for i in up.confirmed.indices if i.draws}
        _need(not used & fresh, "the confirmation needs fresh draws")

    def _check_compliance(self) -> None:
        c = self.compliance
        _need(
            c.design == self.upgrade.row.design, "compliance must be of the chosen set"
        )
        pinned = c.grid_code.fingerprint if c.grid_code else NONE
        ran = c.status not in (NOT_RUN, DOES_NOT_APPLY)
        _need(
            not ran or pinned == self.site_version.inputs["grid_code"],
            "compliance ran with another grid code than the site version names",
        )
        _need(
            not ran or c.grid_code is not None or self.site.grid == GRID_ABSENT,
            "compliance of a connected site names its grid code",
        )
        periods = {p.name for p in self.site.periods}
        _need({x.period for x in c.checks} <= periods, "a check of an unknown period")
        _need(
            c.status != PASS
            or {x.period for x in c.checks if x.status == PASS} == periods,
            "compliance passes only with a passed check in each period",
        )

    def _check_validated(self) -> None:
        answer = self.upgrade.answer
        # Outages have no part in the figures of the site as a whole.
        judged = [
            i
            for i in answer.indices
            if any(i.answers(t) for t in self.goal.targets) and i.subject != WHOLE_SITE
        ]
        common = [COMMON_CAUSE in i.counted for i in judged]
        stated = any(common) or any(
            c.common_cause_group and c.id in answer.units.counts
            for c in self.candidates
        )
        _need(
            bool(self.not_modelled) and set(self.not_modelled) <= set(NOT_MODELLED),
            "a result names what no run counts, by known ids",
        )
        _once(self.not_modelled, "each thing no run counts")
        _need(
            {INDEPENDENT, OTHER_CAUSES} & set(self.not_modelled)
            == {OTHER_CAUSES if stated else INDEPENDENT},
            "a result says that units fail independently, or with a stated common cause that others are not counted",
        )
        named = {x.id for x in self.left_out}
        named |= {x.id for r in self._rows() for i in r.indices for x in i.sized}
        _need(
            not named & set(NOT_MODELLED),
            "what no run counts was not left out by this one and has no size",
        )
        if self.verdict.state == NOT_VALIDATED:
            return
        _need(
            self.upgrade.outcome in (PROVEN, NOT_NEEDED)
            and self.compliance.status == PASS
            and not self.left_out
            and (not self.time.scaled_to_year or self.time.same_all_year)
            and not self.time.repeated_series
            # Only a load flow judges the outage states.
            and self._ran(OUTAGE_LOAD_FLOW)
            and all(i.covered == 1 for i in judged)
            # A size for the hours is none for the energy.
            and len({frozenset(x.id for x in i.sized) for i in judged}) <= 1
            and (not stated or all(common)),
            "a design is validated only when it reaches its goal, passes every check, the load flow is run, every "
            "outage state is judged, this run left nothing out, the model covers the year without copies, a "
            "stated common cause is counted, and an effect of known size has one in each figure of the goal",
        )

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, raw: Any) -> Result:
        """The result ``to_dict`` wrote. Another schema version is refused before a field is read, and a field that is
        missing is refused too: its default could read as a good answer."""
        _need(isinstance(raw, Mapping), "a result must be an object")
        _need(
            type(raw.get("schema_version")) is int
            and raw["schema_version"] == SCHEMA_VERSION,
            "the result was stored under another schema version",
        )
        return _build(cls, raw, "a result")


def _worst_value(row: Evaluated, target: Target) -> float:
    """The figure for ``target`` in the worst period, signed so that less is better; infinite when one is not judged
    or the set does not serve its load when nothing fails."""
    sign = 1 if target.rule == AT_MOST else -1
    found = [i for i in row.indices if i.answers(target)]
    if not found or row.dispatch != SERVED or any(i.state != JUDGED for i in found):
        return math.inf
    return max(sign * i.value for i in found)


def _held(row: Evaluated, targets: Iterable[Target]) -> frozenset[str | Machine]:
    """What the figures for ``targets`` are held back by, and the machines without a published bad case: such a
    figure shows the good case only."""
    found = [i for i in row.indices if any(i.answers(t) for t in targets)]
    ranges = [i.assumed_range for i in found if i.assumed_range is not None]
    return frozenset(
        (
            *(x.id for i in found for x in i.held_back),
            *(m for a in ranges for m in a.good_only),
        )
    )


def closer(row: Evaluated, than: Evaluated, goal: Goal) -> bool:
    """Whether ``row`` is closer to one target than another set and no further from any. A figure held back by
    something the other's is not shows nothing."""
    if not _held(row, goal.targets) <= _held(than, goal.targets):
        return False
    gaps = []
    for t in goal.targets:
        limit = t.limit if t.rule == AT_MOST else -t.limit
        gaps.append([max(_worst_value(r, t) - limit, 0.0) for r in (row, than)])
    return all(a <= b for a, b in gaps) and any(a < b for a, b in gaps)


def alike(row: Evaluated, target: Target) -> tuple:
    """Sets with the same of these can be compared: the prices they lack and what their figure is held back by."""
    lacks = tuple((c, row.units.counts[c]) for c in row.unpriced)
    return lacks, _held(row, [target])


def curve_of(sets: Iterable[Evaluated], target: Target) -> tuple[int, ...]:
    """The places of the sets no other beats on both cost and the target's index, in the order given (cheapest
    first). The worst period counts. A set without a judged figure in it, or that does not serve its load when nothing
    fails, is left out. A set is compared only with those that lack the same prices and are held back by the same."""
    out: list[int] = []
    best: dict[tuple, float] = {}
    for k, s in enumerate(sets):
        worst = _worst_value(s, target)
        like = alike(s, target)
        if worst < best.get(like, math.inf):
            best[like] = worst
            out.append(k)
    return tuple(out)


def cut(result: Result, most: int) -> Result:
    """``result`` with at most ``most`` simulated sets (never below 4), and the true numbers beside them. The chosen one, the one
    without limits, the first that keeps the outcome open and the baseline stay, then the curves, then the sets with one unit fewer
    than the chosen one, then the cheapest."""
    up, most = result.upgrade, max(most, 4)
    rows = up.simulated
    if len(rows) <= most:
        return result
    mine, before = up.row.units.counts, _before(result.goal, result.candidates, up)
    # What decides the outcome: a set that may cost less and is no miss, or any that is not decided.
    fits = [r.fits() for r in rows]
    open_ = [k for k in before if fits[k] is not False]
    open_ += [k for k, fit in enumerate(fits) if fit is None]
    fewer = [
        k
        for k, r in enumerate(rows)
        if sum(r.units.counts.values()) == sum(mine.values()) - 1
        and all(n <= mine.get(c, 0) for c, n in r.units.counts.items())
    ]
    wanted = [up.chosen]
    wanted += [] if up.without_limits is None else [up.without_limits]
    wanted += open_[:1]
    wanted += [k for k, r in enumerate(rows) if not r.units.counts]
    wanted += [*(k for c in up.curves for k in c), *fewer, *range(len(rows))]
    keep = sorted(list(dict.fromkeys(wanted))[:most])
    kept = tuple(rows[k] for k in keep)
    return dataclasses.replace(
        result,
        upgrade=dataclasses.replace(
            up,
            chosen=keep.index(up.chosen),
            without_limits=None
            if up.without_limits is None
            else keep.index(up.without_limits),
            simulated=kept,
            curves=tuple(curve_of(kept, t) for t in result.goal.targets),
            cut=Cut(up.count, up.cut.cheaper if up.cut else len(before)),
        ),
    )


@functools.cache
def _hints(tp: type) -> dict[str, Any]:
    return typing.get_type_hints(tp)


def _scalar(tp: type, raw: Any, what: str) -> Any:
    if tp is str:
        _need(isinstance(raw, str), f"{what} must be a text")
        try:
            raw.encode()
        except UnicodeEncodeError as err:
            raise ContractError(f"{what} is not a text that can be written") from err
    elif tp is bool:
        _need(type(raw) is bool, f"{what} must be yes or no")
    elif tp is int:
        _need(type(raw) is int, f"{what} must be a whole number")
    else:
        _finite(raw, what)
    return raw


def _build(tp: Any, raw: Any, what: str) -> Any:
    """``raw`` (JSON) as ``tp``: the dataclasses, tuples, maps and plain types of this module only. Every type is
    checked here, from the type hints."""
    origin, args = typing.get_origin(tp), typing.get_args(tp)
    if dataclasses.is_dataclass(tp):
        _need(isinstance(raw, Mapping), f"{what} must be an object")
        fields = {f.name: f for f in dataclasses.fields(tp)}
        _need(set(raw) <= set(fields), f"{what} has a field this version does not know")
        missing = [n for n in fields if n not in raw]
        _need(not missing, f"{what} is missing {', '.join(missing)}")
        return tp(**{k: _build(_hints(tp)[k], v, k) for k, v in raw.items()})
    if origin is tuple:
        _need(isinstance(raw, (list, tuple)), f"{what} must be a list")
        return tuple(_build(args[0], v, what) for v in raw)
    if origin is Mapping:
        _need(isinstance(raw, Mapping), f"{what} must be an object")
        return {_scalar(str, k, what): _build(args[1], v, what) for k, v in raw.items()}
    if origin is types.UnionType:
        if raw is None:
            return None
        inner = [a for a in args if a is not types.NoneType]
        if len(inner) == 1:
            return _build(inner[0], raw, what)
        # A text or a number.
        return _scalar(str if isinstance(raw, str) else float, raw, what)
    return _scalar(tp, raw, what)
