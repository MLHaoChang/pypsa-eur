# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Read the stored evidence that could change the answer of a finished design."""

from decimal import Decimal

from services.integrated_design import contracts as C
from services.integrated_design import curve as V
from services.integrated_design import words as W

DEFAULT_NEAR = 0.05


def _decimal(value: float) -> Decimal:
    return Decimal(str(value))


def _margin(value: float, limit: float, at_most: bool) -> Decimal:
    value, limit = _decimal(value), _decimal(limit)
    return limit - value if at_most else value - limit


def _near(value: float, limit: float, at_most: bool, near: Decimal) -> bool:
    if limit == 0:
        return value == 0
    return 0 <= _margin(value, limit, at_most) < near * abs(_decimal(limit))


def _figure(name: str, value: float, unit: str | None) -> dict:
    return {"name": name, "value": value, "unit": unit}


def _statement(text: str) -> dict:
    return {"statement": W._clean(text, W.MOST_TEXT)}


def _doubt(kind: str, text: str, where: dict, figures: list, settle: str) -> dict:
    return {
        "kind": kind,
        "text": W._sentence(text),
        "where": where,
        "figures": figures,
        "to_settle": W._sentence(settle),
    }


def _target_doubts(t: W._Told, near: Decimal):
    out = {kind: [] for kind in ("assumed_decides", "range_touches", "near_limit")}
    missing = 0
    for g in t.goals:
        limit = g.target.limit
        by_period = {i.period: i for i in reversed(t.found(t.answer, g))}
        for p in t.r.site.periods:
            i = by_period.get(p.name)
            if i is None or i.state != C.JUDGED:
                missing += 1
                continue
            where = {"target": g.name, "period": W._clean(p.name)}
            figures = [
                _figure(name, value, i.unit)
                for name, value in (
                    ("Figure", i.value),
                    ("Limit", limit),
                    ("Low", i.low),
                    ("High", i.high),
                )
            ]
            a = i.assumed_range
            if a and (a.cause or a.good_only):
                names = t.machines(
                    (*[m for group in a.deciding for m in group], *a.good_only)
                    or a.machines
                )
                said = W._range_causes(t, a)
                # Use the formatter's sentence ending, since a name can contain periods.
                ending = {
                    None: " only a good case was counted.",
                    C.NO_BAD_CASE: " only a good case was counted.",
                    C.NOT_ALL_TRIED: f" whether {W.MEET}.",
                }.get(a.cause, " are assumed.")
                first, boundary, rest = said[0]["text"].rpartition(ending)
                text = first + boundary if boundary else rest
                out["assumed_decides"].append(
                    _doubt(
                        "assumed_decides",
                        text,
                        where,
                        figures,
                        f"Enter measured failure rates and repair times for {W._quoted(names)}",
                    )
                )
            if i.low <= limit <= i.high:
                out["range_touches"].append(
                    _doubt(
                        "range_touches",
                        W.WHOLE_RANGE,
                        where,
                        figures,
                        f"Narrow the range of {g.inside}{t.in_(p.name)} enough to tell which side of the limit it is on",
                    )
                )
            if t.row_state(g, i) == C.REACHED and _near(
                i.value, limit, g.at_most, near
            ):
                out["near_limit"].append(
                    _doubt(
                        "near_limit",
                        f"{g.name}{t.in_(p.name)} has little room to spare",
                        where,
                        figures,
                        "Check the measured inputs that determine this figure",
                    )
                )
    return out, missing


def _grid_margin(t: W._Told, near: Decimal) -> tuple[list, int]:
    out, missing = [], 0
    if t.r.compliance.status in (C.OPEN, C.NOT_RUN) and not t.r.compliance.checks:
        return out, 1
    for x in t.r.compliance.checks:
        if x.status in (C.OPEN, C.NOT_RUN):
            missing += 1
        if x.status != C.PASS:
            continue
        limits = [
            (limit, upper)
            for limit, upper in ((x.low_limit, False), (x.high_limit, True))
            if limit is not None
        ]
        if not limits or x.value is None:
            missing += 1
            continue
        limit, upper = min(limits, key=lambda bound: _margin(x.value, *bound))
        if _near(x.value, limit, upper, near):
            label = W._clean(x.label)
            out.append(
                _doubt(
                    "near_limit",
                    f"{label}{t.in_(x.period)} has little room to spare",
                    {"check": label, "period": W._clean(x.period)},
                    [
                        _figure("Figure", x.value, x.unit),
                        _figure("Limit", limit, x.unit),
                    ],
                    f"Confirm the inputs behind the check for {label}",
                )
            )
    return out, missing


def _second(t: W._Told, near: Decimal) -> tuple[list, int]:
    if not t.goals or t.fits is False:
        return [], 0
    chosen = t.answer
    cost = V._amount(t, chosen)
    if t.fits is None or chosen.unpriced or cost is None:
        return [], 1
    out, missing = [], 0
    for row in t.up.simulated:
        if row.units == chosen.units or row.fits() is False:
            continue
        other = V._amount(t, row)
        if row.unpriced or other is None:
            missing += 1
            continue
        extra = _decimal(other) - _decimal(cost)
        if not 0 <= extra <= near * abs(_decimal(cost)):
            continue
        if row.fits() is None:
            missing += 1
            continue
        name = W._clean(t.units(row)) or V.BEFORE[t.r.baseline.kind]
        basis = (
            "estimated lifetime cost" if V._over_life(t) else "investment in upgrades"
        )
        out.append(
            _doubt(
                "close_second",
                f"{name} also reaches the goal with similar {basis}",
                {"set": name},
                [
                    _figure("Chosen design", cost, t.r.currency),
                    _figure("Other design", other, t.r.currency),
                ],
                f"Confirm the {basis} for both designs before choosing between them",
            )
        )
    return out, missing


def _not_counted(t: W._Told) -> list:
    out = []
    seen = set()
    groups = [
        (
            t.r.left_out,
            {"set": W._clean(t.units(t.answer)) or V.BEFORE[t.r.baseline.kind]},
        )
    ]
    groups += [
        (i.held_back, {"target": W._Of(i, t.r).name, "period": W._clean(i.period)})
        for i in t.answer.indices
    ]
    for omissions, where in groups:
        for x in omissions:
            if x.effect == C.WORSE and x.id not in seen:
                seen.add(x.id)
                out.append(
                    _doubt(
                        "not_counted",
                        x.text,
                        where,
                        [_statement(x.text)],
                        "Include the omitted effect and check how it changes the figures",
                    )
                )
    return out


def _price_missing(t: W._Told) -> list:
    out = []
    if t.answer.unpriced:
        names = [t.label(c) for c in t.answer.unpriced]
        text = f"{W._has(names)} no price yet"
        out.append(
            _doubt(
                "price_missing",
                text,
                {"set": W._clean(t.units(t.answer))},
                [_statement(text)],
                f"Enter prices for {W._quoted(names)}",
            )
        )
    missing = [
        W._clean(x.asset) for x in t.r.baseline.dimensioned if x.capex_eur is None
    ]
    if missing:
        text = "Not every part of it has a price"
        out.append(
            _doubt(
                "price_missing",
                text,
                {"set": V.BEFORE[t.r.baseline.kind]},
                [_statement(text)],
                f"Enter prices for {W._quoted(missing)}",
            )
        )
    return out


def _short_time(t: W._Told) -> list:
    time = t.r.time
    if not time.scaled_to_year or time.same_all_year or time.hours >= C.HOURS_A_YEAR:
        return []
    return [
        _doubt(
            "short_time",
            f"The model covers {W._hours(time.hours)} and repeats it for the whole year",
            {"period": "Whole year"},
            [_figure("Modelled time", time.hours, "h")],
            "Use a full year of load and weather data",
        )
    ]


def _check_open(t: W._Told) -> list:
    c = t.r.compliance
    out = []
    for x in c.checks:
        if x.status not in (C.OPEN, C.NOT_RUN):
            continue
        what = "was not made" if x.status == C.NOT_RUN else "is not decided"
        label = W._clean(x.label)
        out.append(
            _doubt(
                "check_open",
                f"A grid check {what}{t.in_(x.period)}: {W._lower(label)}",
                {"check": label, "period": W._clean(x.period)},
                [_statement(x.detail)],
                f"Complete the check for {label} with the missing evidence",
            )
        )
    if not out and c.status in (C.OPEN, C.NOT_RUN):
        what = "were not made" if c.status == C.NOT_RUN else "are not decided"
        out.append(
            _doubt(
                "check_open",
                f"The grid checks {what}: {W._clean(c.reason, 200)}",
                {"check": "Grid checks"},
                [_statement(c.reason)],
                "Complete the grid checks for the design",
            )
        )
    return out


def doubts(t: W._Told, *, near: float = DEFAULT_NEAR) -> dict:
    """Return plain-text doubts and coverage for every kind in display order.

    A null count means figures were missing and there is no finding to count.
    When there are findings, their count and the number of unjudged items are
    both reported. All numeric evidence keeps the unit of the stored value.
    """
    threshold = _decimal(near)
    targets, no_target_figures = _target_doubts(t, threshold)
    grid, no_grid_figures = _grid_margin(t, threshold)
    second, no_cost = _second(t, threshold)
    kinds = (
        ("assumed_decides", targets["assumed_decides"], no_target_figures),
        ("range_touches", targets["range_touches"], no_target_figures),
        (
            "near_limit",
            targets["near_limit"] + grid,
            no_target_figures + no_grid_figures,
        ),
        ("close_second", second, no_cost),
        ("not_counted", _not_counted(t), 0),
        ("price_missing", _price_missing(t), 0),
        ("short_time", _short_time(t), 0),
        ("check_open", _check_open(t), 0),
    )
    return {
        "doubts": [row for _, found, _ in kinds for row in found],
        "looked_at": [
            {
                "kind": kind,
                "count": len(found) if found or not missing else None,
                "missing": missing,
            }
            for kind, found, missing in kinds
        ],
    }
