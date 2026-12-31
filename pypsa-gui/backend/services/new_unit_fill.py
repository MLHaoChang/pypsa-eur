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
    """What a file left open for its storage units: per unit the columns with an empty cell, and the columns the
    file does not have at all (None when the file has no storage units)."""

    by_unit: dict[str, list[str]] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)


def _from_table(header: list[Any], rows: list[list[Any]]) -> EmptyCells:
    keys = [str(h).strip() if h is not None else "" for h in header]
    if "name" not in keys:
        return EmptyCells()
    at = {k: i for i, k in enumerate(keys) if k}
    out = EmptyCells()
    units = 0
    for row in rows:
        cell = row[at["name"]] if at["name"] < len(row) else None
        if cell is None or not str(cell).strip():
            continue
        units += 1
        empty = []
        for col in _columns():
            if col not in at:
                continue
            v = row[at[col]] if at[col] < len(row) else None
            if v is None or (isinstance(v, str) and not v.strip()):
                empty.append(col)
        if empty:
            out.by_unit[str(cell).strip()] = empty
    if units:
        out.missing = [c for c in _columns() if c not in at]
    return out


def empty_cells_csv(folder: str | pathlib.Path) -> EmptyCells:
    """The storage units' open cells of a folder of the engine's CSV tables."""
    path = pathlib.Path(folder) / "storage_units.csv"
    if not path.is_file():
        return EmptyCells()
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    return _from_table(rows[0], rows[1:]) if rows else EmptyCells()


def empty_cells_xlsx(path: str | pathlib.Path) -> EmptyCells:
    """The storage units' open cells of a workbook, in any of the layouts the reader takes."""
    import openpyxl
    from gridspine.ingest import excel_layout as L

    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    try:
        for sheet, key_row, first_row in (
            _NATIVE_SHEET,
            (L.SHEET_OF["StorageUnit"], L.ROW_KEY, L.FIRST_DATA_ROW),
        ):
            if sheet not in wb.sheetnames:
                continue
            rows = [list(r) for r in wb[sheet].iter_rows(values_only=True)]
            if len(rows) < key_row:
                continue
            found = _from_table(rows[key_row - 1], rows[first_row - 1 :])
            if found.by_unit or found.missing:
                return found
        return EmptyCells()
    finally:
        wb.close()


def fill(n, cells: EmptyCells) -> list[str]:
    """Fill the open cells on the read network and say what was done, one line per unit and one for the columns the
    file lacks. Nothing is written for a unit the network does not hold."""
    said: list[str] = []
    frame = n.storage_units
    engine = new_unit_defaults.engine_defaults()
    for name, columns in cells.by_unit.items():
        if name not in frame.index:
            continue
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
            parts = ", ".join(f"{col} = {_shown(v)}" for col, v in written.items())
            kind = (
                "a new battery"
                if battery
                else "a new storage unit that is not a battery"
            )
            said.append(
                f"Storage · “{name}”: empty cells filled with what {kind} gets: {parts}."
            )
    units = len(frame.index)
    if cells.missing and units:
        kept = ", ".join(
            f"{col} = {_shown(engine[('StorageUnit', col)])}" for col in cells.missing
        )
        said.append(
            f"Storage: the file has no column for {', '.join(cells.missing)}, so its {units} storage unit(s) keep the "
            f"engine's values ({kept}). To get the app's values for a new unit, add the column and leave its cells "
            "empty."
        )
    return said


def _shown(v: Any) -> str:
    if isinstance(v, bool):
        return "on" if v else "off"
    return f"{float(v):g}" if isinstance(v, (int, float)) else str(v)
