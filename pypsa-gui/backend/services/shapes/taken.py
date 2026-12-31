"""
The shape ``taken``: the integrated design that was taken into the project, and whether the stored undo of it can
still run. Read only.
"""

from __future__ import annotations

from services.integrated_design import take, taken
from services.shapes.common import LIST_ITEMS, name, text
from services.shapes.source import OPEN

KIND = "taken"
_ASK_OPEN = "open the project to see whether it can be undone"


def _listed(note: dict, key: str) -> list[str]:
    held = note.get(key)
    return [str(x) for x in held] if isinstance(held, list) else []


def read(source, *, offset: int = 0, only: str | None = None) -> dict:
    """The units the design added; ``only`` keeps the ones of that name."""
    note = (source.network.meta or {}).get(take.NOTE)
    note = note if isinstance(note, dict) else None
    if note is None:
        return {
            "taken": False,
            "undo": taken.NOT_TAKEN,
            "units": [],
            "total": 0,
            "left_out": 0,
        }
    undo = _ASK_OPEN
    if source.state == OPEN and source.context is not None:
        undo = taken.status(source.context, source.directory)
    units = [u for u in _listed(note, "units") if only is None or u == only]
    page = units[max(offset, 0) : max(offset, 0) + LIST_ITEMS]
    return {
        "taken": True,
        "at": text(note.get("at")),
        "design_stored_at": text(note.get("stored_at")),
        "undo": undo,
        "units_that_left": [name(u) for u in _listed(note, "left")[:LIST_ITEMS]],
        "settings_changed": [name(u) for u in _listed(note, "settings")[:LIST_ITEMS]],
        "units": [{"name": name(u)} for u in page],
        "total": len(units),
        "offset": max(offset, 0),
        "left_out": max(len(units) - max(offset, 0) - len(page), 0),
    }
