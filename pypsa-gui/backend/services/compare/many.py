# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""Compare already-computed figures without reading result records or networks.

Rows use free keys. To mark money and energy rows, adapters can use the
case-insensitive groups cost, costs, money, economics, and energy. Units also
identify money (currency symbols and the listed currency codes with optional
SI prefixes) and energy (prefixed Wh and J as the main unit). Energy units can
also be used for storage sizes, which receive the same conservative check.

Hours, years and the way of planning must match for cost and energy. Money
also requires the same money year. A missing basis entry on either side is
unknown, including when both sides omit it. Values and deltas are unrounded.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from math import isfinite
from typing import Literal

type State = Literal["up_to_date", "out_of_date", "no_result", "failed"]
type Value = float | str | None
type Direction = Literal["lower", "higher"]

_STATES = {
    "up_to_date": "base",
    "out_of_date": "result is out of date",
    "no_result": "no result",
    "failed": "calculation failed",
}
_BASIS_FIELDS = {
    "hours": "hours",
    "years": "years",
    "way": "way of planning",
    "money_year": "money year",
}
# Include the native tariff currencies and historical BGN from models/commercial.py.
_CURRENCY = re.compile(
    r"[€$£¥₹₩₽₣]|\b[kMGT]?(?:AUD|BGN|CAD|CHF|CNY|CZK|DKK|EUR|GBP|HUF|INR|JPY|"
    r"NOK|NZD|PLN|RON|SEK|USD)\b"
)
_ENERGY = re.compile(r"^[kMGT]?(?:Wh|J)(?![A-Za-z])")
_MONEY_GROUPS = {"cost", "costs", "money", "economics"}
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


@dataclass(frozen=True)
class Cell:
    value: Value
    unit: str | None
    diff_abs: float | None = None
    diff_pct: float | None = None
    reason: str | None = None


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


def _basis_issues(base: Column, column: Column) -> dict[str, str]:
    issues = {}
    for field, label in _BASIS_FIELDS.items():
        left = base.basis.get(field)
        right = column.basis.get(field)
        if left is None or right is None:
            issues[field] = f"missing {label}"
        elif left != right:
            issues[field] = f"different {label}"
    return issues


def comparable(base: Column, column: Column) -> list[str]:
    """In basis field order, why cost or energy figures cannot be compared."""
    return list(_basis_issues(base, column).values())


def _basis_scope(figure: Figure) -> str | None:
    group = figure.group.strip().casefold()
    if group in _MONEY_GROUPS or _CURRENCY.search(figure.unit):
        return "money"
    if group == "energy" or _ENERGY.match(figure.unit.strip()):
        return "energy"
    return None


def _scope_reasons(issues: Mapping[str, str], scope: str) -> str:
    return ", ".join(
        reason
        for field, reason in issues.items()
        if scope == "money" or scope == "energy" and field != "money_year"
    )


def _rankable_ids(
    cells: Mapping[str, Cell], columns: tuple[Column, ...], scope: str
) -> frozenset[str]:
    peers = [
        column
        for column in columns
        if column.state == "up_to_date"
        and isinstance(cells[column.id].value, (int, float))
    ]
    complete = (
        peer for peer in peers if not _scope_reasons(_basis_issues(peer, peer), scope)
    )
    reference = next(complete, None)
    if reference is None:
        return frozenset()
    unit = cells[reference.id].unit
    return frozenset(
        peer.id
        for peer in peers
        if cells[peer.id].unit == unit
        and not _scope_reasons(_basis_issues(reference, peer), scope)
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
    value, unit = figure.value, figure.unit
    reason = None
    if state != "up_to_date":
        reason = _STATES[state]
    elif base_state != "up_to_date":
        reason = f"base scenario: {_STATES[base_state]}"
    elif value is None:
        reason = "no value"
    elif base_figure is not None and unit != base_figure.unit:
        reason = "different units"
    elif basis_reasons:
        reason = basis_reasons
    elif base_figure is None:
        reason = _ABSENT_FROM_BASE
    elif base_figure.value is None:
        reason = _NO_BASE_VALUE
    else:
        base_value = base_figure.value
        if isinstance(value, str) and isinstance(base_value, str):
            return Cell(
                value, unit, reason="same" if value == base_value else "differs"
            )
        if isinstance(value, str) or isinstance(base_value, str):
            return Cell(value, unit, reason="number and text")
        try:
            difference = value - base_value
            percent = difference / base_value * 100 if base_value else None
            if isfinite(difference) and (percent is None or isfinite(percent)):
                return Cell(value, unit, difference, percent)
        except OverflowError as exc:
            raise CompareError(f"non-finite difference for row {row_key}") from exc
        raise CompareError(f"non-finite difference for row {row_key}")
    return Cell(value, unit, reason=reason)


def _base_cell(figure: Figure | None, state: State) -> Cell:
    if figure is None:
        return Cell(None, None, reason=_ABSENT)
    if state != "up_to_date":
        return Cell(figure.value, figure.unit, reason=_STATES[state])
    return Cell(
        figure.value, figure.unit, reason="no value" if figure.value is None else "base"
    )


def _row_agrees(cells: Mapping[str, Cell], base_id: str) -> bool:
    base = cells[base_id]
    return base.reason == "base" and all(
        cell.diff_abs == 0 or cell.reason == "same"
        for column_id, cell in cells.items()
        if column_id != base_id
    )


def table(
    columns: Iterable[Column], *, base_id: str, only_differing: bool = False
) -> Table:
    """Group first-seen rows, taking the base's ordering and metadata first.

    The base is the first displayed column regardless of input order. Scenario
    cells retain their original value and unit whenever a figure was supplied.
    Percent is the signed change divided by the signed base, times 100.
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
        for key, figure in column.figures.items():
            value = figure.value
            if isinstance(value, float) and not isfinite(value):
                raise CompareError(
                    f"non-finite value for row {key} in scenario {column.id}"
                )
    if base_id not in by_id:
        raise CompareError(f"unknown base scenario: {base_id}")

    base = by_id[base_id]
    others = [column for column_id, column in by_id.items() if column_id != base_id]
    grouped: dict[str, list[str]] = {}
    figures: dict[str, Figure] = {}
    scopes: dict[str, str] = {}
    displayed = (base, *others)
    for column in displayed:
        for key, figure in column.figures.items():
            if key not in figures:
                figures[key] = figure
                grouped.setdefault(figure.group, []).append(key)
            scope = _basis_scope(figure)
            if scope == "money" or scope == "energy" and key not in scopes:
                scopes[key] = scope

    basis_reasons = {}
    for column in others:
        issues = _basis_issues(base, column)
        basis_reasons[column.id] = {
            scope: _scope_reasons(issues, scope) for scope in ("money", "energy")
        }

    rows = []
    for keys in grouped.values():
        for key in keys:
            figure = figures[key]
            base_figure = base.figures.get(key)
            cells = {base.id: _base_cell(base_figure, base.state)}
            scope = scopes.get(key, "")
            for column in others:
                cells[column.id] = _scenario_cell(
                    column.figures.get(key),
                    base_figure,
                    column.state,
                    base.state,
                    basis_reasons[column.id].get(scope),
                    key,
                )
            if only_differing and _row_agrees(cells, base_id):
                continue
            rankable = (
                _rankable_ids(cells, displayed, scope) if figure.better else frozenset()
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

    headings = tuple(ColumnHeading(c.id, c.name, c.state) for c in displayed)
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
    ranked.sort(
        key=lambda column_id: row.cells[column_id].value, reverse=row.better == "higher"
    )
    return ranked + [column_id for column_id in order if column_id not in row._rankable]


def to_rows(table: Table) -> list[list[Value]]:
    """Flatten values for CSV or a workbook, with mixed units in display order."""
    base, *others = table.columns
    header = ["Label", "Unit", base.name]
    for column in others:
        header.extend(
            [column.name, f"{column.name} difference", f"{column.name} difference (%)"]
        )

    rows: list[list[Value]] = [header]
    for row in table.rows:
        units = {cell.unit for cell in row.cells.values() if cell.unit is not None}
        unit = row.unit
        if len(units) > 1:
            unit = ", ".join(
                f"{column.name} ({row.cells[column.id].unit or 'unitless'})"
                for column in table.columns
                if row.cells[column.id].unit is not None
            )
        flat = [row.label, unit, row.cells[base.id].value]
        for column in others:
            cell = row.cells[column.id]
            flat.extend([cell.value, cell.diff_abs, cell.diff_pct])
        rows.append(flat)
    return rows
