# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""Compare already-computed figures without reading result records or networks.

Row keys and display groups are free. The adapter supplies each figure's
kind and whether it belongs to the investment case. Only verified physical
ratings, counts and text checks can compare without matching hours and years.
Values and deltas are unrounded.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from math import isfinite
from typing import Literal

type State = Literal["up_to_date", "out_of_date", "no_result", "failed"]
type Value = float | str | None
type Direction = Literal["lower", "higher"]
type Kind = Literal["money", "energy", "rate", "run_total", "other"]

_STATES = {
    "up_to_date": "base",
    "out_of_date": "result is out of date",
    "no_result": "no result",
    "failed": "calculation failed",
}
_PLAN_FIELDS = {"hours": "hours", "years": "years", "way": "way of planning"}
_MONEY_FIELDS = _PLAN_FIELDS | {
    "money_year": "money year",
    "currency": "currency",
    "price_basis": "price basis",
}
_CASE_FIELDS = _MONEY_FIELDS | {
    "analysis_years": "case length",
    "discount_year": "discount year",
}
_SCOPES = {
    "run_total": _PLAN_FIELDS,
    "energy": _PLAN_FIELDS,
    "money": _MONEY_FIELDS,
    "investment": _CASE_FIELDS,
}
_PHYSICAL_UNITS = frozenset(
    "W kW MW GW TW VA kVA MVA GVA var kvar Mvar V kV m2 m²".split()
) | {
    "number of units",
}
_KINDS = {"money", "energy", "rate", "run_total", "other"}
# This pattern validates monetary units against the figure's explicit kind.
_CURRENCY = re.compile(
    r"₿|(?<![A-Z])[kMGT]?(?:AED|AUD|BGN|BRL|CAD|CHF|CLP|CNY|CZK|DKK|EUR|GBP|"
    r"HUF|INR|ISK|JPY|KRW|MXN|NOK|NZD|PLN|RON|SAR|SEK|THB|TRY|USD|ZAR)[kMGT]?(?![A-Z])"
    r"|\b(?:cents?|ct|p|kr)\s*/|\bkr\b",
    re.IGNORECASE,
)
_WITHIN_PRECISION = "within the precision of the calculation"
_NONPOSITIVE_BASE = "no percent: the base is not above zero"
_ABSENT = "not in this scenario"
_ABSENT_FROM_BASE = "not in the base scenario"
_NO_BASE_VALUE = "base scenario has no value"


class CompareError(ValueError):
    """A refused table or rank request."""

    kind = "compare_many_invalid"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Figure:
    value: Value
    unit: str
    group: str
    label: str
    better: Direction | None = None
    kind: Kind = field(kw_only=True)
    investment_case: bool = False
    precision: float | None = None


@dataclass(frozen=True)
class Column:
    id: str
    name: str
    state: State
    basis: Mapping[str, object]
    figures: Mapping[str, Figure]


@dataclass(frozen=True)
class ColumnHeading:
    id: str
    name: str
    state: State
    currency: str | None
    money_year: int | None


@dataclass(frozen=True)
class Cell:
    value: Value
    unit: str | None
    diff_abs: float | None = None
    diff_pct: float | None = None
    reason: str | None = None
    diff_unit: str | None = None
    precision: float = 0
    financial: bool = False


@dataclass(frozen=True)
class Row:
    key: str
    group: str
    label: str
    unit: str
    better: Direction | None
    cells: Mapping[str, Cell]
    _rankable: frozenset[str]


@dataclass(frozen=True)
class Table:
    base_id: str
    columns: tuple[ColumnHeading, ...]
    rows: tuple[Row, ...]
    _input_order: tuple[str, ...]


def _currency(column: Column) -> str | None:
    code = column.basis.get("currency")
    if isinstance(code, str) and re.fullmatch(r"[A-Za-z]{3}", code):
        return code.upper()
    return None


def _basis_value(column: Column, field: str):
    if field == "currency":
        return _currency(column)
    value = column.basis.get(field)
    if isinstance(value, str) and not value.strip():
        return None
    if field == "price_basis" and value not in ("real", "nominal"):
        return None
    return value


def _basis_issues(base: Column, column: Column) -> dict[str, str]:
    issues = {}
    for key, label in _CASE_FIELDS.items():
        left = _basis_value(base, key)
        right = _basis_value(column, key)
        if left is None or right is None:
            issues[key] = f"missing {label}"
        elif left != right:
            issues[key] = f"different {label}"
    return issues


def _scope(figure: Figure) -> str:
    if figure.investment_case:
        return "investment"
    if figure.kind in {"money", "energy", "run_total"}:
        return figure.kind
    unit = figure.unit.strip()
    if figure.kind == "other" and (
        unit in _PHYSICAL_UNITS or not unit and isinstance(figure.value, str)
    ):
        return "independent"
    return "run_total"


def comparable(base: Column, column: Column) -> list[str]:
    """Basis issues for money, including investment-case fields when applicable."""
    investment = any(
        figure.investment_case
        for col in (base, column)
        for figure in col.figures.values()
    )
    fields = _CASE_FIELDS if investment else _MONEY_FIELDS
    issues = _basis_issues(base, column)
    return [reason for key, reason in issues.items() if key in fields]


def _scope_reasons(issues: Mapping[str, str], scope: str) -> str:
    fields = _SCOPES.get(scope, ())
    return ", ".join(reason for field, reason in issues.items() if field in fields)


def _rankable_ids(
    cells: Mapping[str, Cell], columns: tuple[Column, ...], key: str
) -> frozenset[str]:
    peers = [
        column
        for column in columns
        if column.state == "up_to_date"
        and key in column.figures
        and isinstance(cells[column.id].value, (int, float))
    ]
    reference = next(
        (
            peer
            for peer in peers
            if not _scope_reasons(_basis_issues(peer, peer), _scope(peer.figures[key]))
        ),
        None,
    )
    if reference is None:
        return frozenset()
    figure = reference.figures[key]
    return frozenset(
        peer.id
        for peer in peers
        if peer.figures[key].kind == figure.kind
        and _scope(peer.figures[key]) == _scope(figure)
        and cells[peer.id].unit == figure.unit
        and not _scope_reasons(_basis_issues(reference, peer), _scope(figure))
    )


def _scenario_cell(
    figure: Figure | None,
    base_figure: Figure | None,
    state: State,
    base_state: State,
    basis_reasons: str | None,
    row_key: str,
) -> Cell:
    if figure is None:
        return Cell(None, None, reason=_ABSENT)
    cell = _value_cell(figure, state)
    value, unit = cell.value, cell.unit
    if state != "up_to_date":
        return cell
    if base_state != "up_to_date":
        reason = f"base scenario: {_STATES[base_state]}"
    elif value is None:
        reason = "no value"
    elif base_figure is None:
        reason = _ABSENT_FROM_BASE
    elif base_figure.value is None:
        reason = _NO_BASE_VALUE
    elif unit != base_figure.unit:
        reason = "different units"
    elif figure.kind != base_figure.kind or _scope(figure) != _scope(base_figure):
        reason = "different figure kinds or investment-case scope"
    elif basis_reasons:
        reason = basis_reasons
    else:
        base_value = base_figure.value
        if isinstance(value, str) and isinstance(base_value, str):
            reason = "same" if value == base_value else "differs"
        elif isinstance(value, str) or isinstance(base_value, str):
            reason = "number and text"
        else:
            return _numeric_difference(
                cell, value, base_value, base_figure.precision or 0, row_key
            )
    return replace(cell, reason=reason)


def _numeric_difference(cell, value, base_value, base_precision, row_key):
    percent = None
    unit = cell.unit
    reasons = []
    try:
        difference = value - base_value
        if unit == "%":
            unit = "percentage points"
        elif base_value > 0:
            percent = difference / base_value * 100
        else:
            reasons.append(_NONPOSITIVE_BASE)
        if isfinite(difference) and (percent is None or isfinite(percent)):
            if abs(difference) < base_precision + cell.precision:
                reasons.append(_WITHIN_PRECISION)
            return replace(
                cell,
                diff_abs=difference,
                diff_pct=percent,
                diff_unit=unit,
                reason=". ".join(reasons) or None,
            )
    except OverflowError as exc:
        raise CompareError(f"non-finite difference for row {row_key}") from exc
    raise CompareError(f"non-finite difference for row {row_key}")


def _value_cell(figure: Figure | None, state: State) -> Cell:
    if figure is None:
        return Cell(None, None, reason=_ABSENT)
    reason = (
        _STATES[state]
        if state != "up_to_date" or figure.value is not None
        else "no value"
    )
    return Cell(
        figure.value,
        figure.unit,
        reason=reason,
        precision=figure.precision or 0,
        financial=_scope(figure) in {"money", "investment"},
    )


def _row_agrees(cells: Mapping[str, Cell], base_id: str) -> bool:
    return cells[base_id].reason == "base" and all(
        cell.diff_abs == 0
        or cell.reason == "same"
        or _WITHIN_PRECISION in (cell.reason or "")
        for column_id, cell in cells.items()
        if column_id != base_id
    )


def table(
    columns: Iterable[Column], *, base_id: str, only_differing: bool = False
) -> Table:
    """Group first-seen rows, taking the base's ordering and metadata first.

    The base is the first displayed column regardless of input order. Scenario
    cells retain their original value and unit whenever a figure was supplied.
    Percent uses only positive bases. Differences between percentages use percentage points.
    """
    by_id: dict[str, Column] = {}
    for column in columns:
        if column.id in by_id:
            raise CompareError(f"duplicate scenario id: {column.id}")
        if column.state not in _STATES:
            raise CompareError(
                f"unknown state for scenario {column.id}: {column.state}"
            )
        by_id[column.id] = column
        currency = _currency(column)
        declared = (
            re.compile(rf"(?<![A-Z])[kMGT]?{currency}[kMGT]?(?![A-Z])", re.I)
            if currency
            else None
        )
        for key, figure in column.figures.items():
            value = figure.value
            if isinstance(value, float) and not isfinite(value):
                raise CompareError(
                    f"non-finite value for row {key} in scenario {column.id}"
                )
            if figure.kind not in _KINDS:
                raise CompareError(
                    f"unknown figure kind for row {key} in scenario {column.id}"
                )
            if figure.kind != "money" and (
                any(unicodedata.category(c) == "Sc" for c in figure.unit)
                or _CURRENCY.search(figure.unit)
                or declared
                and declared.search(figure.unit)
            ):
                raise CompareError(
                    f"currency unit requires money kind for row {key} in scenario {column.id}"
                )
            precision = figure.precision
            if precision is not None and (
                isinstance(precision, bool)
                or not isinstance(precision, (int, float))
                or not isfinite(precision)
                or precision < 0
            ):
                raise CompareError(
                    f"invalid precision for row {key} in scenario {column.id}"
                )
    if base_id not in by_id:
        raise CompareError(f"unknown base scenario: {base_id}")

    base = by_id[base_id]
    others = [column for column_id, column in by_id.items() if column_id != base_id]
    grouped: dict[str, list[str]] = {}
    figures: dict[str, Figure] = {}
    displayed = (base, *others)
    for column in displayed:
        for key, figure in column.figures.items():
            if key not in figures:
                figures[key] = figure
                grouped.setdefault(figure.group, []).append(key)

    basis_reasons = {}
    for column in others:
        issues = _basis_issues(base, column)
        basis_reasons[column.id] = {
            scope: _scope_reasons(issues, scope) for scope in _SCOPES
        }

    rows = []
    for keys in grouped.values():
        for key in keys:
            figure = figures[key]
            base_figure = base.figures.get(key)
            cells = {base.id: _value_cell(base_figure, base.state)}
            for column in others:
                candidate = column.figures.get(key)
                scope = _scope(base_figure or candidate or figure)
                cells[column.id] = _scenario_cell(
                    candidate,
                    base_figure,
                    column.state,
                    base.state,
                    basis_reasons[column.id].get(scope),
                    key,
                )
            if only_differing and _row_agrees(cells, base_id):
                continue
            rankable = (
                _rankable_ids(cells, displayed, key) if figure.better else frozenset()
            )
            rows.append(
                Row(
                    key,
                    figure.group,
                    figure.label,
                    figure.unit,
                    figure.better,
                    cells,
                    rankable,
                )
            )

    headings = tuple(
        ColumnHeading(
            c.id, c.name, c.state, _currency(c), _basis_value(c, "money_year")
        )
        for c in displayed
    )
    return Table(base_id, headings, tuple(rows), tuple(by_id))


def rank(table: Table, row_key: str) -> list[str]:
    """Rank usable numeric figures with ties in input order.

    The base establishes the unit and basis if usable. Otherwise the first
    current numeric peer with a complete relevant basis establishes them.
    """
    row = next((row for row in table.rows if row.key == row_key), None)
    if row is None:
        raise CompareError(f"unknown row: {row_key}")
    if row.better not in ("lower", "higher"):
        raise CompareError(f"row {row_key} has no ranking direction")

    order = table._input_order
    ranked = [column_id for column_id in order if column_id in row._rankable]
    if any(row.cells[id].precision for id in ranked):
        ranked = _rank_with_precision(ranked, row.cells, row.better)
    else:
        ranked.sort(key=lambda id: row.cells[id].value, reverse=row.better == "higher")
    return ranked + [column_id for column_id in order if column_id not in row._rankable]


def _rank_with_precision(order, cells, direction):
    """Preserve input order among peers with no demonstrably better predecessor."""
    scores = {
        id: cells[id].value * (-1 if direction == "higher" else 1) for id in order
    }
    predecessors = {id: set() for id in order}
    for id in order:
        for peer in order:
            gap = scores[id] - scores[peer]
            if gap > 0 and gap >= cells[id].precision + cells[peer].precision:
                predecessors[id].add(peer)
    result = []
    while predecessors:
        best = next(id for id, ahead in predecessors.items() if not ahead)
        result.append(best)
        del predecessors[best]
        for ahead in predecessors.values():
            ahead.discard(best)
    return result


def to_rows(table: Table) -> list[list[Value]]:
    """Flatten values for CSV or a workbook, with mixed units in display order."""
    base, *others = table.columns
    header = ["Label", "Unit", base.name, f"{base.name} reason"]
    for column in others:
        name = column.name
        header.extend(
            [name, f"{name} difference", f"{name} difference (%)", f"{name} reason"]
        )

    rows: list[list[Value]] = [header]
    for row in table.rows:
        units = [
            (c.name, _export_unit(row.cells[c.id], c))
            for c in table.columns
            if row.cells[c.id].unit is not None
        ]
        if len({unit for _, unit in units}) > 1:
            unit = ", ".join(f"{name} ({unit or 'unitless'})" for name, unit in units)
        else:
            unit = units[0][1] if units else row.unit
        base_cell = row.cells[base.id]
        flat = [row.label, unit, base_cell.value, base_cell.reason]
        for column in others:
            cell = row.cells[column.id]
            flat.extend([cell.value, cell.diff_abs, cell.diff_pct, cell.reason])
        rows.append(flat)
    return rows


def _export_unit(cell: Cell, column: ColumnHeading) -> str:
    unit = cell.unit or ""
    if cell.financial:
        currency = column.currency or "unknown currency"
        year = column.money_year if column.money_year is not None else "unknown year"
        unit = f"{unit} [{currency}, {year} money year]".strip()
    if cell.unit == "%":
        unit += " (difference in percentage points)"
    return unit
