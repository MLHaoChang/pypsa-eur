# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""Write a finished multi-scenario comparison without reading or recalculating results."""

from __future__ import annotations

import re
from itertools import groupby

from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.cell.rich_text import CellRichText
from openpyxl.comments import Comment
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from services.compare.many import Table, _export_unit
from services.results_workbook.cells import heading, put, width

__all__ = ["write_comparison"]

_MAX_COLUMNS = 16_384
_MAX_TEXT = 32_767
_NUMBER = "#,##0.00########"
_POINTS = f'{_NUMBER}" percentage points"'
_BAD_TITLE = re.compile(r"[\x00-\x1f\x7f\\/*?:\[\]']")
# Only short, literal units enter number formats. The Unit cell always carries
# the full mixed-unit mapping, including any text that cannot be formatted here.
_FORMAT_UNIT = re.compile(r"[\w .,%+/()\[\]€$£¥µ°²³-]{1,48}")
_MAX_UNIT_FORMATS = 64


def _sheet_title(wb, title: str) -> str:
    stem = _BAD_TITLE.sub("_", title).strip() or "Comparison"
    taken = {name.casefold() for name in wb.sheetnames} | {"history"}
    candidate = stem[:31]
    suffix_number = 2
    while candidate.casefold() in taken:
        suffix = f" ({suffix_number})"
        candidate = stem[: 31 - len(suffix)] + suffix
        suffix_number += 1
    return candidate


def _preserve_text(cell):
    if cell.value == "":
        # openpyxl writes a plain empty string as a blank cell. An explicit
        # inline text run survives save and reload as the empty string.
        cell.value = CellRichText([""])
    elif cell.data_type == "e":
        cell.data_type = "s"


def _put(ws, row, col, value):
    cell = put(ws, row, col, value)
    _preserve_text(cell)
    return cell


def _heading(ws, row, values, col=1):
    heading(ws, row, values, col=col)
    for index in range(col, col + len(values)):
        _preserve_text(ws.cell(row, index))


def _number(ws, row, col, value, number_format=_NUMBER):
    cell = _put(ws, row, col, value)
    if cell.data_type == "n":
        cell.number_format = number_format
    return cell


def write_comparison(wb, table: Table, *, title: str = "Comparison") -> Worksheet:
    """Append a comparison sheet, keeping the table's original numeric values."""
    column_count = 4 * len(table.columns)
    if column_count > _MAX_COLUMNS:
        raise ValueError(
            f"Excel allows at most {_MAX_COLUMNS:,} columns per sheet. "
            "Select fewer scenarios for the comparison."
        )

    ws = wb.create_sheet(_sheet_title(wb, title))
    base, *scenarios = table.columns
    _heading(ws, 1, [title])
    _heading(ws, 2, ["Base"])
    _put(ws, 2, 2, base.name)
    for row_num, label in enumerate(["Scenario", "State", "Currency", "Money year"], 3):
        _heading(ws, row_num, [label])
    _heading(ws, 7, ["Label", "Unit"])
    widths = {"A": 38, "B": 32}
    blocks = []
    for index, column in enumerate((base, *scenarios)):
        start = 3 if index == 0 else 1 + index * 4
        letter = get_column_letter(start)
        blocks.append((column, start, letter))
        _heading(ws, 3, [column.name], col=start)
        for row_num, value in enumerate(
            [column.state, column.currency, column.money_year], 4
        ):
            _put(ws, row_num, start, value)
        if index:
            _heading(ws, 7, ["Value", "Difference", "%", "Reason"], col=start)
            widths[get_column_letter(start + 1)] = 28
            widths[get_column_letter(start + 2)] = 20
        else:
            _heading(ws, 7, ["Value", "Reason"], col=start)
        widths[letter] = 38
        widths[get_column_letter(start + (3 if index else 1))] = 39
    width(ws, widths)
    ws.freeze_panes = "B8"

    unit_formats: dict[str, str] = {}
    row_num = 8
    for group, rows in groupby(table.rows, key=lambda row: row.group):
        _heading(ws, row_num, [group])
        row_num += 1
        for row in rows:
            cells = [
                (column, start, letter, row.cells[column.id])
                for column, start, letter in blocks
            ]
            units = {
                column.id: _export_unit(cell, column)
                for column, _, _, cell in cells
                if cell.unit is not None
            }
            mixed = len(set(units.values())) > 1
            note_units = False
            if mixed:
                labels = [
                    (column.name, f"{letter}: {units[column.id] or 'unitless'}")
                    for column, _, letter, _ in cells
                    if column.id in units
                ]
                unit_label = ", ".join(f"{name} ({label})" for name, label in labels)
                if len(unit_label) > _MAX_TEXT:
                    unit_label = ", ".join(label for _, label in labels)
                if len(unit_label) > _MAX_TEXT:
                    unit_label = "See notes on the value cells for units."
                    note_units = True
            else:
                unit_label = next(iter(units.values()), row.unit) or "unitless"
            _put(ws, row_num, 1, row.label)
            _put(ws, row_num, 2, unit_label)
            for column, start, _, cell in cells:
                unit = "%" if cell.unit == "%" else units.get(column.id, "")
                if (
                    mixed
                    and unit not in unit_formats
                    and len(unit_formats) < _MAX_UNIT_FORMATS
                ):
                    if _FORMAT_UNIT.fullmatch(unit):
                        unit_formats[unit] = f'{_NUMBER}" {unit}"'
                number_format = unit_formats.get(unit, _NUMBER) if mixed else _NUMBER
                value_cell = _number(ws, row_num, start, cell.value, number_format)
                if note_units and column.id in units:
                    value_cell.comment = Comment(
                        ILLEGAL_CHARACTERS_RE.sub("�", units[column.id]) or "unitless",
                        "GridSpine",
                    )
                if column.id == base.id:
                    _put(ws, row_num, start + 1, cell.reason)
                else:
                    points = cell.diff_unit == "percentage points"
                    _number(
                        ws,
                        row_num,
                        start + 1,
                        cell.diff_abs,
                        _POINTS if points else _NUMBER,
                    )
                    _number(ws, row_num, start + 2, cell.diff_pct)
                    reason = cell.reason or (
                        "difference in percentage points" if points else "—"
                    )
                    _put(ws, row_num, start + 3, reason)
            row_num += 1

    row_num += 1
    _heading(ws, row_num, ["Better"])
    _put(
        ws,
        row_num,
        2,
        "Higher or lower describes the preferred value for the indicated metric.",
    )
    for row in table.rows:
        if row.better is not None:
            row_num += 1
            _put(ws, row_num, 1, row.label)
            _put(ws, row_num, 2, row.better)
            _put(ws, row_num, 3, row.group)
    row_num += 1
    _heading(ws, row_num, ["Non-current scenarios"])
    for column in table.columns:
        if column.state != "up_to_date":
            row_num += 1
            _put(ws, row_num, 1, column.name)
            _put(ws, row_num, 2, column.state)
    return ws
