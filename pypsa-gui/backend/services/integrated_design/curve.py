# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Cost against reliability for every set of upgrades the search simulated, as plain JSON for a chart and its table.

Which sets no other beats is the search's own finding (``contracts.curve_of``). All figures are those of the search:
one of the fresh draws beside them would show the noise between two simulations as a difference between two designs.
"""

from __future__ import annotations

from typing import Any

from services.integrated_design import contracts as C
from services.integrated_design import words as W
from services.integrated_design.tables import BEFORE, NO_VALUE, _without

#: Bounded so that the whole answer stays small: the sets, and the goals that each have a figure for every set.
MOST_SETS, MOST_GOALS, MOST_NAME = 50, 5, 120
SEARCHED = "The figures are those of the search. The chosen design was simulated again on fresh draws, and the answer uses those."  # fmt: skip
NOT_SERVED = "cannot serve its load"
NOT_SOLVED = "not solved"


def curve(t: W._Told) -> dict | None:
    """Nothing without a goal, or when there is only one set: there is nothing to compare then."""
    if not t.goals or len(t.up.simulated) < 2:
        return None
    up = C.cut(t.r, MOST_SETS).upgrade
    unpriced = (c for row in up.simulated for c in row.unpriced)
    notes = [_without(t.label(c) for c in unpriced), SEARCHED if up.confirmed else ""]
    return {
        "cost": "Lifetime cost" if _over_life(t) else "Investment in upgrades",
        "currency": W._clean(t.r.currency, 10),
        "count": _count(up),
        "sets": [_set(t, row, row is up.row) for row in up.simulated],
        "goals": W._rows(
            (_goal(t, up, g, on) for g, on in zip(t.goals, up.curves)), MOST_GOALS
        ),
        "notes": [x for x in notes if x],
    }


def _over_life(t: W._Told) -> bool:
    return t.r.goal.minimise == C.LIFETIME_COST


def _amount(t: W._Told, row: C.Evaluated) -> float:
    """What the search orders the sets by."""
    return row.lifetime_cost_eur if _over_life(t) else row.capex_eur


def _count(up: C.Upgrade) -> str:
    said = f"{up.count:,} designs simulated"
    if up.count < up.of:
        said = f"{up.count:,} of {up.of:,} possible designs simulated"
    return f"{said}, {len(up.simulated)} shown" if len(up.simulated) < up.count else said  # fmt: skip


def _set(t: W._Told, row: C.Evaluated, chosen: bool) -> dict:
    before = BEFORE[t.r.baseline.kind]
    amount = _amount(t, row)
    closest = t.missed and not t.lost
    cost = t.money(amount)
    if row.unpriced:
        cost = f"at least {cost}" if amount else "not known"
    elif not row.units.counts and not _over_life(t):
        cost = "none"
    return {
        "name": W._clean(t.units(row), MOST_NAME) or before,
        # Written on the point itself.
        "tag": before
        if not row.units.counts
        else ""
        if not chosen
        else "Closest design"
        if closest
        else "This design",
        "chosen": chosen,
        "amount": amount,
        "cost": cost,
        # The chart marks a cost that is only a part of the real one.
        "partial": bool(row.unpriced),
        "breaks": W._quoted(t.limits[x] for x in row.breaks) if row.breaks else "",
    }


def _goal(t: W._Told, up: C.Upgrade, g: W._Of, on: tuple[int, ...]) -> dict:
    """The figure of every set for one goal, each in its own worst period. ``line``: sets are joined, and compared,
    only with those that lack the same prices and are held back by the same."""
    lines: dict[Any, int] = {}
    points = []
    for k, row in enumerate(up.simulated):
        group = (
            lines.setdefault(C.alike(row, g.target), len(lines)) if k in on else None
        )
        points.append(_point(t, g, row) | {"line": group})
    return {
        "name": g.name,
        "axis": f"{g.name} ({g.short})",
        "unit": g.short,
        "limit": f"{g.limit} {g.short}",
        "at": g.target.limit * g.scale,
        "lower": g.at_most,
        "points": points,
        "more": _more(t, up, g),
    }


def _judged(t: W._Told, g: W._Of, row: C.Evaluated) -> C.Index | None:
    """The figure of a set in its worst period; none when one period has none, for that one could be worse."""
    found = t.found(row, g)
    if row.dispatch != C.SERVED or any(i.state != C.JUDGED for i in found):
        return None
    return g.worst(found)


def _point(t: W._Told, g: W._Of, row: C.Evaluated) -> dict:
    i, worst = _judged(t, g, row), g.worst(t.found(row, g))
    state = t.row_state(g, worst, row)
    out = {
        "at": None,
        "low": None,
        "high": None,
        "value": {C.NOT_SERVED: NOT_SERVED, C.NOT_SOLVED: NOT_SOLVED}.get(
            row.dispatch, NO_VALUE[C.NOT_JUDGED]
        ),
        "range": "",
        "period": W._clean(worst.period) if t.staged and worst else None,
        "state": state,
        "word": W.ROW_WORDS[state],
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


def _more(t: W._Told, up: C.Upgrade, g: W._Of) -> str:
    """The next set that costs more and is clearly better for this goal, when the chosen one is an answer."""
    full, now = up.row, _judged(t, g, up.row)
    if now is None or t.state != C.REACHED or full.fits() is not True:
        return ""
    for row in up.simulated:
        dearer = _amount(t, row) - _amount(t, full)
        if dearer <= 0 or row.fits() is not True or row.unpriced != full.unpriced:
            continue
        i = _judged(t, g, row)
        if i is None or not (i.high < now.value if g.at_most else i.low > now.value):
            continue
        one, two = (f"{g.show(x.value)} {g.short}{t.in_(x.period)}" for x in (i, now))
        return f"For {t.money(dearer)} more, {W._clean(t.units(row), MOST_NAME)} would give {one} instead of {two}."
    return ""
