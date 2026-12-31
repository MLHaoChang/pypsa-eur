"""A storage unit's empty cells in an imported file get what a new unit gets in the app (task 89, owner decision
LIBRARY-BATTERY-3; the rule for files is the coordinator's of 31 December 2026).

Only an EMPTY CELL of a column the FILE HAS is filled: with the battery's values when the unit's carrier makes it a
battery, else with the class's (`asset_schema.new_unit_defaults`). A column the file does not have keeps the engine's
value, because the engine's own export leaves a column out when every unit holds the engine's default: filling it
would change a project that is exported and read back. A cell that holds a value, 0 included, is never touched. Every
filled cell is reported (unit, column, value), and so is every column the file lacks.
"""

from __future__ import annotations

import csv
import pathlib
from dataclasses import dataclass, field
from typing import Any

from services.asset_schema import new_unit_defaults, provenance

#: Sheet of the storage units and the 1-based rows of its column keys and its first unit: the engine's own workbook and
#: the older layout, then the app's input workbook (`gridspine.ingest.excel_layout`).
_NATIVE_SHEET = ("storage_units", 1, 2)


def _columns() -> tuple[str, ...]:
    return tuple(new_unit_defaults.CLASS["StorageUnit"])


@dataclass
class EmptyCells:
    """What a file left open for its storage units: per unit (named as the file names it) the columns with an empty
    cell, the columns the file does not have at all (empty when the file has no storage units), and the words the
    file's own sheet uses for the columns, when it has any."""

    by_unit: dict[str, list[str]] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)


def _na_words() -> frozenset[str]:
    """The words the engine's table reader takes for "no value" ("nan", "N/A", "null" ...)."""
    from pandas._libs.parsers import STR_NA_VALUES

    return frozenset(STR_NA_VALUES)


def _is_empty(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, float):
        return v != v
    return isinstance(v, str) and (not v.strip() or v in _na_words())


def _from_table(
    header: list[Any], rows: list[list[Any]], name_at: int | None
) -> EmptyCells:
    """`name_at` is the column of the unit's name; None looks for the key "name" (the input workbook)."""
    keys = [str(h).strip() if h is not None else "" for h in header]
    if name_at is None:
        if "name" not in keys:
            return EmptyCells()
        name_at = keys.index("name")
    at = {k: i for i, k in enumerate(keys) if k and i != name_at}
    out = EmptyCells()
    seen: set[str] = set()
    for row in rows:
        cell = row[name_at] if name_at < len(row) else None
        if cell is None or not str(cell).strip():
            continue
        name = str(cell)
        if name in seen:
            # The readers keep a repeated name's first row; its later rows say nothing about that unit.
            continue
        seen.add(name)
        empty = [
            col
            for col in _columns()
            if col in at and _is_empty(row[at[col]] if at[col] < len(row) else None)
        ]
        if empty:
            out.by_unit[name] = empty
    if seen:
        out.missing = [c for c in _columns() if c not in at]
    return out


def empty_cells_csv(folder: str | pathlib.Path) -> EmptyCells:
    """The storage units' open cells of a folder of the engine's CSV tables (the first column is the name)."""
    path = pathlib.Path(folder) / "storage_units.csv"
    if not path.is_file():
        return EmptyCells()
    with path.open(newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    return _from_table(rows[0], rows[1:], 0) if rows else EmptyCells()


def empty_cells_xlsx(path: str | pathlib.Path) -> EmptyCells:
    """The storage units' open cells of a workbook, in any of the layouts the reader takes."""
    import openpyxl
    from gridspine.ingest import excel_layout as L

    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    try:
        for sheet, key_row, first_row, name_at, label_row in (
            (*_NATIVE_SHEET, 0, None),
            (L.SHEET_OF["StorageUnit"], L.ROW_KEY, L.FIRST_DATA_ROW, None, L.ROW_LABEL),
        ):
            if sheet not in wb.sheetnames:
                continue
            rows = [list(r) for r in wb[sheet].iter_rows(values_only=True)]
            if len(rows) < key_row:
                continue
            found = _from_table(rows[key_row - 1], rows[first_row - 1 :], name_at)
            if found.by_unit or found.missing:
                if label_row:
                    keys, words = rows[key_row - 1], rows[label_row - 1]
                    found.labels = {
                        str(k).strip(): str(w).strip()
                        for k, w in zip(keys, words)
                        if k is not None and w is not None
                    }
                return found
        return EmptyCells()
    finally:
        wb.close()


def _in_network(n, name: str) -> str | None:
    """The unit a file's name stands for: as written, without the spaces around it, or without the mark the app's
    own export puts before a name that would read as a formula."""
    from routers.io import _unescape_formula

    for candidate in (
        name,
        name.strip(),
        _unescape_formula(name),
        _unescape_formula(name.strip()),
    ):
        if candidate in n.storage_units.index:
            return candidate
    return None


def fill(n, cells: EmptyCells) -> list[str]:
    """Fill the open cells on the read network and say what was done: one line for the units that got the same
    values, and one for the columns the file lacks. Nothing is written for a unit the network does not hold."""
    frame = n.storage_units
    engine = new_unit_defaults.engine_defaults()
    done: set[str] = set()
    #: (battery, the values written) -> the units that got them
    same: dict[tuple, list[str]] = {}
    for written_as, columns in cells.by_unit.items():
        name = _in_network(n, written_as)
        if name is None or name in done:
            continue
        done.add(name)
        carrier = frame.at[name, "carrier"] if "carrier" in frame.columns else ""
        battery = new_unit_defaults.is_battery(carrier)
        values = new_unit_defaults.class_defaults(
            "StorageUnit"
        ) | new_unit_defaults.storage_unit_defaults(carrier)
        written = {}
        for col in columns:
            if col in frame.columns:
                frame.at[name, col] = values[col]
                written[col] = values[col]
        for col, source in new_unit_defaults.library_stamps(carrier, written).items():
            provenance.record(
                n, "StorageUnit", name, col, status="default", source=source
            )
        if written:
            same.setdefault((battery, tuple(written.items())), []).append(name)
    said = [
        _filled_line(battery, written, names)
        for (battery, written), names in same.items()
    ]
    units = len(frame.index)
    if cells.missing and units:
        one = len(cells.missing) == 1
        columns = " and ".join(
            [", ".join(f"{_CARD[c]} ({c})" for c in cells.missing[:-1])] * (not one)
            + [f"{_CARD[cells.missing[-1]]} ({cells.missing[-1]})"]
        )
        kept = [(c, engine[("StorageUnit", c)]) for c in cells.missing]
        held = (
            _on_card(*kept[0], name=False)
            if one
            else ", ".join(_on_card(c, v) for c, v in kept)
        )
        holds = (
            "Its 1 storage unit therefore holds"
            if units == 1
            else f"Its {units} storage units therefore hold"
        )
        said.append(
            f"The file has no column for {columns}. {holds} {held}. For the values of a new unit, add the "
            f"{'column and leave its' if one else 'columns and leave their'} cells empty."
        )
    return said


#: The columns as the unit's card names them.
_CARD = {
    "max_hours": "duration",
    "efficiency_store": "charging efficiency",
    "efficiency_dispatch": "discharging efficiency",
    "cyclic_state_of_charge": "cyclic state of charge",
    "state_of_charge_initial": "initial charge",
}
_NAMES_SHOWN = 5


def _on_card(column: str, value: Any, *, name: bool = True) -> str:
    """A column and its value with the card's name and unit; `name=False` gives the value alone."""
    if column == "cyclic_state_of_charge":
        shown = "on" if value else "off"
    elif column == "max_hours":
        shown = f"{float(value):g} h"
    elif column.startswith("efficiency"):
        shown = f"{float(value) * 100:.3g} %"
    else:
        shown = f"{float(value):g} MWh"
    if name:
        return f"{_CARD[column]} {shown}"
    return (
        f"cyclic state of charge {shown}"
        if column == "cyclic_state_of_charge"
        else shown
    )


def _filled_line(battery: bool, written: tuple, names: list[str]) -> str:
    kind, one, many = (
        ("battery", "battery", "batteries")
        if battery
        else ("storage unit", "storage unit", "storage units")
    )
    listed = ", ".join(f"“{n}”" for n in names[:_NAMES_SHOWN])
    if len(names) > _NAMES_SHOWN:
        listed += f" and {len(names) - _NAMES_SHOWN} more"
    values = ", ".join(_on_card(col, v) for col, v in written)
    head = one if len(names) == 1 else many
    return (
        f"Empty cells of {len(names)} {head} were filled with the values of a new {kind}: {values}. "
        f"{head.capitalize()}: {listed}."
    )
