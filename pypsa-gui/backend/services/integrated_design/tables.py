# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The tables under the answer of an integrated design, as plain JSON: every figure before and after with its goal, the
cost, what the design adds, and the grid checks.

The rules are those of ``words``, which has the names and the notation: nothing is decided again (a state is
``contracts.target_state``, the status of a check its engine's), no site type is named, texts are cut and lists
capped. What is not known has its reason and is never 0.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any

from services.integrated_design import contracts as C
from services.integrated_design import words as W

BEFORE = {
    C.FIRST_DIMENSIONED: "As first sized",
    C.AS_IS: "As it is today",
    C.BARE_SITE: "Bare site",
}
NO_VALUE = {
    C.NOT_JUDGED: "not judged",
    C.NOT_RUN: "not calculated",
    C.DOES_NOT_APPLY: "does not apply",
}
CHECK_WORDS = {
    C.FAIL: "Fail",
    C.OPEN: "Not decided",
    C.NOT_RUN: "Not made",
    C.PASS: "Pass",
}
#: Singular and plural in the line that counts the checks.
_COUNTS = {
    C.FAIL: ("fail", "fails"),
    C.OPEN: ("not decided", "not decided"),
    C.NOT_RUN: ("not made", "not made"),
    C.PASS: ("pass", "passes"),
}
#: The lists inside a row are shorter than a table, so that the whole answer stays small.
MOST_BESIDE, MOST_WITHOUT, MOST_ASSUMED = 3, 5, 10
#: The chosen design is simulated a second time, on fresh draws, and the answer uses that one.
FIRST = "Both figures are from the first simulation, the table shows the second."
SCREENING = "Screening only: confirm it in a detailed grid study."


def tables(t: W._Told) -> dict:
    return {
        # Without upgrades both are the same site: the page has one column then.
        "before": None if t.none else BEFORE[t.r.baseline.kind],
        "after": BEFORE[t.r.baseline.kind]
        if t.none
        # Lost: it reached the goal in the search and not on fresh draws, which does not make it the closest.
        else "Closest design"
        if t.missed and not t.lost
        else "With upgrades",
        "baseline": _baseline(t),
        "figures": W._rows(_figures(t)),
        "costs": _costs(t),
        "adds": _adds(t),
        "checks": _checks(t),
    }


# ── before and after ─────────────────────────────────────────────────────────


def _baseline(t: W._Told) -> str:
    base = t.r.baseline
    if t.base is None:
        return W._sentence(f"The site without upgrades has no figures: {base.reason}")
    note = W._sentence(W._capital(W._clean(base.note, W.MOST_TEXT)))
    if t.base.dispatch == C.SERVED:
        return note
    why = W._clean(t.base.dispatch_reason or "", 200)
    said = (
        "It cannot serve its load, even when nothing fails"
        if t.base.dispatch == C.NOT_SERVED
        else "It is not known whether it can serve its load"
    )
    return f"{note} {W._sentence(f'{said}: {why}' if why else said)}"


def _figures(t: W._Told) -> list[dict]:
    """Every figure of the design and of the site without it, the goals first, one row for each period."""
    base, answer = ({(_key(i), i.period): i for i in row.indices} if row else {} for row in (t.base, t.answer))  # fmt: skip
    found = {k: i for (k, _), i in (*base.items(), *answer.items())}
    goals = {k: g for g in t.goals for k, i in found.items() if i.answers(g.target)}
    order = list(goals)
    out = []
    # A stable sort: the goals in their own order, then the engine's.
    for key in sorted(
        found, key=lambda k: order.index(k) if k in goals else len(order)
    ):
        g = goals.get(key) or W._Of(found[key], t.r)
        for p in t.r.site.periods:
            was, now = base.get((key, p.name)), answer.get((key, p.name))
            if was is None and now is None:
                continue
            i = now or was
            state = t.row_state(g, now) if key in goals else None
            if of := i.reference:
                share = f"of {W._value(of.value, of.unit)}, what the site delivers without failures"
            else:
                share = g.long.removeprefix("% ") if i.share_of is not None else ""
            out.append(
                {
                    "name": g.name,
                    "of": share,
                    "period": W._clean(p.name) if t.staged else None,
                    "unit": g.short,
                    "before": _cell(g, was),
                    "after": _cell(g, now),
                    "goal": f"{g.limit} {g.short}" if key in goals else None,
                    "state": state,
                    "word": W.ROW_WORDS[state] if state else "",
                    "source": W._clean(i.source.text),
                }
            )
    return out


def _key(i: C.Index) -> tuple:
    return *i.scope, i.unit, i.share_of


def _cell(g: W._Of, i: C.Index | None) -> dict:
    if i is None:
        return {
            "value": None,
            "range": None,
            "note": NO_VALUE[C.NOT_RUN],
            "beside": W._rows(()),
        }
    if i.state != C.JUDGED:
        note = f"{NO_VALUE[i.state]}: {W._clean(i.reason, 200)}"
        return {"value": None, "range": None, "note": note, "beside": W._rows(())}
    return {
        "value": g.show(i.value),
        # An exact figure has a range only when a part that is not judged widens it.
        "range": g.range(i) if i.low != i.high else None,
        "note": W._clean(i.proof, 200) if i.proof else "",
        "beside": W._rows((_beside(g, x) for x in i.beside), MOST_BESIDE),
    }


def _beside(g: W._Of, x: C.Beside) -> str:
    """A second figure on which nothing is decided, for example with a help that the project does not state."""
    if x.value is None:
        return W._sentence(f"{W._clean(x.text)}: {W._clean(x.reason, 200)}")
    return W._sentence(
        f"{W._clean(x.text)}: {g.show(x.value)} {g.short}, range {g.range(x)}"
    )


# ── cost ─────────────────────────────────────────────────────────────────────


def _costs(t: W._Told) -> list[dict]:
    row, base, out = t.answer, t.base, []

    def add(name: str, before: str | None, after: str, note: str = "") -> None:
        out.append(
            {
                "name": name,
                "before": before or NO_VALUE[C.NOT_RUN],
                "after": after,
                "note": note,
            }
        )

    first = t.r.baseline.dimensioned
    known = sum(x.capex_eur for x in first if x.capex_eur is not None)
    open_ = [W._clean(x.asset) for x in first if x.capex_eur is None]
    part = _without(t.label(c) for c in row.unpriced)
    if first:
        cost = "not known" if open_ and not known else t.money(known)
        add("Investment, first sizing", cost, cost, _without(open_))
    if not t.none:
        add("Investment in upgrades", "none", _upgrades(t), part)
    if first and not t.none:
        total = known + row.capex_eur
        add(
            "Investment, together",
            "not known" if open_ and not known else t.money(known),
            "not known" if (open_ or row.unpriced) and not total else t.money(total),
            _without([*open_, *(t.label(c) for c in row.unpriced)]),
        )
    # In a difference the first dimensioning cancels out. Else the records do not say whether an asset without a
    # price is counted.
    unsure = open_ if row.annual_of == C.OF_SITE else []
    has = "has" if len(set(unsure)) == 1 else "have"
    maybe = f"It may leave out {W._quoted(dict.fromkeys(unsure))}, which {has} no price yet." if unsure else ""  # fmt: skip
    notes = " ".join(filter(None, (part, maybe)))

    def yearly(x: C.Evaluated) -> str:
        """A yearly cost of nothing is not known, not free, where a price is missing."""
        unknown = x.annual_cost_eur is None or (
            (x.unpriced or unsure) and not x.annual_cost_eur
        )
        return "not known" if unknown else t.money(x.annual_cost_eur)

    yearly_notes, worn = notes, row.annual_parts.get(C.CELL_WEAR, 0.0)
    if abs(worn) >= 1.0:
        said = (
            f"{t.money(worn)} of it is the wear of battery cells: no payment, but the extra for replacing them sooner."
            if worn > 0
            else f"{t.money(-worn)} less wear of battery cells is in it: no payment, but what replacing them later saves."
        )
        yearly_notes = " ".join(filter(None, (notes, said)))
    if row.annual_of == C.OF_DIFFERENCE:
        name, was = "Yearly cost, difference to the site without upgrades", "none"
    else:
        name, was = "Yearly cost of the site", base and yearly(base)
    add(name, was, yearly(row), yearly_notes)
    if row.lifetime_cost_eur is not None:
        counted = {
            C.OUTAGES_COUNTED: "The cost of outages is in it.",
            C.OUTAGES_LEFT_OUT: "The cost of outages is not in it.",
        }.get(row.outage_cost, "")
        add(
            "Lifetime cost",
            _lifetime(t, base),
            _lifetime(t, row),
            " ".join(filter(None, (notes, counted))),
        )
    return out


def _upgrades(t: W._Told) -> str:
    """The sum that is known. With only units without a price it says nothing."""
    row = t.answer
    nothing = row.unpriced and not row.capex_eur
    return "not known" if nothing else t.money(row.capex_eur)


def _without(names: Iterable[str]) -> str:
    names = list(dict.fromkeys(names))
    return f"Without {W._quoted(names)}: no price yet." if names else ""


def _lifetime(t: W._Told, row: C.Evaluated | None) -> str | None:
    if row is None or row.lifetime_cost_eur is None:
        return None
    ends = row.lifetime_cost_low, row.lifetime_cost_high
    span = "" if None in ends else f", range {' to '.join(map(t.money, ends))}"
    return f"{t.money(row.lifetime_cost_eur)}{span}"


# ── what the design adds ─────────────────────────────────────────────────────


def _adds(t: W._Told) -> dict:
    row, rows = t.answer, []
    simulated = {_set(x.units.counts): x for x in t.up.simulated}
    order = [p.name for p in t.r.site.periods]
    units = [(t.offered[c], n) for c, n in row.units.counts.items()]
    units.sort(key=lambda x: order.index(x[0].stage) if x[0].stage else 0)
    for c, n in units:
        label = t.label(c.id)
        rows.append(
            {
                "name": f"{n} × {label}" if n > 1 else label,
                "size": f"{W._value(c.unit_size, c.unit)}{' each' if n > 1 else ''}",
                "stage": W._clean(c.stage) if t.staged and c.stage else None,
                "cost": "no price yet"
                if c.capex_eur is None
                else t.money(n * c.capex_eur),
                "without": W._rows(_fewer(t, simulated, c.id, n), MOST_WITHOUT),
            }
        )
    more = (
        "The effect of several units together is not the sum of their single effects."
    )
    effects = more if len(rows) > 1 else ""
    return {
        **W._rows(rows),
        "total": "" if t.none else _upgrades(t),
        "note": " ".join(filter(None, (_without(map(t.label, row.unpriced)), effects))),
    }


def _set(counts: Mapping[str, int]) -> frozenset:
    return frozenset((c, n) for c, n in counts.items() if n)


def _fewer(t: W._Told, simulated: dict, unit: str, n: int) -> list[str]:
    """What happens to each goal with one unit fewer, in the period where the design is furthest from it. Both sides
    are figures of the search: against those of the fresh draws the noise between two simulations would count too."""
    row, full = simulated.get(_set({**t.answer.units.counts, unit: n - 1})), t.up.row
    start, out = "With one fewer" if n > 1 else "Without it", []
    if not t.goals:
        return []
    if row is None:
        return [f"{start}: not simulated."]
    if row.dispatch == C.NOT_SERVED:
        also = " either" if full.dispatch == C.NOT_SERVED else ""
        cannot = "cannot serve its load"
        return [f"{start} the site {cannot}{also}, even when nothing fails."]
    if row.dispatch == C.NOT_SOLVED:
        out.append(f"{start}, it is not known whether the site can serve its load.")
    for g, i in zip(t.goals, t.worst):
        period = i.period if i else ""
        less, now = t.at(row, g, period), t.at(full, g, period)
        what = f" ({g.inside}{t.in_(period)})" if t.many or t.staged else ""
        if not less or not now or {less.state, now.state} != {C.JUDGED}:
            why = next((y.reason for y in (less, now) if y and y.reason), "")
            because = f", because {W._lower(W._clean(why, 200))}" if why else ""
            out.append(W._sentence(f"{start}: not judged{what}{because}"))
            continue
        other = i.state != C.JUDGED or g.show(i.value) != g.show(now.value)
        search = f" {FIRST}" if other else ""
        out.append(
            f"{start}: {g.show(less.value)} {g.short} instead of {g.show(now.value)}{what}.{search}"
        )
    new = [x for x in row.breaks if x not in full.breaks]
    if new:
        rules = "a rule" if len(new) == 1 else "rules"
        names = W._quoted(t.limits[x] for x in new)
        # First, for it holds whatever the figures say.
        out.insert(0, f"{start}, {rules} of the project would be broken: {names}.")
    return out


# ── grid checks ──────────────────────────────────────────────────────────────


def _checks(t: W._Told) -> dict:
    c = t.r.compliance
    made: dict[tuple, tuple[dict, list[str]]] = {}
    skipped: dict[str, dict[str, list[str]]] = {}
    order = list(CHECK_WORDS)
    for x in sorted(
        (x for x in c.checks if x.status in order), key=lambda x: order.index(x.status)
    ):
        shown = _check(x)
        # One that says the same in several periods is one row.
        _, periods = made.setdefault((x.id, *map(repr, shown.values())), (shown, []))
        periods.append(W._clean(x.period))
    for x in c.checks:
        if x.status == C.DOES_NOT_APPLY:
            names = skipped.setdefault(W._clean(x.detail, 200), {})
            names.setdefault(W._clean(x.label), []).append(W._clean(x.period))
    every = len(t.r.site.periods)

    def named(names: dict[str, list[str]]) -> str:
        """With the periods, when it applies in the others."""
        return W._and(
            x if len({*p}) == every else f"{x} in {W._and(dict.fromkeys(p))}"
            for x, p in names.items()
        )

    rows = (
        {**shown, "period": W._and(periods) if t.staged else None}
        for shown, periods in made.values()
    )
    return {
        **W._rows(rows),
        "summary": _summary(c.checks),
        "reason": _reason(c),
        "skipped": W._rows(
            W._sentence(f"Does not apply: {named(names)}. {W._capital(why)}")
            for why, names in skipped.items()
        ),
        "grid_code": W._clean(c.grid_code.name) if c.grid_code else "",
        "strategy": W._clean(c.strategy.name) if c.strategy else "",
        "note": SCREENING if c.checks else "",
    }


def _reason(c: C.Compliance) -> str:
    """Why there is no answer, unless a row says so itself."""
    if not c.reason or any(x.status in (C.OPEN, C.NOT_RUN) for x in c.checks):
        return ""
    why = W._clean(c.reason, 200)
    open_ = c.checks and c.status == C.OPEN
    return W._sentence(f"The grid checks are not decided: {why}" if open_ else W._capital(why))  # fmt: skip


def _check(x: C.Check) -> dict:
    limits = x.low_limit, x.high_limit
    unit = W._clean(x.unit or "", 20)
    shown = [f"{_digits(v, 12)} {unit}".strip() for v in limits if v is not None]
    limit = (
        ""
        if not shown
        else " to ".join(shown)
        if len(shown) == 2
        else f"{'at most' if x.low_limit is None else 'at least'} {shown[0]}"
    )
    return {
        "status": x.status,
        "word": CHECK_WORDS[x.status] + _rests_on(x),
        "name": W._clean(x.label),
        "value": "" if x.value is None else f"{_measured(x)} {unit}".strip(),
        "limit": limit,
        # Also of a pass: it can hold only on a value that is assumed.
        "detail": W._sentence(W._capital(W._clean(x.detail, W.MOST_TEXT)))
        if x.detail
        else "",
        "remedy": W._sentence(W._capital(W._clean(x.remedy, 300))) if x.remedy else "",
        "assumed": W._rows(map(W._clean, x.assumed or ()), MOST_ASSUMED),
        "engine": W._clean(x.engine),
    }


def _rests_on(x: C.Check) -> str:
    """Only a check with an answer rests on something: "Pass, on 2 assumed values"."""
    if x.status not in (C.PASS, C.FAIL):
        return ""
    if x.assumed is None:
        return ", not known if on assumed values"
    n = len(x.assumed)
    return f", on {n} assumed value{'s' if n > 1 else ''}" if n else ""


def _digits(value: float, digits: int) -> str:
    return f"{Decimal(f'{value:.{digits}g}'):,f}"


def _measured(x: C.Check) -> str:
    """Three digits, and more where they would put a value on the other side of a limit, or on it."""
    limits = [v for v in (x.low_limit, x.high_limit) if v is not None]
    for digits in range(3, 17):
        text = _digits(x.value, digits)
        shown = float(text.replace(",", ""))
        if all(W.same_side(x.value, shown, v) for v in limits):
            return text
    return _digits(x.value, 17)


def _summary(checks: Iterable[C.Check]) -> str:
    """What nobody knows is counted apart: "8 passes (5 on assumed values) · 1 fail"."""
    by: dict[str, list[C.Check]] = {}
    for x in checks:
        by.setdefault(x.status, []).append(x)
    out: list[Any] = []
    for status, (one, many) in _COUNTS.items():
        found = by.get(status, [])
        if not found:
            continue
        text = f"{len(found)} {one if len(found) == 1 else many}"
        if status in (C.PASS, C.FAIL):
            on = sum(bool(x.assumed) for x in found)
            unknown = sum(x.assumed is None for x in found)
            parts = [(on, "on assumed values"), (unknown, "not known if on assumed values")]  # fmt: skip
            said = [
                words if n == len(found) else f"{n} {words}" for n, words in parts if n
            ]
            text += f" ({', '.join(said)})" if said else ""
        out.append(text)
    return " · ".join(out)
