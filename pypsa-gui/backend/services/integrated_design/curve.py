# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Cost against reliability for every set of upgrades the search simulated, as plain JSON for a chart and its table.

Which sets no other beats is the search's own finding (``contracts.curve_of``); here only sets of one cost are told
apart. All figures are those of the first simulation: one of the fresh draws beside them would show the noise between
two simulations as a difference between two designs.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from services.integrated_design import contracts as C
from services.integrated_design import words as W
from services.integrated_design.tables import BEFORE, NO_VALUE, _lifetime, _without

#: Bounded so that the whole answer stays small: the sets, the goals that each have a figure for every set, and a name.
MOST_SETS, MOST_GOALS, MOST_NAME = 50, 5, 120
SEARCHED = "The figures are from the first simulation. The chosen design was simulated a second time, on fresh draws, and the answer uses that one."  # fmt: skip
NO_FIGURE = {
    C.NOT_SERVED: "cannot serve its load",
    C.NOT_SOLVED: "not solved",
}


def curve(t: W._Told) -> dict | None:
    """Nothing without a goal, or when there is only one set: there is nothing to compare then."""
    if not t.goals or len(t.up.simulated) < 2:
        return None
    up = C.cut(t.r, MOST_SETS).upgrade
    unpriced = (c for row in up.simulated for c in row.unpriced)
    notes = [
        _without(t.label(c) for c in unpriced),
        _not_judged(t, up),
        SEARCHED if up.confirmed else "",
    ]
    return {
        "cost": "Lifetime cost" if _over_life(t) else "Investment in upgrades",
        "currency": W._clean(t.r.currency, 10),
        "count": _count(up),
        "sets": [_set(t, row, row is up.row) for row in up.simulated],
        "goals": {
            "rows": [_goal(t, up, n) for n, _ in enumerate(t.goals[:MOST_GOALS])],
            "more": max(0, len(t.goals) - MOST_GOALS),
        },
        "notes": [x for x in notes if x],
    }


def _over_life(t: W._Told) -> bool:
    return t.r.goal.minimise == C.LIFETIME_COST


def _amount(t: W._Told, row: C.Evaluated) -> float | None:
    """What the search orders the sets by. A lifetime cost can be missing beside a missing price."""
    return row.lifetime_cost_eur if _over_life(t) else row.capex_eur


def _drawn(t: W._Told, row: C.Evaluated) -> float | None:
    """The cost on the chart. A set of which no cost is known is not drawn: it would look free."""
    return _amount(t, row) or (None if row.unpriced else _amount(t, row))


def _open(t: W._Told, row: C.Evaluated) -> list[str]:
    return [t.limits[x.limit] for x in row.limits if x.state == C.NOT_JUDGED]


def _not_judged(t: W._Told, up: C.Upgrade) -> str:
    """The chart draws such a design as one that keeps every rule."""
    found = [names for row in up.simulated if (names := _open(t, row))]
    rules = list(dict.fromkeys(x for names in found for x in names))
    if not rules:
        return ""
    was = "was not judged" if len(rules) == 1 else "were not all judged"
    of = "any" if len(found) == len(up.simulated) else len(found)
    return f"{W._quoted(rules)} {was} for {of} of these designs; the table names them."


def _count(up: C.Upgrade) -> str:
    said = f"{up.count:,} designs simulated"
    if up.count < up.of:
        said = f"{up.count:,} of {up.of:,} possible designs simulated"
    return f"{said} · {len(up.simulated)} shown" if len(up.simulated) < up.count else said  # fmt: skip


def _cost(t: W._Told, row: C.Evaluated) -> str:
    amount = _amount(t, row)
    if row.unpriced:
        return f"at least {t.money(amount)}" if amount else "not known"
    if _over_life(t):
        return _lifetime(t, row) or "not known"
    return t.money(amount) if row.units.counts else "none"


def _set(t: W._Told, row: C.Evaluated, chosen: bool) -> dict:
    name = W._clean(t.units(row), MOST_NAME) or BEFORE[t.r.baseline.kind]
    if chosen and row.units.counts:
        tag = "Closest design" if t.missed and not t.lost else "This design"
    else:
        tag = "" if row.units.counts else name
    open_ = _open(t, row)
    rules = [
        f"breaks {W._quoted(t.limits[x] for x in row.breaks)}" if row.breaks else "",
        f"{W._quoted(open_)} not judged" if open_ else "",
    ]
    return {
        "name": name,
        # Written on the point itself.
        "tag": tag,
        "chosen": chosen,
        "amount": _drawn(t, row),
        "cost": _cost(t, row),
        # The chart marks a cost that is only a part of the real one.
        "partial": bool(row.unpriced),
        "breaks": bool(row.breaks),
        "rules": "; ".join(filter(None, rules)),
    }


def _goal(t: W._Told, up: C.Upgrade, n: int) -> dict:
    """The figure of every set for one goal, each in its own worst period. ``line``: sets are joined, and compared,
    only with those that lack the same prices and are held back by the same."""
    g = t.goals[n]
    lines = _lines(t, up, n)
    points = [_point(t, g, row) | {"line": x} for row, x in zip(up.simulated, lines)]
    drawn = [p["at"] is not None and _drawn(t, r) is not None for p, r in zip(points, up.simulated)]  # fmt: skip
    less = drawn.count(False)
    has = "design has no figure or no cost and stands" if less == 1 else "designs have no figure or no cost and stand"  # fmt: skip
    return {
        "name": g.name,
        "axis": f"{g.name} ({g.short})",
        "unit": g.short,
        "limit": f"{g.limit} {g.short}",
        "at": g.target.limit * g.scale,
        "lower": g.at_most,
        "points": points,
        "beaten_by_broken": _beaten_by_broken(t, up, n, lines),
        "better": _better(t, g),
        "left_out": f"{less} {has} only in the table." if less else "",
    }


def _lines(t: W._Told, up: C.Upgrade, n: int) -> list[int | None]:
    """The line each set stands on, none for one that another beats. The search leaves of several sets of one cost
    the first and any better one after it: here only the best stay, and all of them."""
    g = t.goals[n]
    # Of all sets, also those left out above.
    found = {id(t.up.simulated[k]) for k in t.up.curves[n]}
    places: dict[Any, dict[tuple, bool]] = {}
    keys: list[tuple | None] = []
    for row in up.simulated:
        i, amount = _judged(t, g, row), _amount(t, row)
        if i is None or amount is None:
            keys.append(None)
            continue
        alike, at = C.alike(row, g.target), (round(amount, 2), _worse(g, i))
        keys.append((alike, at))
        kept = places.setdefault(alike, {})
        kept[at] = kept.get(at, False) or id(row) in found
    order = list(places)

    def line(alike: tuple, at: tuple) -> int | None:
        beaten = any(c == at[0] and v < at[1] for c, v in places[alike])
        return order.index(alike) if places[alike][at] and not beaten else None

    return [line(*key) if key else None for key in keys]


def _beaten_by_broken(t: W._Told, up: C.Upgrade, n: int, lines: list) -> bool:
    """Whether a set that breaks no rule is beaten by one that does: a reader could drop a good design for it.
    The one that beats it can be among those left out above."""
    g = t.goals[n]

    def judged(rows: Iterable[C.Evaluated]) -> list[tuple]:
        return [
            (row, _amount(t, row), _worse(g, i))
            for row in rows
            if (i := _judged(t, g, row)) and _amount(t, row) is not None
        ]

    broken = judged(row for row in t.up.simulated if row.breaks)
    beaten = {id(row) for row, x in zip(up.simulated, lines) if x is None}
    return any(
        a <= cost and v <= worse and C.alike(by, g.target) == C.alike(row, g.target)
        for row, cost, worse in judged(up.simulated)
        if id(row) in beaten and not row.breaks
        for by, a, v in broken
    )


def _worse(g: W._Of, i: C.Index) -> float:
    return i.value if g.at_most else -i.value


def _judged(t: W._Told, g: W._Of, row: C.Evaluated) -> C.Index | None:
    """The figure of a set in its worst period; none when one period has none, for that one could be worse."""
    found = t.found(row, g)
    if row.dispatch != C.SERVED or any(i.state != C.JUDGED for i in found):
        return None
    return max(found, key=lambda i: _worse(g, i), default=None)


def _point(t: W._Told, g: W._Of, row: C.Evaluated) -> dict:
    found = t.found(row, g)
    i, decides = _judged(t, g, row), g.worst(found)
    state = t.row_state(g, decides, row)
    shown = i or decides
    # The period of the worst figure and the one that decides the goal can differ, by their ranges.
    other = decides is not None and decides.period != shown.period
    out = {
        "at": None,
        "low": None,
        "high": None,
        "value": NO_FIGURE.get(row.dispatch)
        or NO_VALUE[next((x.state for x in found if x.state != C.JUDGED), C.NOT_RUN)],
        "range": "",
        "period": W._clean(shown.period) if t.staged and shown else None,
        "state": state,
        "word": W.ROW_WORDS[state] + (t.in_(decides.period) if other else ""),
        # The chart marks a figure that shows only the good case.
        "open": bool(C.alike(row, g.target)[1]),
    }
    if i is not None:
        out |= {
            "at": i.value * g.scale,
            "low": i.low * g.scale,
            "high": i.high * g.scale,
            "value": g.show(i.value),
            "range": g.range(i) if i.low != i.high else "",
        }
    return out


def _better(t: W._Told, g: W._Of) -> str:
    """The next set that costs more and whose whole range is better for this goal, when the chosen one is an answer.
    Not for a lifetime cost, which has a range of its own."""
    full, now = t.up.row, _judged(t, g, t.up.row)
    if now is None or t.fits is not True or _over_life(t):
        return ""
    # Of all sets, also those left out above.
    for row in t.up.simulated:
        dearer = row.capex_eur - full.capex_eur
        like = C.alike(row, g.target) == C.alike(full, g.target)
        if dearer <= 0 or row.fits() is not True or not like:
            continue
        # An answer has a figure in every period.
        i = _judged(t, g, row)
        if not (i.high < now.value if g.at_most else i.low > now.value):
            continue
        if g.show(i.value) == g.show(now.value):
            continue
        one, two = (f"{g.show(x.value)} {g.short}{t.in_(x.period)}" for x in (i, now))
        return f"For {t.money(dearer)} more, {W._clean(t.units(row), MOST_NAME)} would give {one} instead of {two}."  # fmt: skip
    return ""
