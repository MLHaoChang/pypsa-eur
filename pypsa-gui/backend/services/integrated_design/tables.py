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

from collections.abc import Iterable
from typing import Any

from services.integrated_design import contracts as C
from services.integrated_design import words as W

BEFORE = {
    C.FIRST_DIMENSIONED: "As first dimensioned",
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
SCREENING = "Screening only: confirm it in a detailed grid study."


def tables(t: W._Told) -> dict:
    return {
        "before": BEFORE[t.r.baseline.kind],
        "after": "Without upgrades"
        if t.none
        else "Closest design"
        if t.missed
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
    return W._sentence(W._capital(base.note))


def _figures(t: W._Told) -> list[dict]:
    """Every figure of the design and of the site without it, the goals first, one row for each period."""
    found = {_key(i): i for i in (*_indices(t.base), *_indices(t.answer))}
    goals = {k: g for g in t.goals for k, i in found.items() if i.answers(g.target)}
    order = list(goals)
    out = []
    # A stable sort: the goals in their own order, then the engine's.
    for key in sorted(
        found, key=lambda k: order.index(k) if k in goals else len(order)
    ):
        g = goals.get(key) or W._Of(found[key], t.r)
        for p in t.r.site.periods:
            was, now = (_in(row, key, p.name) for row in (t.base, t.answer))
            if was is None and now is None:
                continue
            i = now or was
            state = C.target_state(g.target, now) if now and key in goals else None
            if of := i.reference:
                share = f"of {W._value(of.value, of.unit)}, what the site delivers without failures"
            else:
                share = g.long.removeprefix("% ") if i.share_of is not None else ""
            out.append(
                {
                    "name": g.name,
                    "of": share,
                    "period": W._clean(p.name) if t.staged else None,
                    "unit": g.unit,
                    "before": _cell(g, was),
                    "after": _cell(g, now),
                    "goal": g.limit if key in goals else None,
                    "state": state,
                    "word": W.ROW_WORDS[state] if state else "",
                    "source": W._clean(i.source.text),
                }
            )
    return out


def _key(i: C.Index) -> tuple:
    return *i.scope, i.unit, i.share_of


def _indices(row: C.Evaluated | None) -> tuple[C.Index, ...]:
    return row.indices if row else ()


def _in(row: C.Evaluated | None, key: tuple, period: str) -> C.Index | None:
    return next(
        (i for i in _indices(row) if (_key(i), i.period) == (key, period)), None
    )


def _cell(g: W._Of, i: C.Index | None) -> dict:
    if i is None:
        return {
            "value": None,
            "range": None,
            "note": NO_VALUE[C.NOT_RUN],
            "beside": [],
        }
    if i.state != C.JUDGED:
        note = f"{NO_VALUE[i.state]}: {W._clean(i.reason, 200)}"
        return {"value": None, "range": None, "note": note, "beside": []}
    return {
        "value": g.show(i.value),
        # An exact figure has no range to show; its proof says why.
        "range": g.range(i) if i.draws is not None else None,
        "note": W._clean(i.proof, 200) if i.proof else "",
        "beside": [_beside(g, x) for x in i.beside],
    }


def _beside(g: W._Of, x: C.Beside) -> str:
    """A second figure on which nothing is decided, for example with a help that the project does not state."""
    if x.value is None:
        return W._sentence(f"{W._clean(x.text, 200)}: {W._clean(x.reason, 200)}")
    span = "" if x.low is None or x.high is None else f", range {g.range(x)}"
    return W._sentence(f"{W._clean(x.text, 200)}: {g.show(x.value)} {g.unit}{span}")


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
    # With only units without a price the sum that is known says nothing.
    upgrades = (
        "none"
        if t.none
        else "not known"
        if row.unpriced and not row.capex_eur
        else t.money(row.capex_eur)
    )
    if first:
        cost = "not known" if open_ and not known else t.money(known)
        add("Investment, first dimensioning", cost, cost, _without(open_))
    add("Investment in upgrades", "none", upgrades, part)
    if first and not t.none:
        total = known + row.capex_eur
        add(
            "Investment, together",
            t.money(known) if known else "not known",
            t.money(total) if total else "not known",
            _without([*open_, *(t.label(c) for c in row.unpriced)]),
        )
    if row.annual_of == C.OF_DIFFERENCE:
        yearly, was = "Yearly cost, difference to the site without upgrades", "none"
    else:
        yearly, was = "Yearly cost of the site", base and t.money(base.annual_cost_eur)
    # Nothing but units without a price: a yearly cost of nothing is not known, not free.
    unknown = row.unpriced and not row.annual_cost_eur
    add(yearly, was, "not known" if unknown else t.money(row.annual_cost_eur), part)
    if row.lifetime_cost_eur is not None:
        counted = {
            C.OUTAGES_COUNTED: "The cost of outages is in it.",
            C.OUTAGES_LEFT_OUT: "The cost of outages is not in it.",
        }.get(row.outage_cost, "")
        add(
            "Lifetime cost",
            _lifetime(t, base),
            _lifetime(t, row),
            " ".join(filter(None, (part, counted))),
        )
    return out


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
                "without": _fewer(t, c.id, n),
            }
        )
    return {
        **W._rows(rows),
        "total": "" if t.none else t.cost(row),
        "note": "The effects of the units do not add up." if len(rows) > 1 else "",
    }


def _fewer(t: W._Told, unit: str, n: int) -> list[str]:
    """What happens to each goal with one unit fewer, in the period where the design is furthest from it. Only for a
    set that was simulated."""
    less = {**t.answer.units.counts, unit: n - 1}
    less = {c: k for c, k in less.items() if k}
    row = next((x for x in t.up.simulated if x.units.counts == less), None)
    if row is None:
        return []
    start, out = "With one fewer" if n > 1 else "Without it", []
    if row.dispatch == C.NOT_SERVED:
        return [f"{start} the site cannot serve its load, even when nothing fails."]
    for g, i in zip(t.goals, t.worst):
        x = t.at(row, g, i.period) if i else None
        if x is None or C.JUDGED != x.state or C.JUDGED != i.state:
            continue
        what = f" ({W._lower(g.name)}{t.in_(i.period)})" if t.many or t.staged else ""
        out.append(
            f"{start}: {g.show(x.value)} {g.unit} instead of {g.show(i.value)}{what}."
        )
    new = [x for x in row.breaks if x not in t.answer.breaks]
    if new:
        rules = "a rule" if len(new) == 1 else "rules"
        names = W._quoted(t.limits[x] for x in new)
        out.append(f"{start}, {rules} of the project would be broken: {names}.")
    return out


# ── grid checks ──────────────────────────────────────────────────────────────


def _checks(t: W._Told) -> dict:
    c = t.r.compliance
    made: dict[tuple, dict] = {}
    skipped: dict[str, dict[str, None]] = {}
    order = list(CHECK_WORDS)
    for x in sorted(
        (x for x in c.checks if x.status in order), key=lambda x: order.index(x.status)
    ):
        shown = _check(x)
        # One that says the same in several periods is one row.
        same = made.setdefault(tuple(map(repr, shown.values())), {**shown, "in": []})
        same["in"].append(W._clean(x.period))
    for x in c.checks:
        if x.status == C.DOES_NOT_APPLY:
            # A dict keeps the order and each name once.
            skipped.setdefault(W._clean(x.detail, 200), {})[W._clean(x.label)] = None
    rows = [
        {**{k: v for k, v in x.items() if k != "in"}, "period": W._and(x["in"])}
        if t.staged
        else {**{k: v for k, v in x.items() if k != "in"}, "period": None}
        for x in made.values()
    ]
    return {
        **W._rows(rows),
        "summary": _summary(c.checks),
        "reason": W._sentence(W._capital(c.reason)) if c.reason else "",
        "skipped": W._rows(
            W._sentence(f"Does not apply: {W._and(names)}. {W._capital(why)}")
            for why, names in skipped.items()
        ),
        "grid_code": W._clean(c.grid_code.name) if c.grid_code else "",
        "strategy": W._clean(c.strategy.name) if c.strategy else "",
        "note": SCREENING if c.checks else "",
    }


def _check(x: C.Check) -> dict:
    limits = x.low_limit, x.high_limit
    unit = W._clean(x.unit or "", 20)
    shown = [f"{W._plain(v)} {unit}".strip() for v in limits if v is not None]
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
        "detail": W._sentence(W._capital(x.detail))
        if x.detail and x.status != C.PASS
        else "",
        "remedy": W._sentence(W._capital(x.remedy)) if x.remedy else "",
        "assumed": W._rows(W._clean(a, 200) for a in x.assumed or ()),
        "engine": W._clean(x.engine),
    }


def _rests_on(x: C.Check) -> str:
    """Only a check with an answer rests on something: "Pass, on 2 assumed values"."""
    if x.status not in (C.PASS, C.FAIL):
        return ""
    if x.assumed is None:
        return ", assumed values not known"
    n = len(x.assumed)
    return f", on {n} assumed value{'s' if n > 1 else ''}" if n else ""


def _measured(x: C.Check) -> str:
    """Three digits, and more where they would put a value on a limit that it is not at."""
    limits = [v for v in (x.low_limit, x.high_limit) if v is not None]
    for digits in range(3, 16):
        value = float(f"{x.value:.{digits}g}")
        if x.value in limits or value not in limits:
            return W._plain(value)
    return W._plain(x.value)


def _summary(checks: Iterable[C.Check]) -> str:
    """What nobody knows is counted apart: "8 passes, 5 on assumed values · 1 fail"."""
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
            text += f", {on} on assumed values" if on else ""
            text += f", {unknown} with assumed values not known" if unknown else ""
        out.append(text)
    return " · ".join(out)
