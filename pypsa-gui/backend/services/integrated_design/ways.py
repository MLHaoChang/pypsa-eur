# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Other ways to reach a goal, from the sets already simulated by the search."""

from __future__ import annotations

from collections import Counter

from services.integrated_design import contracts as C
from services.integrated_design import words as W
from services.integrated_design.curve import SEARCHED, _amount, _over_life
from services.integrated_design.tables import BEFORE, _lifetime


def ways(t: W._Told) -> dict | None:
    """Plain JSON for the designs that reach, nearly reach, or remain undecided."""
    if not t.goals:
        return None

    # Result validates this order against contracts.goal_key.
    rows = t.up.simulated
    chosen = t.up.row
    reached, nearly = [], []
    open_count = 0
    reasons = Counter()
    unreachable = t.up.outcome == C.UNREACHABLE

    for row in rows:
        fits = row.fits()
        if fits is True and all(s == C.REACHED for s in row.target_states):
            reached.append(row)
        elif fits is None:
            open_count += 1
            reasons.update(sorted(_reasons(t, row)))
        elif unreachable or _cost_order(t, row, chosen) == -1:
            miss = _miss(t, row)
            if miss is not None:
                nearly.append((row, miss))

    if unreachable:
        nearly = _closest(nearly, t.r.goal)
    notes = [f"{t.up.count:,} of {t.up.of:,} possible designs simulated."]
    if t.up.count < t.up.of:
        notes.append(
            "There may be more ways among the designs that were not simulated."
        )
    if len(rows) < t.up.count:
        notes.append(f"{len(rows):,} simulated designs are available in this result.")
    if unreachable:
        notes.append("The goal isn't reached.")
    if t.up.confirmed is not None:
        notes.append(SEARCHED)
    return {
        "reached": [_reached(t, row, chosen) for row in reached[:5]],
        "reached_more": max(0, len(reached) - 5),
        "nearly": [_design(t, row) | {"miss": miss} for row, miss in nearly[:3]],
        "open": {
            "count": open_count,
            "reasons": [
                {"reason": reason, "count": count} for reason, count in reasons.items()
            ],
        },
        "notes": notes,
    }


def _design(t: W._Told, row: C.Evaluated) -> dict:
    amount = _amount(t, row)
    if row.unpriced:
        cost = (
            f"at least {t.money(amount)}"
            if amount is not None
            else f"Lifetime cost unknown (investment at least {t.money(row.capex_eur)})"
        )
    elif _over_life(t):
        cost = _lifetime(t, row) or "not known"
    else:
        cost = t.cost(row)
    return {
        "units": t.units(row) or BEFORE[t.r.baseline.kind],
        "cost": cost,
        "chosen": row is t.up.row,
    }


def _reached(t: W._Told, row: C.Evaluated, chosen: C.Evaluated) -> dict:
    money = None
    if (order := _cost_order(t, row, chosen)) is not None:
        a, b = _amount(t, row), _amount(t, chosen)
        money = (
            f"{t.money(abs(a - b))} {'less' if order < 0 else 'more'}"
            if order
            else "same cost"
        )
    elif _over_life(t) and not (row.unpriced or chosen.unpriced):
        money = "not clear which is cheaper"

    return _design(t, row) | {
        "difference": {
            "added": _units(t, row, chosen),
            "left_out": _units(t, chosen, row),
            "money": money,
        },
        "targets": [
            {
                "name": g.name,
                "unit": g.short,
                "state": state,
                "figures": [_figure(t, g, i) for i in t.found(row, g)],
            }
            for g, state in zip(t.goals, row.target_states)
        ],
    }


def _units(t: W._Told, row: C.Evaluated, other: C.Evaluated) -> list[dict]:
    changes = []
    for cid, n in row.units.counts.items():
        count = n - other.units.counts.get(cid, 0)
        if count > 0:
            unit = {"name": t.label(cid), "count": count}
            if stage := t.offered[cid].stage:
                unit["stage"] = W._clean(stage)
            changes.append(unit)
    return changes


def _cost_order(t: W._Told, row: C.Evaluated, chosen: C.Evaluated) -> int | None:
    """Whether the first cost is lower, equal, higher, or not comparable."""
    a, b = _amount(t, row), _amount(t, chosen)
    if row.unpriced or chosen.unpriced or a is None or b is None:
        return None
    if row is chosen:
        return 0
    if _over_life(t):
        a_low = a if row.lifetime_cost_low is None else row.lifetime_cost_low
        a_high = a if row.lifetime_cost_high is None else row.lifetime_cost_high
        b_low = b if chosen.lifetime_cost_low is None else chosen.lifetime_cost_low
        b_high = b if chosen.lifetime_cost_high is None else chosen.lifetime_cost_high
        if a_low == a_high == b_low == b_high:
            return 0
        if a_low <= b_high and b_low <= a_high:
            return None
    return (a > b) - (a < b)


def _figure(t: W._Told, g: W._Of, i: C.Index) -> dict:
    return {
        "period": W._clean(i.period) if t.staged else None,
        "at": i.value * g.scale,
        "low": i.low * g.scale,
        "high": i.high * g.scale,
        "value": g.show(i.value),
        "range": g.range(i) if i.low != i.high else "",
    }


def _miss(t: W._Told, row: C.Evaluated) -> dict | None:
    """One known miss only. Use the worst observed figure for its distance."""
    states = row.target_states
    if (
        row.dispatch != C.SERVED
        or any(x.state != C.HELD for x in row.limits)
        or row.goal_state != C.NOT_REACHED
        or states.count(C.NOT_REACHED) != 1
        or C.NOT_DECIDED in states
    ):
        return None
    g = t.goals[states.index(C.NOT_REACHED)]
    direction = 1 if g.at_most else -1
    i = max(
        (i for i in t.found(row, g) if i.state == C.JUDGED),
        key=lambda i: direction * i.value,
        default=None,
    )
    if i is None:
        return None
    return {
        "name": g.name,
        "unit": g.short,
        "period": W._clean(i.period) if t.staged else None,
        "by": direction * (i.value - g.target.limit) * g.scale,
        "direction": "too much" if g.at_most else "too little",
    }


def _closest(
    nearly: list[tuple[C.Evaluated, dict]], goal: C.Goal
) -> list[tuple[C.Evaluated, dict]]:
    """Prefer a closer design, leaving contract order to break incomparable ties."""
    out = []
    while nearly and len(out) < 3:
        # With a strict partial order, this walk always ends at an undominated row.
        best = 0
        for j, (row, _) in enumerate(nearly):
            if C.closer(row, nearly[best][0], goal):
                best = j
        out.append(nearly.pop(best))
    return out


def _reasons(t: W._Told, row: C.Evaluated) -> set[str]:
    reasons = set()
    if row.dispatch == C.NOT_SOLVED:
        reasons.add(W._clean(row.dispatch_reason, W.MOST_TEXT))
    for check in row.limits:
        if check.state == C.NOT_JUDGED:
            reasons.add(
                f"{t.limits[check.limit]}: {W._clean(check.reason, W.MOST_TEXT)}"
            )
    for g, state in zip(t.goals, row.target_states):
        if state != C.NOT_DECIDED:
            continue
        found = t.found(row, g)
        reasons.update(
            W._clean(x.text, W.MOST_TEXT) for i in found for x in i.held_back
        )
        reasons.update(W._clean(i.reason, W.MOST_TEXT) for i in found if i.reason)
        if not any(i.held_back or i.reason for i in found):
            reasons.add(f"{g.name}: the figures do not decide the target")
    return reasons or {"It is not known whether the design reaches the goal."}
