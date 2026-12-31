# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
A stored integrated design in words: the one place for the sentences that the result page, the report and the
assistant show, for every site type.

``view`` turns what ``store.read`` found into plain JSON: the state of the store, and with a result the two marks, the
headline, the lines beside it, the goal row by row, and the four lists under it (what is missing for "validated", what
no run counts, the effects of known size, the assumed inputs).

* It decides nothing again. The state of a goal is ``Evaluated.goal_state``, "validated" is ``Verdict``, the end of the
  search is ``Upgrade.outcome``; one row's state is ``contracts.target_state``. The only comparison made here is
  whether the switchgear faults alone keep a range from lying inside the goal.
* It names no site type. Names come from the project, so they are cut, and characters that no screen or file can hold
  are taken out (``_clean``). A list has at most ``MOST_ROWS`` rows and says how many it left out.
* A line can name the ``place`` in the app where its cause can be put right (``PLACES``).

It reads no file and no network.
"""

from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Iterable, Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any, NamedTuple

from services.integrated_design import contracts as C
from services.integrated_design import inputs as I
from services.integrated_design import store as S
from services.reports.chapters import fmt_money_short

#: ``view()["state"]``. ``other_version`` is ``store.UNREADABLE`` with its reason.
OTHER_VERSION = "other_version"
STATE_WORDS = {
    S.NONE: "No integrated design has been run for this project yet.",
    S.CURRENT: "",
    S.OUT_OF_DATE: "This result is out of date: the project has changed since the run. Run the integrated design again.",
    S.UNKNOWN: "It cannot be checked whether this result still fits the project. Run the integrated design again to be sure.",
    S.UNREADABLE: "The stored result cannot be read. A new run replaces it.",
    OTHER_VERSION: "The stored result comes from another version of the app and cannot be read. A new run replaces it.",
}

#: When only the app's own calculation is another one, the project did not change.
APP_CHANGED = "This result is out of date: an app update changed the calculation since the run. Run the integrated design again."

#: The marks beside the answer, by id. The page chooses a colour by the id and never by the words.
CHECK_FAILS = "check_fails"
MARKS = {
    C.REACHED: "Reliability goal reached",
    C.NOT_REACHED: "Reliability goal not reached",
    C.NOT_DECIDED: "Reliability goal not decided",
    C.NO_GOAL: "No reliability goal set",
    C.VALIDATED: "Validated",
    C.NOT_VALIDATED: "Not validated",
}
#: The state of one row of the goal.
ROW_WORDS = {
    C.REACHED: "reached",
    C.NOT_REACHED: "not reached",
    C.NOT_DECIDED: "not decided",
}

#: Where in the app a cause can be put right.
PLACES = {
    "assets": "Assets & sizing",
    "goal": "Goal of the integrated design",
    "solver": "Solver settings",
    "connection": "Connection & grid",
    "loads": "Loads & demand",
    "project": "Project & site",
    "finance": "Commercial & parties",
}

#: What changed since the run, from the ids of ``store.Design.because``. A file is never named.
CHANGED_PINS = {
    I.OUTAGE_INPUTS: "the failure data",
    I.SOLVED_SIZES: "the solved sizes",
    I.SETTINGS: "the solver settings",
    I.GRID_CODE: "the grid code",
    I.RULES: "the app’s own calculation",
    I.SOLVE_RULES: "the app’s own calculation",
}
CHANGED = {
    "network": "the network",
    "basis": "the goal",
    "ledger": "the study’s assumptions",
    "file": "the site’s electrical data",
    "record": "a run it uses",
    "upstream": "a run it uses",
}
CHANGED_OTHER = "other inputs"

MOST_ROWS = 50
# A line of the app's own sentences with a name in it stays whole; only a text from outside is ever cut.
MOST_NAME, MOST_TEXT = 100, 600

NO_LOAD_FLOW = "no load flow of the outages"
LOAD_FLOW = "No load flow was run for the outages. Overloads and voltage problems inside the site’s network are not counted, so {worse}."
ALL_RAN = "The outage simulation with load flow, the grid checks and the control strategy all ran on this design, and all of them pass."
WHOLE_RANGE = "The goal counts as reached when the whole likely range is within it."
SOURCE_UNKNOWN = "Other inputs can be assumed too; their source is not recorded."

_BASELINES = {
    C.FIRST_DIMENSIONED: "as first sized",
    C.AS_IS: "as it is today",
    C.BARE_SITE: "as the bare site",
}
_SUBJECTS = {
    C.ALL_LOAD: "",
    C.CRITICAL_LOAD: " of the critical load",
    C.HEAT: " of the heat load",
    C.EXPORT: " of the export",
    C.WHOLE_SITE: "",
}
_INDICES = {
    "lole": "Expected shortfall{of}",
    "eens": "Energy not supplied{of}",
    "eens_share": "Energy not supplied{of}",
    "outage_frequency": "Interruptions{of}{length}",
    "outage_hours": "Hours without supply{of}{length}",
    "hours_below_contract": "{what} below its contract",
    "not_delivered": "{what} not delivered",
    "share_delivered": "{what} delivered",
    "co2": "CO₂ emissions",
}
#: Digits after the point; one for every other index.
_DIGITS = {"outage_frequency": 2, "eens_share": 3, "co2": 0}
_UNITS = {
    "h/yr": "h a year",
    "1/yr": "a year",
    "MWh/yr": "MWh a year",
    "t/yr": "t a year",
}
#: The figures of a unit on offer that can be assumed, by the kind of input.
_FIGURES = {
    "failures_per_year": ("failures", "failures", "1/yr"),
    "unavailability": ("failures", "share of the year out of service", "%"),
    "repair_h": ("failures", "repair time", "h"),
    "common_cause_share": (
        "failures",
        "share of failures that take the whole group",
        "%",
    ),
    "capex_eur": ("prices", "price", "money"),
    "annual_cost_eur": ("prices", "yearly cost", "money"),
    "unit_size": ("others", "size", None),
}
KINDS = {
    "failures": "Failure rates and repair times",
    "prices": "Prices",
    "goal": "Goal",
    "limits": "Limits",
    "others": "Other inputs",
}

#: Where a figure comes from, by ``Source.kind``.
SOURCES = {
    C.ASSUMED: "Assumed",
    C.CALCULATED: "Calculated",
    "library": "Library",
    "user": "Entered by hand",
    "imported": "From a file",
    "measured": "Measured",
}

#: Characters that XML, and so a Word file, cannot hold, with the half surrogates that UTF-8 cannot.
_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")


def _clean(text: Any, most: int = MOST_NAME) -> str:
    out = " ".join(_ILLEGAL.sub("", str(text)).split())
    return out if len(out) <= most else out[: most - 1].rstrip() + "…"


def _sentence(text: Any) -> str:
    out = _clean(text, MOST_TEXT)
    return out if not out or out[-1] in ".!?…" else out + "."


def _and(names: Iterable[str]) -> str:
    """The names in a sentence: five at most, then how many more."""
    names = list(names)
    if len(names) > 6:
        names = [*names[:5], f"{len(names) - 5} more"]
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def _quoted(names: Iterable[str]) -> str:
    """Names from the project in a sentence, as they are spelled there."""
    return _and(f"“{x}”" for x in names)


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _lower(text: str) -> str:
    """The first word in small letters, unless it is an abbreviation or a name."""
    return text[:1].lower() + text[1:] if text[1:2].islower() else text


def _rows(rows: Iterable[Any], most: int = MOST_ROWS) -> dict:
    rows = list(rows)
    return {"rows": rows[:most], "more": max(0, len(rows) - most)}


def _line(text: str, *places: str) -> dict:
    return {
        "text": _sentence(text),
        "places": [{"id": x, "name": PLACES[x]} for x in places],
    }


def _number(value: float, digits: int) -> str:
    return f"{value:,.{digits}f}"


def _plain(value: float, digits: int = 6) -> str:
    """A number as it was typed, without an exponent. Twelve ``digits`` hold every typed one, six are for a figure."""
    text = f"{value:.{digits if abs(value) < 1e5 else 12}g}"
    return f"{Decimal(text):,f}"


def _whole(amount: float) -> str:
    """An amount worked out from the model: no more digits than it has a meaning in."""
    return _plain(round(amount) if amount >= 1000 else amount, 4)


def contract(p: C.Product) -> str:
    """The amount promised in a year, or that of each period."""
    unit = _UNITS.get(p.contract_unit, _clean(p.contract_unit, 20))
    amounts = {k: _whole(x) for k, x in (p.contract_by_period or {}).items()}
    if len(set(amounts.values())) < 2:
        return f"{_whole(p.contract)} {unit}"
    return _and(
        f"{x}{'' if i else f' {unit}'} in {_clean(k, 20)}"
        for i, (k, x) in enumerate(amounts.items())
    )


def _decimals(text: str) -> int:
    return len(text.partition(".")[2])


def _money(amount: float, currency: str) -> str:
    """The app's one money notation, which leaves the sign to its caller: an income is a cost below zero. The space
    that does not break is an ordinary one here, as in every sentence."""
    shown = fmt_money_short(amount, _clean(currency, 10)).replace("\xa0", " ")
    return f"−{shown}" if amount < 0 else shown


def same_side(value: float, shown: float, limit: float) -> bool:
    """Whether a rounded number stands on the same side of a limit as the number itself."""
    return (value > limit, value < limit) == (shown > limit, shown < limit)


class Draft(NamedTuple):
    """A goal before any run, with what its sentence needs of the site."""

    goal: C.Goal
    period_names: tuple[str, ...] = ()
    short_interruption: C.Boundary | None = None


class _Of:
    """How the figures of a target, or of an index without a goal, are named and printed."""

    def __init__(self, t: C.Target | C.Index, r: C.Result | Draft):
        self.target = t
        self.at_most = C.INDICES[t.index].rule == C.AT_MOST
        share = t.share_of is not None
        self.scale = 100.0 if share else 1.0
        self.digits = _DIGITS.get(t.index, 1)
        products = {p.id: p.label for p in r.goal.products}
        what = _clean(products.get(t.product) or "Export")
        length = ""
        if t.duration != C.ANY_LENGTH and r.short_interruption is not None:
            minutes = _plain(r.short_interruption.minutes)
            length = f" {'longer than' if t.duration == C.LONG else 'of up to'} {minutes} min"
        self.name = _INDICES[t.index].format(
            of=_SUBJECTS.get(t.subject, ""), what=what, length=length
        )
        #: The name inside a sentence: that of a product as the project spells it.
        self.inside = (
            _INDICES[t.index].format(of="", what=f"“{what}”", length=length)
            if t.product in products and "{what}" in _INDICES[t.index]
            else _lower(self.name)
        )
        if t.share_of == C.OF_DEMAND:
            self.unit = "%"
            self.short = self.long = "% of the demand"
        elif share:
            export = "export" if t.subject == C.EXPORT else "amount"
            of = (
                "the contract"
                if t.share_of == C.OF_CONTRACT
                else f"the failure-free {export}"
            )
            self.unit, self.long = "%", f"% of {of}"
            self.short = self.unit
            whose = "" if t.subject == C.EXPORT else f" for “{what}”"
        else:
            self.unit = _clean(t.unit, 20)
            self.short = self.long = _UNITS.get(t.unit, self.unit)
        if isinstance(t, C.Index):
            return
        self.limit = f"{'at most' if self.at_most else 'at least'} {_plain(t.limit * self.scale, 12)}"
        if t.index == "eens_share":
            # A limit can be a ten-thousandth of a percent: a figure has a digit more than it.
            typed = _decimals(_plain(t.limit * self.scale, 12))
            self.digits = max(self.digits, typed + 1)
        #: The target inside the sentence of the goal.
        self.sentence = (
            f"{self.limit} {self.long}{whose}"
            if share and t.share_of != C.OF_DEMAND
            else f"{self.inside} of {self.limit} {self.long}"
        )

    def show(self, value: float) -> str:
        """Never 0 for what is only small, and never on or beyond the limit for what is on its other side."""
        # Without a goal no limit is near. Nine digits: a share in percent carries noise of the computer beyond them.
        limit = round(getattr(self.target, "limit", math.inf) * self.scale, 9)
        x = round(value * self.scale, 9)
        least = 10.0**-self.digits
        if self.at_most and value > 0 and x < least and x < limit:
            return f"< {_number(least, self.digits)}"
        digits = self.digits
        while digits < 9 and not same_side(x, round(x, digits), limit):
            digits += 1
        return _number(x, digits)

    def range(self, i: C.Index) -> str:
        if self.at_most and i.low * self.scale < 10.0**-self.digits:
            return f"up to {self.show(i.high)}"
        return f"{self.show(i.low)} to {self.show(i.high)}"

    def bad_end(self, i: C.Index) -> float:
        return i.high if self.at_most else i.low

    def within(self, i: C.Index, less: float = 0.0) -> bool:
        """Whether the bad end of the range is within the limit, once ``less`` of it is taken out."""
        if self.at_most:
            return i.high - less <= self.target.limit
        return i.low + less >= self.target.limit

    def worst(self, found: Iterable[C.Index]) -> C.Index | None:
        """The figure furthest from the goal: by its state, then by the end of its range. One that was not judged
        comes last among the undecided."""
        order = {C.NOT_REACHED: 0, C.NOT_DECIDED: 1, C.REACHED: 2}

        def key(i: C.Index) -> tuple:
            judged = i.state == C.JUDGED
            end = self.bad_end(i) if judged else 0.0
            state = order[C.target_state(self.target, i)]
            return state, not judged, -end if self.at_most else end

        return min(found, key=key, default=None)


class _Told:
    """What every part of the answer needs, worked out once."""

    def __init__(self, r: C.Result):
        self.r = r
        self.up = r.upgrade
        self.answer = r.upgrade.answer
        self.base = r.baseline.result
        self.offered = {c.id: c for c in r.candidates}
        self._at: dict[tuple[int, int], tuple[tuple, dict[str, C.Index]]] = {}
        self.none = not self.answer.units.counts
        self.goals = [_Of(t, r) for t in r.goal.targets]
        self.many = len(self.goals) > 1
        self.staged = len(r.site.periods) > 1
        self.state = self.answer.goal_state
        self.fits = self.answer.fits()
        self.missed = self.state == C.NOT_REACHED
        ran = {s.name for s in r.steps if s.status == C.DONE}
        self.load_flow = C.OUTAGE_LOAD_FLOW in ran
        self.failed = [x for x in r.compliance.checks if x.status == C.FAIL]
        self.limits = {x.id: _clean(x.label) for x in r.limits}
        none_fits = all(x.fits() is False for x in self.up.simulated)
        #: No set within the project's rules is an answer, and the rules are why.
        self.only_rule = none_fits and (
            self.up.without_limits is not None
            or (self.state == C.NOT_DECIDED and bool(self.answer.breaks))
        )
        #: The search found an answer, and the same set missed the goal on fresh draws.
        self.lost = self.missed and self.up.row.fits() is True
        self.no_data = {
            *(c for c in self.answer.units.counts if self.offered[c].repair_h is None),
            *r.baseline.no_outage_data,
        }
        self.worst = [g.worst(self.found(self.answer, g)) for g in self.goals]
        self.worse = self._worse()

    def _worse(self) -> str:
        kinds = {g.target.rule for g in self.goals}
        hours = {g.target.index for g in self.goals} <= {"lole", "eens"}
        if kinds == {C.AT_MOST} and hours:
            return "the real shortfall can be higher"
        if kinds == {C.AT_LEAST}:
            return "the real delivery can be lower"
        return "the real figures can be worse"

    def found(self, row: C.Evaluated | None, g: _Of) -> list[C.Index]:
        return [i for i in row.indices if i.answers(g.target)] if row else []

    def at(self, row: C.Evaluated | None, g: _Of, period: str) -> C.Index | None:
        """Looked up, not searched: the lines about every period of every goal ask for each figure many times."""
        if row is None:
            return None
        key = id(row), id(g)
        if key not in self._at:
            # The first of a period; the row and the goal are kept, so that their ids stay their own.
            of = {i.period: i for i in reversed(self.found(row, g))}
            self._at[key] = (row, g), of
        return self._at[key][1].get(period)

    def row_state(
        self, g: _Of, i: C.Index | None, row: C.Evaluated | None = None
    ) -> str:
        """The state of one goal in one period, for the answer or another set (``row``). A site that is not served reaches none, whatever its figure, and one
        of which that is not known is not said to reach it."""
        dispatch = (row or self.answer).dispatch
        if dispatch == C.NOT_SERVED:
            return C.NOT_REACHED
        state = C.target_state(g.target, i) if i else C.NOT_DECIDED
        known = dispatch == C.SERVED or state != C.REACHED
        return state if known else C.NOT_DECIDED

    def label(self, unit: str) -> str:
        """A unit on offer by its label, one the site has by its name."""
        return _clean(self.offered[unit].label if unit in self.offered else unit)

    def machine(self, m: C.Machine) -> str:
        """A unit on offer has no component, and its name is the id of the candidate."""
        return self.label(m.name) if m.component is None else _clean(m.name)

    def machines(self, found: Iterable[C.Machine]) -> list[str]:
        return list(dict.fromkeys(self.machine(m) for m in found))

    def money(self, amount: float) -> str:
        return _money(amount, self.r.currency)

    def in_(self, period: str) -> str:
        return f" in {_clean(period)}" if self.staged else ""

    def units(self, row: C.Evaluated) -> str:
        """The units of a set, with the period of the purchase where two of one name differ only in that."""
        names = [self.label(c) for c in row.units.counts]
        out = []
        for name, (c, k) in zip(names, row.units.counts.items()):
            stage = self.offered[c].stage
            if stage and names.count(name) > 1:
                name = f"{name} ({_clean(stage)})"
            out.append(f"{k} × {name}" if k > 1 else name)
        return " + ".join(out)

    def upgrades(self, row: C.Evaluated) -> str:
        """What a set of units is worth, in words: "€ 10 m of upgrades"."""
        return (
            self.cost(row)
            if row.unpriced
            else f"{self.money(row.capex_eur)} of upgrades"
        )

    def cost(self, row: C.Evaluated) -> str:
        """The sum alone; a unit without a price is said, never free."""
        if not row.unpriced:
            return self.money(row.capex_eur)
        known = f"{self.money(row.capex_eur)} of upgrades and " if row.capex_eur else ""
        return f"{known}units without a price"


# ── the answer ───────────────────────────────────────────────────────────────


def _marks(t: _Told) -> list[dict]:
    # The first thing that is read: never "reached" for a site that is not served, or not known to be, when nothing fails.
    goal = t.state
    if t.answer.dispatch == C.NOT_SERVED and goal != C.NO_GOAL:
        goal = C.NOT_REACHED
    elif t.answer.dispatch == C.NOT_SOLVED and goal == C.REACHED:
        goal = C.NOT_DECIDED
    out = [{"id": goal, "text": MARKS[goal]}]
    if t.failed:
        n = len(t.failed)
        text = f"{n} grid check{'s' if n > 1 else ''} fail{'' if n > 1 else 's'}"
        out.append({"id": CHECK_FAILS, "text": text})
    word = t.r.verdict.state
    more = "" if word == C.VALIDATED or t.load_flow else f": {NO_LOAD_FLOW}"
    return [*out, {"id": word, "text": MARKS[word] + more}]


def _head(t: _Told) -> str:
    """The answer in one line. A grid check that fails is said in it, whatever the answer is."""
    n, text = len(t.failed), _verdict(t)
    if not n:
        return text
    but = "but" if t.fits is True or text.startswith("The simulation") else "and"
    return (
        f"{text}, {but} {'one grid check fails' if n == 1 else f'{n} grid checks fail'}"
    )


def _no_answer(t: _Told) -> str:
    """Why a set whose figures are inside the goal is still no answer."""
    if t.answer.dispatch == C.NOT_SERVED:
        return "The site cannot serve its load even when nothing fails"
    if t.answer.dispatch == C.NOT_SOLVED:
        return "It is not known whether the site serves its load when nothing fails"
    if t.answer.breaks:
        return "A rule of the project is broken"
    if any(x.state == C.NOT_JUDGED for x in t.answer.limits):
        return "It is not known whether the project’s rules hold"
    return ""


def _verdict(t: _Told) -> str:
    what = "The site" if t.none else _capital(t.upgrades(t.answer))
    es = "es" if t.none else ""
    alone = " without upgrades" if t.none else ""
    if t.answer.unpriced and not t.answer.capex_eur:
        what = "The upgrades"
    so_far = " simulated so far" if t.up.count < t.up.of else ""
    if t.state == C.NO_GOAL:
        return "No reliability goal is set, so no upgrade was looked for"
    if t.fits is True:
        goal = (
            "every goal" if t.many else "the reliability goal" if t.none else "the goal"
        )
        price = ", but their price is not known" if what == "The upgrades" else ""
        return f"{what} reach{es} {goal}{alone}{price}"
    if t.lost:
        return f"{what} reach{es} the goal in the search{alone}, but not when simulated again"
    if t.only_rule:
        return f"No set of units{so_far} within the project’s rules reaches the goal"
    if t.answer.dispatch == C.NOT_SERVED:
        given = "" if t.none else f" with {t.upgrades(t.answer)}"
        return f"The site cannot serve its load{given}, even when nothing fails"
    if t.state == C.REACHED:
        return f"The figures are within the goal{alone}, but {_lower(_no_answer(t))}"
    if t.state == C.NOT_DECIDED:
        who = "the site" if t.none else t.upgrades(t.answer)
        return (
            f"The simulation cannot decide yet whether {who} reach{es} the goal{alone}"
        )
    if t.up.outcome != C.UNREACHABLE:
        return "No set simulated so far reaches the goal"
    if t.many:
        return "No set of the offered units reaches every goal"
    return f"No set of the offered units reaches the goal of {t.goals[0].limit} {t.goals[0].long}"


def _upgrades(t: _Told) -> str:
    """The units the headline speaks of. The closest design of a missed goal is named in ``_sub``."""
    if t.none or (t.missed and not t.lost):
        return ""
    return _sentence(f"Upgrades: {t.units(t.answer)}")


def _sub(t: _Told) -> str:
    """The one figure of a single goal, in the period furthest from it. Several goals have a row each instead."""
    cost = f"{t.cost(t.answer)}: {t.units(t.answer)}"
    units, closest = f"for {cost}", f"The closest design costs {cost}."
    if len(t.goals) != 1:
        return closest if t.missed and not t.none and not t.lost else ""
    g, now = t.goals[0], t.worst[0]
    if now is None or now.state != C.JUDGED:
        why = f": {_clean(now.reason, MOST_TEXT)}" if now else ""
        return _sentence(
            f"{g.name} was not judged{t.in_(now.period) if now else ''}{why}"
        )
    year = t.in_(now.period)
    furthest = f"{year}, the period furthest from the goal" if year else ""
    was = t.at(t.base, g, now.period)
    before = was if was is not None and was.state == C.JUDGED else None
    start = _BASELINES[t.r.baseline.kind]
    ends = f"range {g.range(now)}. The goal is {g.limit}."
    if t.none:
        return f"{g.name}: {g.show(now.value)} {g.long}{furthest}, {ends}"
    if t.missed and not t.lost:
        then = f" {_capital(start)} it is {g.show(before.value)}." if before else ""
        return f"The closest design brings {g.inside} to {g.show(now.value)} {g.long}{furthest}, {units}.{then}"
    if before is None:
        return f"{g.name} with these upgrades: {g.show(now.value)} {g.long}{furthest}, {ends}"
    a, b = before.value, now.value
    goes = "stays at" if g.show(a) == g.show(b) else "falls" if b < a else "rises"
    if goes == "stays at":
        return f"{g.name} stays at {g.show(b)} {g.long}{furthest}, {ends}"
    return f"{g.name} {goes} from {g.show(a)}, {start}, to {g.show(b)} {g.long}{furthest}, {ends}"


def _has(names: list[str]) -> str:
    return f"{_quoted(names)} {'has' if len(names) == 1 else 'have'}"


#: What assumed failure data decide, for the figures of the only goal.
MEET = "the figures meet the goal"


def _why(t: _Told) -> list[dict]:
    """Why it is not decided."""
    if t.state != C.NOT_DECIDED:
        return []
    out = []
    names = sorted({t.label(u) for u in t.no_data})
    if names:
        out.append(
            _line(
                f"{_has(names)} no failure data. The goal counts as reached only when every unit has them.",
                "assets",
            )
        )
    straddles, ranges = False, {}
    for g in t.goals:
        for i in t.found(t.answer, g):
            if C.target_state(g.target, i) != C.NOT_DECIDED:
                continue
            of = f"{g.name}{t.in_(i.period)}" if t.many or t.staged else g.name
            if i.state != C.JUDGED:
                out.append(_line(f"{of} was not judged: {_clean(i.reason, 200)}"))
                continue
            for x in i.held_back:
                if x.id not in t.no_data:
                    out.append(_line(x.text))
            for x in i.unjudged:
                out.append(_line(_unjudged(g, x)))
            if i.assumed_range:
                figure = f"{g.inside}{t.in_(i.period)}"
                ranges.setdefault(i.assumed_range, []).append(figure)
            free = dataclasses.replace(i, held_back=(), assumed_range=None)
            straddles |= C.target_state(g.target, free) != C.REACHED
    for x, figures in ranges.items():
        named = t.many or len(ranges) > 1
        out += _range_causes(t, x, _meets(figures) if named else MEET)
    if straddles:
        out.append(_line(WHOLE_RANGE))
    return _once(out)


def _meets(figures: list[str]) -> str:
    return f"{_and(figures)} {'meets its goal' if len(figures) == 1 else 'meet their goals'}"


def _range_causes(t: _Told, x: C.AssumedRange, meet: str = MEET) -> list[dict]:
    """Why assumed failure data leave a figure open, and what the reader can do: one sentence for each cause.

    It speaks of the figures and not of the goal as a whole, which something else can hold open too: a unit without
    failure data, a machine without a bad case, another goal. ``meet`` names the figures where there are others."""
    alone = [m for group in x.deciding for m in group]
    machines = alone if x.cause == C.ONE_ALONE else x.machines
    # A machine without a bad case is not said to stand at it; ``_good_only`` has its own line.
    ranged = not set(machines) <= set(x.good_only)
    bad = " The figures are those of the bad case." if ranged else ""
    assumed = f"The failure data of {_quoted(t.machines(machines))} are assumed.{bad}"
    each = (
        "This machine alone decides"
        if len(alone) == 1
        else "Each of them alone decides"
    )
    said = {
        C.ONE_ALONE: f"{assumed} {each} whether {meet}",
        C.SEVERAL_TOGETHER: f"{assumed} Together they decide whether {meet}, and none does alone",
        C.CASE_NOT_DECIDED: f"{assumed} In the good or the bad case the simulation cannot decide yet whether {meet}",
        C.NOT_ALL_TRIED: f"Assumed failure data decide whether {meet}. Which machine does is not known: not every one was tried alone",
    }.get(x.cause)
    return [*([_line(said, "assets")] if said else []), *_good_only(t, x)]


def _good_only(t: _Told, x: C.AssumedRange | None) -> list[dict]:
    """The machines that stand at their good case, for no bad one is published: the figure may be too good."""
    if x is None or not x.good_only:
        return []
    names = _quoted(t.machines(x.good_only))
    return [
        _line(
            f"For {names} no failures in operation are published, so only a good case was counted. The figures may be too good",
            "assets",
        )
    ]


def _once(lines: list[dict]) -> list[dict]:
    seen: dict[str, dict] = {}
    for x in lines:
        seen.setdefault(x["text"], x)
    return list(seen.values())


def _unjudged(g: _Of, x: C.Unjudged) -> str:
    way = (
        "adds up to {} to the upper end"
        if g.at_most
        else "takes up to {} off the lower end"
    )
    size = f"{g.show(x.adds)} {g.short}"
    return f"{_clean(x.reason, 200)}: this {way.format(size)} of the range"


def _switchgear_adds(i: C.Index) -> float:
    return math.fsum(x.adds for x in i.sized if x.id == C.SWITCHGEAR)


def _reached_without_switchgear(g: _Of, i: C.Index | None) -> bool:
    """Whether the goal would be reached by this figure without the switchgear faults: the contract's own rule, with the
    limit moved by what they add."""
    if i is None:
        return False
    adds, limit = _switchgear_adds(i), g.target.limit
    limit = limit + adds if g.at_most else max(limit - adds, 1e-9)
    moved = dataclasses.replace(g.target, limit=limit)
    return C.target_state(moved, i) == C.REACHED


def _switchgear(t: _Told) -> list[dict]:
    """How much of the bad end of the range comes from switchgear faults, and whether that alone keeps the goal from
    being reached. No line for a goal without such an effect or one that is missed."""
    out = []
    # They decide only when nothing else is open: no other goal or period, no rule of the project, no dispatch.
    decides = (
        t.answer.dispatch == C.SERVED
        and all(x.state == C.HELD for x in t.answer.limits)
        and all(
            _reached_without_switchgear(g, t.at(t.answer, g, p.name))
            for g in t.goals
            for p in t.r.site.periods
        )
    )
    for g, i in zip(t.goals, t.worst):
        if i is None or i.state != C.JUDGED or t.missed:
            continue
        x = next((s for s in i.sized if s.id == C.SWITCHGEAR), None)
        if x is None or not x.adds:
            continue
        end = g.bad_end(i)
        alone = not g.within(i) and g.within(i, _switchgear_adds(i))
        of, at = (f"{g.name}: of", f"{g.name}: at") if t.many else ("Of", "At")
        if g.at_most:
            text = f"{of} the {g.show(end)} {g.short} at the upper end of the range, {g.show(x.adds)} come from switchgear faults."
        else:
            left = _number(100 - float(g.show(end)), max(g.digits, _decimals(g.show(end))))  # fmt: skip
            text = f"{at} the lower end of the range, {g.show(end)} % are delivered. Of the missing {left} points, {g.show(x.adds)} come from switchgear faults."
        if x.source.kind == C.ASSUMED:
            text += " Their failure rate is assumed, and so is repair around the clock."
        if alone:
            text += (
                " Without them the goal would be reached."
                if decides
                else " Without them the range would be within the goal."
            )
            text += (
                " More units do not reduce them; a switchboard in two sections would."
            )
        out.append({**_line(text), "decides": alone and decides})
    return out


def _beside(t: _Told) -> list[dict]:
    """The lines on money, on the project's rules and on what the search left open."""
    r, up, row, out = t.r, t.up, t.answer, []
    if row.unpriced:
        names = [t.label(c) for c in row.unpriced]
        sum_ = (
            f", so {t.money(row.capex_eur)} is not the whole sum"
            if row.capex_eur
            else ""
        )
        out.append(_line(f"{_has(names)} no price yet{sum_}", "assets"))
    rates = ("failures_per_year", "unavailability", "repair_h")
    assumed = {
        t.label(c)
        for c in row.units.counts
        if any(
            k in t.offered[c].sources and t.offered[c].sources[k].kind == C.ASSUMED
            for k in rates
        )
    }
    ranges = [i.assumed_range for g in t.goals for i in t.found(row, g)]
    assumed |= {x for a in ranges if a for x in t.machines(a.machines)}
    if t.state != C.NOT_DECIDED:  # else it stands among the reasons
        out += _once([x for a in ranges for x in _good_only(t, a)])
    if assumed and t.goals:
        out.append(
            _line(
                f"This result rests on assumed failure data for {_quoted(sorted(assumed))}",
                "assets",
            )
        )
    if r.baseline.result is None:
        why = _clean(r.baseline.reason, 200)
        out.append(_line(f"There are no figures for the site without upgrades: {why}"))
    if row.dispatch != C.SERVED:
        word = "The load is not served" if row.dispatch == C.NOT_SERVED else "It is not known whether the load is served"  # fmt: skip
        why = _clean(row.dispatch_reason, 200)
        out.append(_line(f"{word} when nothing fails: {why}"))
    unknown = [x.limit for x in row.limits if x.state == C.NOT_JUDGED]
    for ids, text in (
        (row.breaks, "This design breaks the project’s"),
        (unknown, "It is not known whether this design holds the project’s"),
    ):
        if ids:
            rule = "rule" if len(ids) == 1 else "rules"
            names = _quoted(t.limits[x] for x in ids)
            out.append(_line(f"{text} {rule} {names}", "solver"))
    first = [x.capex_eur for x in r.baseline.dimensioned]
    known = math.fsum(x for x in first if x is not None)
    if known:
        text = f"The equipment needed even when nothing fails costs {t.money(known)} on top."
        if None in first:
            text += " Not every part of it has a price."
        elif not row.unpriced and row.capex_eur:
            text += f" Together {t.money(known + row.capex_eur)}."
        out.append(_line(text))
    free = None if up.without_limits is None else up.simulated[up.without_limits]
    if free is not None and free.breaks and up.without_limits != up.chosen:
        broken = _quoted(t.limits[x] for x in free.breaks)
        rule = f"the project’s rule{'s' if len(free.breaks) > 1 else ''} {broken}"
        text = (
            f"Without {rule}, {t.upgrades(free)} would reach the goal: {t.units(free)}"
            if free.units.counts
            else f"Without {rule}, the site would reach the goal without upgrades"
        )
        out.append(_line(text, "solver"))
    out += _cheaper(t)
    if t.missed:
        out.append(
            _line("Offer more or larger units, or change the goal", "assets", "goal")
        )
    if up.count < up.of and t.goals:
        rest = (
            (" " if _dearer_now(t.r) else " The others cost more")
            if up.outcome in (C.PROVEN, C.NOT_NEEDED)
            else " More would take too long"
        ).rstrip()
        out.append(
            _line(
                f"Simulated: {up.count:,} of {up.of:,} sets of units, the cheapest first.{rest}"
            )
        )
    return out


def _dearer_now(r) -> bool:
    """Whether the result says that another design did cost less before the chosen one was optimised again."""
    return any(x.id == "import_room_rank" for x in r.left_out)


def _cheaper(t: _Told) -> list[dict]:
    """The sets that may cost less than the chosen one, and of which it is not known whether they are an answer."""
    up = t.up
    # The contract's own list, the one that decides whether the answer is proven.
    before = C._before(t.r.goal, t.r.candidates, up)
    found = [x for x in (up.simulated[k] for k in before) if x.fits() is None]
    if not found or t.missed:
        return []
    one = len(found) == 1
    capex = t.r.goal.minimise == C.CAPEX
    # With a price missing, or a lifetime cost whose range overlaps, nobody knows which one is cheaper.
    lows = [x.lifetime_cost_low for x in (up.row, up.answer)]
    open_ = bool(t.answer.unpriced) or any(
        x.unpriced
        or (not capex and None not in lows and x.lifetime_cost_high > min(lows))
        for x in found
    )
    some = _and(
        (t.units(x) + (f" for {t.cost(x)}" if capex else ""))
        if x.units.counts
        else "no upgrades"
        for x in found[:2]
    )
    more = f", and {len(found) - 2} more" if len(found) > 2 else ""
    if capex:
        how = "may cost less" if open_ else f"{'is' if one else 'are'} cheaper"
    else:
        how = f"{'may have' if open_ else 'has' if one else 'have'} a lower lifetime cost"  # fmt: skip
    rules = any(y.state == C.NOT_JUDGED for x in found for y in x.limits)
    within = " within the project’s rules" if rules else ""
    they = "it reaches" if one else "they reach"
    text = f"Not settled: {some}{more} {how}, and it is not decided whether {they} the goal{within}"
    return [_line(text)]


def _goal_rows(t: _Told) -> dict:
    """A row for each goal, in the period where the design is furthest from it. The tables have every period."""
    rows = []
    for g, i in zip(t.goals, t.worst):
        for p in (i.period,) if i else ():
            now, was = i, t.at(t.base, g, p)
            state = t.row_state(g, now)
            judged = now is not None and now.state == C.JUDGED
            rows.append(
                {
                    "name": g.name,
                    "period": _clean(p) if t.staged else None,
                    "limit": f"{g.limit} {g.long}",
                    "before": g.show(was.value)
                    if was and was.state == C.JUDGED
                    else None,
                    "after": g.show(now.value) if judged else None,
                    "range": g.range(now) if judged else None,
                    "state": state,
                    "word": ROW_WORDS[state],
                    "note": "" if judged or not now else _sentence(now.reason),
                }
            )
    return _rows(rows)


def goal_sentence(r: C.Result | Draft) -> str:
    """The goal in one sentence, as the goal screen and the run say it."""
    least = (
        "Lowest investment" if r.goal.minimise == C.CAPEX else "Lowest lifetime cost"
    )
    goals = [_Of(t, r) for t in r.goal.targets]
    if not goals:
        return f"{least}, without a reliability goal."
    out = f"{least} with {_and(g.sentence for g in goals)}."
    days = sorted({t.make_up.days for t in r.goal.targets if t.make_up})
    if days:
        d = " or ".join(_plain(x) for x in days)
        word = "day" if days == [1] else "days"
        out += f" A missed delivery still counts when it is made up within {d} {word}."
    names = r.period_names if isinstance(r, Draft) else [p.name for p in r.site.periods]
    if len(names) > 1:
        out += f" This holds in each of {_and(_clean(x) for x in names)}."
    return out


# ── the lists under the answer ───────────────────────────────────────────────


def _hours(hours: int) -> str:
    if hours in (1, 24, 168):
        return {1: "one hour", 24: "one day", 168: "one week"}[hours]
    return f"{hours // 24:,} days" if hours % 24 == 0 else f"{hours:,} hours"


def _checks(t: _Told, statuses: tuple[str, ...]) -> list[tuple[C.Check, str]]:
    """The checks with one of these statuses, one per name and reason, with the periods."""
    out: dict[tuple, tuple[C.Check, list[str]]] = {}
    for x in t.r.compliance.checks:
        if x.status in statuses:
            out.setdefault((x.label, x.detail), (x, []))[1].append(_clean(x.period))
    return [(x, f" in {_and(p)}" if t.staged else "") for x, p in out.values()]


def _missing(t: _Told) -> list[dict]:
    """What keeps this design from "validated": a known failure first, then in the order of the rule
    (``Result._check_validated``)."""
    r = t.r
    if r.verdict.state == C.VALIDATED:
        return []
    out, told = [], set(t.no_data)
    for x, when in _checks(t, (C.FAIL,)):
        out.append(_line(f"A grid check fails{when}: {_clean(x.label)}"))
    if not t.load_flow:
        out.append(_line(LOAD_FLOW.format(worse=t.worse)))
        told |= {C.OUTAGE_LOAD_FLOW, C.COVERAGE}
    if t.state == C.NO_GOAL:
        out.append(_line("No reliability goal is set", "goal"))
    elif t.missed:
        out.append(_line("The goal is not reached"))
    elif t.state == C.NOT_DECIDED:
        out.append(_line("It is not decided whether the goal is reached"))
    elif (
        t.fits is True
        and t.up.outcome not in (C.PROVEN, C.NOT_NEEDED)
        and not _dearer_now(t.r)  # its own sentence begins with these words
    ):
        out.append(
            _line(
                "It is not shown that this design is the cheapest that reaches the goal"
            )
        )
    if why := _no_answer(t):
        out.append(_line(why))
    if r.compliance.status in (C.NOT_RUN, C.DOES_NOT_APPLY):
        word = "were not made" if r.compliance.status == C.NOT_RUN else "do not apply"
        out.append(
            _line(
                f"The grid checks {word}: {_clean(r.compliance.reason or 'no reason given', 200)}"
            )
        )
    open_ = _checks(t, (C.OPEN, C.NOT_RUN))
    if r.compliance.status == C.OPEN and not open_:
        why = _clean(r.compliance.reason, 200)
        out.append(_line(f"The grid checks are not decided: {why}"))
    for x, when in open_:
        what = "was not made" if x.status == C.NOT_RUN else "is not decided"
        out.append(
            _line(
                f"A grid check {what}{when}: {_lower(_clean(x.label))}. {_capital(_clean(x.detail, 250))}"
            )
        )
    if r.time.scaled_to_year and not r.time.same_all_year:
        other = "Other weeks" if r.time.hours == 168 else "Other times of the year"
        out.append(
            _line(
                f"The model covers {_hours(r.time.hours)} and repeats it for the whole year. {other} can have more load or less wind and sun, so the real figures can be better or worse"
            )
        )
    if r.time.repeated_series:
        names = _quoted(_clean(x) for x in r.time.repeated_series)
        out.append(_line(f"These inputs repeat a shorter run over the year: {names}"))
    for g in t.goals:
        for i in t.found(t.answer, g):
            if i.covered not in (None, 1):
                share = min(99.9, math.floor(i.covered * 1000) / 10)
                text = f"he load flow judged {share} % of the outage states"
                of = f"{g.name}{t.in_(i.period)}: t" if t.many or t.staged else "T"
                rest = "" if i.unjudged else ". What the rest adds is not known"
                out.append(_line(f"{of}{text}{rest}"))
            out += [_line(_unjudged(g, x)) for x in i.unjudged]
    names = sorted({t.label(u) for u in t.no_data})
    if names:
        them = "it" if len(names) == 1 else "them"
        out.append(
            _line(
                f"No failure data for {_quoted(names)}. The run takes {them} as never failing, so {t.worse}. "
                f"Enter {'its' if len(names) == 1 else 'their'} failure rate and repair time",
                "assets",
            )
        )
    held = [x for i in t.answer.indices for x in i.held_back]
    for x in (*r.left_out, *held):
        if x.id not in told:
            told.add(x.id)
            out.append(_line(x.text))
    if t.answer.unpriced:
        names = [t.label(c) for c in t.answer.unpriced]
        out.append(
            _line(
                f"{_has(names)} no price yet, so it is not shown that this design is the cheapest",
                "assets",
            )
        )
    # A reason that the records do not give in the same words is never dropped, even where another line says it too.
    given = {x.text for x in (*r.left_out, *held)}
    given |= {y for x in r.compliance.checks for y in (x.label, x.detail)}
    # The lines above name each check, or say why there is no answer.
    given |= {C.CHECKS_FAIL, C.CHECKS_OPEN}
    if not t.load_flow:
        # The mark says so, and the first line says more.
        given |= {NO_LOAD_FLOW, "no load flow of the outage states"}
    out += [_line(x) for x in r.verdict.reasons if x not in given]
    return _once(out)


def _added(t: _Told) -> list[dict]:
    """The effects of known size and what was not judged, as they stand in the range: a column for each goal that adds
    up as it is printed, in the period furthest from the goal."""
    out = []
    for g, i in zip(t.goals, t.worst):
        if i is None or i.state != C.JUDGED or not (i.sized or i.unjudged):
            continue
        rows = [(_and_source(x.text, x.source), x.adds) for x in i.sized]
        rows += [(_clean(x.reason, 200), x.adds) for x in i.unjudged]
        milli = [round(x * g.scale * 1000) for _, x in rows]
        end = round(g.bad_end(i) * g.scale * 1000)
        digits = max(g.digits + 1, *(_needed(x) for x in (*milli, end)))

        def put(m: int) -> str:
            return f"{_number(m / 1000, digits)} {g.short}"

        sign, word = ("+", "Upper") if g.at_most else ("−", "Lower")
        # At the worst that is possible the sum is cut off, so the end of the simulation is not known.
        cut = (
            end <= 0
            if not g.at_most
            else g.unit == "h/yr" and end >= C.HOURS_A_YEAR * 1000
        )
        start = end - sum(milli) if g.at_most else end + sum(milli)
        of = f"{g.name}{t.in_(i.period)}" if t.many or t.staged else None
        out.append(
            {
                "goal": of,
                "title": "Added to the upper end of the range"
                if g.at_most
                else "Taken off the lower end of the range",
                "first": None
                if cut
                else {"text": f"{word} end of the simulation", "value": put(start)},
                **_rows(
                    {"text": a, "value": f"{sign} {put(m)}"}
                    for (a, _), m in zip(rows, milli)
                ),
                "last": {"text": f"{word} end with these effects", "value": put(end)},
            }
        )
    return out


def _needed(milli: int) -> int:
    """The digits after the point that a number of thousandths needs."""
    return next(d for d, k in ((0, 1000), (1, 100), (2, 10), (3, 1)) if milli % k == 0)


def _source(s: C.Source) -> str:
    word, text = SOURCES.get(s.kind, "Source not recorded"), _clean(s.text)
    return word if text.lower() == word.lower() else f"{word}, {text}"


def _and_source(text: str, s: C.Source) -> str:
    return f"{_clean(text, 200)} · {_source(s)}"


def _assumed(t: _Told, most: int = MOST_ROWS) -> dict:
    """Every input that is assumed, by kind, with its value and its source. One that the user only confirmed counts."""
    # A dict, for the list of inputs can name a value again that a unit already has.
    r, out = t.r, {}

    def add(
        kind: str, name: str, value: str, source: C.Source, most: int = MOST_NAME
    ) -> None:
        if source.kind == C.ASSUMED:
            out[kind, name, value, source.kind, source.text] = {
                "kind": kind,
                "name": _clean(name, most),
                "value": _clean(value, most),
                "source": _source(source),
            }

    for c in r.candidates:
        label = (
            f"{_clean(c.label, 60)} ({_clean(c.stage, 20)})"
            if t.staged and c.stage
            else _clean(c.label, 60)
        )
        for key, source in c.sources.items():
            kind, what, unit = _FIGURES[key]
            x = getattr(c, key)
            value = (
                t.money(x)
                if unit == "money"
                else f"{_plain(x * 100)} %"
                if unit == "%"
                else f"{_plain(x)} {unit or c.unit}"
            )
            add(kind, f"{label}: {what}", value, source)
    for x in r.baseline.dimensioned:
        add(
            "others",
            f"{_clean(x.asset, 60)}: first sizing",
            f"{_plain(x.amount)} {x.unit}",
            x.source,
        )
    for g in t.goals:
        m = g.target.make_up
        # The product in the name of a goal is cut already; what the app adds behind it stays.
        long = 2 * MOST_NAME
        add("goal", g.name, f"{g.limit} {g.short}", g.target.source, long)
        if m is not None:
            add(
                "goal",
                f"{g.name}: time to make up",
                f"{_plain(m.days)} day{'' if m.days == 1 else 's'}",
                m.source,
                long,
            )
    for p in r.goal.products:
        add(
            "goal",
            f"{_clean(p.label, 60)}: contract",
            contract(p),
            p.source,
            2 * MOST_NAME,
        )
    if r.short_interruption is not None:
        b = r.short_interruption
        add(
            "limits",
            "Longest interruption that counts as short",
            f"{_plain(b.minutes)} min",
            b.source,
        )
    for x in r.limits:
        add("limits", x.label, "", x.source)
    for x in t.answer.controls:
        name = f"Control of {t.label(x.battery)}"
        add("others", f"{name}: response time", f"{_plain(x.response_s)} s", x.source)
        add(
            "others",
            f"{name}: chance that it fails",
            f"{_plain(x.failure_chance * 100)} %",
            x.source,
        )
    for x in r.inputs:
        if x.source is not None:
            value = _plain(x.value) if isinstance(x.value, int | float) else x.value
            add(
                "others",
                x.label,
                f"{'none' if value is None else value} {x.unit}",
                x.source,
            )
    rows = sorted(out.values(), key=lambda x: list(KINDS).index(x["kind"]))
    kinds = [
        {"kind": k, "title": KINDS[k], "count": n}
        for k in KINDS
        if (n := sum(x["kind"] == k for x in rows))
    ]
    unknown = not r.inputs or any(x.source is None for x in r.inputs)
    return {
        "kinds": kinds,
        **_rows(rows, most),
        "note": SOURCE_UNKNOWN if unknown else "",
    }


def _answer(r: C.Result, most_inputs: int) -> dict:
    # Here and not above: the tables are made with the names and the notation of this module.
    from services.integrated_design import curve, tables

    t = _Told(r)
    validated = r.verdict.state == C.VALIDATED
    return {
        "marks": _marks(t),
        "goal": goal_sentence(r),
        "headline": _head(t),
        "upgrades": _upgrades(t),
        "text": _sub(t),
        "why": _rows(_why(t)),
        "switchgear": _rows(_switchgear(t)),
        "beside": _rows(_beside(t)),
        "goals": _goal_rows(t),
        "validated": ALL_RAN if validated else "",
        "missing": _rows(_missing(t)),
        "not_covered": _rows(C.NOT_MODELLED[k] for k in r.not_modelled),
        "added": _rows(_added(t)),
        "assumed": _assumed(t, most_inputs),
        "tables": tables.tables(t),
        "curve": curve.curve(t),
    }


# ── the store ────────────────────────────────────────────────────────────────


def _because(ids: Iterable[str]) -> list[str]:
    """What is no longer as the run read it, once each. A name from the project is never in it."""
    out = []
    for x in ids:
        what, _, name = x.partition(":")
        if what == "input":
            continue  # named with both values in ``changed``
        words = CHANGED_PINS if what == "pin" else CHANGED
        out.append(words.get(name if what == "pin" else what, CHANGED_OTHER))
    return list(dict.fromkeys(out))


def _value(x: Any, unit: str) -> str:
    if x is None:
        return "none"
    text = _plain(x) if isinstance(x, int | float) else _clean(x)
    return f"{text} {_clean(unit, 20)}".strip()


def _time(text: str | None) -> str | None:
    """The time that was read, never its text: Python takes any one character between the date and the hour."""
    return None if text is None else datetime.fromisoformat(text).isoformat()


def _state(design: S.Design) -> str:
    if design.state == S.UNREADABLE and design.problem == S.STORED_BY_ANOTHER_VERSION:
        return OTHER_VERSION
    return design.state if design.state in STATE_WORDS else S.UNREADABLE


#: Its units are the project's own now, so the result is of the project before that, and nothing else has run since.
TAKEN = (
    "The units of this design are in the project now. This result was calculated before that. Studies made "
    "earlier do not have them. Run them again."
)


def view(
    design: S.Design, most_inputs: int = MOST_ROWS, taken_at: str | None = None
) -> dict:
    """What the page, the report and the assistant show of a stored design (module docstring).
    The report lists more of the assumed inputs. ``taken_at``: since when the project holds exactly this design."""
    state = _state(design)
    shown = design.result if state in (S.CURRENT, S.OUT_OF_DATE, S.UNKNOWN) else None
    changed: Iterable[Mapping] = (
        {
            "name": _clean(x.label),
            "before": _value(x.before, x.unit),
            "now": _value(x.now, x.unit),
        }
        for x in design.changed
        if x.known
    )
    return {
        "state": state,
        "text": TAKEN
        if taken_at
        else APP_CHANGED
        if state == S.OUT_OF_DATE and set(design.because) == {f"pin:{I.RULES}"}
        else STATE_WORDS[state],
        "stored_at": _time(design.stored_at) if shown else None,
        "taken_at": _time(taken_at),
        "because": _because(design.because) if shown else [],
        "changed": _rows(changed if shown else ()),
        "answer": _answer(shown, most_inputs) if shown else None,
    }


#: What ``view`` gives for a design that cannot even be put into words.
CANNOT_BE_READ = view(S.Design(S.UNREADABLE))
