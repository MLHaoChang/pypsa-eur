# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Preview a structured request for changes to a scenario table."""

from dataclasses import dataclass, field
from itertools import product
from math import prod
from sys import float_info
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
)

from services.scenario_table import CONFIG, Cell, Column, Name, Row, Table


class Option(BaseModel):
    # Let propose report non-finite percentages alongside other named refusals.
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: Name
    op: Name | None = None
    value: StrictInt | StrictFloat | StrictStr | StrictBool | None = None


class Change(BaseModel):
    model_config = CONFIG
    component: Name
    attribute: Name
    unit: Name | None = None
    label: Name
    options: list[Option]

    @property
    def row(self) -> Row:
        return Row(component=self.component, attribute=self.attribute, unit=self.unit)


class Ask(BaseModel):
    """A validated request in the order its changes and options should appear."""

    model_config = CONFIG
    changes: list[Change]
    together: Literal["one_by_one", "all_combinations"]
    prefix: Name


@dataclass
class Proposal:
    """Rows and columns are additions. Sentences follow the column order."""

    table: Table
    count: int = 0
    rows: dict[str, Row] = field(default_factory=dict)
    columns: dict[str, Column] = field(default_factory=dict)
    sentences: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)


def _options(change, result):
    if not change.options:
        result.refusals.append(f"{change.label} has no options.")
        return []

    names, values = set(), set()
    choices = []
    has_explicit_base = any(option.op is None for option in change.options)
    for option in change.options:
        name, op, value = option.name, option.op, option.value
        description = f"{change.label} option {name!r}"
        if name in names:
            result.refusals.append(f"{description} repeats an option name.")
            continue
        names.add(name)
        if op == "percent":
            if type(value) not in (int, float) or not abs(value) <= float_info.max:
                result.refusals.append(f"{description} needs a finite percent value.")
                continue
            if value < -100:
                result.refusals.append(f"{description} is below -100 %.")
                continue

        # Treat equal integers and floats as the same value, but keep booleans
        # distinct from numbers, as Table.resolve does.
        key = None if op is None else (isinstance(value, bool), value)
        if key in values:
            result.refusals.append(f"{description} repeats an option value.")
            continue
        values.add(key)
        if op is None:
            choices.append((name, None))
        elif op == "percent" and value == 0:
            result.notes.append(f"{description} is 0 % and was dropped as base.")
            if not has_explicit_base:
                choices.append((f"base {change.label}", None))
        else:
            try:
                cell = Cell(op, value)
            except ValidationError:
                result.refusals.append(
                    f"{description} has an invalid operation or value for a table cell."
                )
                continue
            choices.append((name, cell))
    return choices


def _available_name(preferred, used):
    candidate = preferred
    number = 2
    while candidate in used:
        candidate = f"{preferred} {number}"
        number += 1
    return candidate


def _overlap_notes(changes):
    groups = {
        (change.component, change.attribute): change.label
        for change in changes
        if change.unit is None and change.component != "site"
    }
    for change in changes:
        if change.unit is not None and (
            group := groups.get((change.component, change.attribute))
        ):
            yield f"{change.label} wins over {group} for {change.unit} when both are changed."


def propose(table: Table, ask: Ask, *, most: int = 24) -> Proposal:
    """Build a sparse preview without resolving, persisting, or running it."""
    result = Proposal(table)
    seen = {}
    choices_by_change = []
    for change in ask.changes:
        row = change.row
        if row in seen:
            result.refusals.append(
                f"{change.label} and {seen[row]} change the same input row ({row.label})."
            )
        seen[row] = change.label
        choices_by_change.append(_options(change, result))
    if result.refusals:
        return result

    active = [
        [(name, cell) for name, cell in choices if cell is not None]
        for choices in choices_by_change
    ]
    if ask.together == "one_by_one":
        factors = [len(choices) for choices in active]
        result.count = sum(factors)
        separator = " + "
    else:
        factors = [len(choices) for choices in choices_by_change]
        has_base = all(
            len(choices) > len(edits)
            for choices, edits in zip(choices_by_change, active)
        )
        result.count = prod(factors) - int(has_base)
        separator = " x "
    if result.count > most:
        detail = separator.join(map(str, factors))
        if ask.together == "all_combinations" and has_base:
            detail += " - 1"
        equation = f"{detail} = " if detail != str(result.count) else ""
        result.refusals.append(f"{equation}{result.count} scenarios; at most {most}")
        return result
    if not result.count:
        return result

    row_keys = {row: key for key, row in table.rows.items()}
    edited_changes = []
    for change, edits in zip(ask.changes, active):
        if not edits:
            continue
        edited_changes.append(change)
        row = change.row
        if row not in row_keys:
            name = _available_name(change.label, table.rows)
            table = table.add_row(name, row)
            row_keys[row] = name
            result.rows[name] = row

    if ask.together == "one_by_one":
        cases = (
            ((change, name, cell),)
            for change, choices in zip(ask.changes, active)
            for name, cell in choices
        )
    else:
        result.notes.extend(_overlap_notes(edited_changes))
        cases = (
            tuple(
                (change, name, cell)
                for change, (name, cell) in zip(ask.changes, options, strict=True)
            )
            for options in product(*choices_by_change)
        )

    for case in cases:
        names, descriptions, cells = [], [], {}
        for change, option_name, cell in case:
            names.append(option_name)
            if cell is not None:
                cells[row_keys[change.row]] = cell
            description = option_name
            if cell is not None and cell.op == "percent":
                description = f"{change.label} {cell.value:+}".removesuffix(".0") + " %"
            descriptions.append(description)
        if cells:
            column_name = _available_name(
                f"{ask.prefix} {', '.join(names)}", table.columns
            )
            table = table.add(column_name, cells)
            result.columns[column_name] = table.columns[column_name]
            result.sentences.append(", ".join(descriptions))

    result.table = table
    return result
