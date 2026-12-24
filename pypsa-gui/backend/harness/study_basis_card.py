"""
DC study chain 38 (PR B): the cards of the study basis's write tools.

``set_study_criterion``, ``reset_study_criterion`` and ``set_study_boundary``
each preview as a settings_edit card. The preview checks access and the DC
template first (``chat_scope.chain_project``), then another user's project lock,
then computes the basis the write would store (``chat_scope.planned_basis``,
the service's own steps, no write). A call that would store nothing is
refused (``empty_edit``). Every value the write stores is a row: the
criterion's value and its why, or each boundary field and its why. The card
binds the stored basis it previewed against (``binding``), so a basis that
moved before apply is ``edit_preview_stale``.

The readback re-reads the basis from the store, never from the handler's
result, so ``verified`` means the stored basis now holds every row's new
value (GK B (95) B4).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

# Attribute access at call time: the modules import each other.
from harness import edit_card_records as records
from harness.edit_card import Adapter, _refuse, register

SECTION = "Study basis"
SOURCE_WORDS = {"code": "Cited code", "user_choice": "User choice"}
ROLE_WORDS = {"island": "Island", "grid_connected": "Grid-connected", "both": "Both"}
# A boundary cell is cut here; a longer list's change still shows, as
# "(changed)" with a fingerprint (`edit_card_records._value_row`).
CELL_CHARS = 160


def _words(table: dict):
    return lambda v: "not set" if v is None else table.get(v, str(v))


def _names(v) -> str:
    """A boundary list, or the point of connection, as the words it holds."""
    if v is None:
        return "not set"
    if isinstance(v, dict):
        text = (
            ", ".join(f"{k} {v[k]}" for k in ("bus", "link") if v.get(k)) or "not set"
        )
    elif isinstance(v, list):
        text = ", ".join(str(x) for x in v) or "none"
    else:
        text = str(v)
    return text if len(text) <= CELL_CHARS else text[: CELL_CHARS - 1] + "…"


BOUNDARY_FIELDS = (
    ("poc", "Point of connection", _names),
    ("assets_in", "Assets inside the boundary", _names),
    ("assets_out", "Assets outside the boundary", _names),
    ("grid_role", "Grid role", _words(ROLE_WORDS)),
    ("note", "Why", None),
)
CRITERION_CELLS = {"source": _words(SOURCE_WORDS)}


def _project():
    from services.study_chain.chat_scope import chain_project

    project = chain_project()  # access and the DC template first
    records._refuse_foreign_lock(project)
    return project


def _plan(change: str, args: dict) -> tuple[dict, dict]:
    from services.study_chain.chat_scope import planned_basis

    current, after = planned_basis(_project().directory, change, args)
    if after == current:
        _refuse(
            "empty_edit",
            "The study basis already holds this; nothing would change.",
        )
    return current, after


# What a row reads back when the store cannot be read: never a card's `new`,
# so the receipt reads uncertain, not empty (MARKER-UNREADABLE-1).
UNREADABLE = "(the stored study basis cannot be read)"


def _stored() -> dict | None:
    """The basis as stored now, read afresh (the readback's source); None when
    the store cannot be read."""
    from services import study_chain

    return study_chain.study_basis(_project().directory).get("basis")


def _binding(args: dict) -> dict:
    """The stored basis the card was previewed against, as a fingerprint."""
    from services import study_chain

    view = study_chain.study_basis(_project().directory)
    body = json.dumps(view.get("basis"), sort_keys=True, default=str)
    return {"stored_basis": hashlib.sha256(body.encode()).hexdigest()[:16]}


def _criterion_rows(cid: str, old: dict, new: dict) -> list[dict]:
    from services.study_chain import basis as B

    spec = B.CRITERIA[cid]
    # The label stands in for the cid (labels are unique, pinned by a test;
    # the raw call with the cid is in the card's Details fold), in the study
    # basis page's own words (UX 47). Only the parts that change are rows.
    label = spec["label"]
    parts = (
        ("value", label, spec.get("unit") or ""),
        ("note", f"{label} · Why", ""),
        ("source", f"{label} · Source", ""),
    )
    return [
        records._value_row(
            SECTION,
            f"basis:{cid}:{key}",
            text,
            old.get(key),
            new.get(key),
            cell=CRITERION_CELLS.get(key),
            unit=unit,
        )
        for key, text, unit in parts
        if old.get(key) != new.get(key)
    ]


def _criterion_preview(change: str):
    def preview(args: dict) -> list[dict]:
        cid = args.get("cid")
        current, after = _plan(change, args)
        return _criterion_rows(cid, current["criteria"][cid], after["criteria"][cid])

    return preview


def _criterion_readback(args: dict, rows: list[dict]) -> list[Any]:
    basis = _stored()
    if basis is None:
        return [UNREADABLE for _ in rows]
    stored = (basis.get("criteria") or {}).get(args.get("cid")) or {}
    out = []
    for row in rows:
        key = row["field"].rsplit(":", 1)[1]
        out.append(records._read_value(row, stored.get(key), CRITERION_CELLS.get(key)))
    return out


def _boundary_preview(args: dict) -> list[dict]:
    current, after = _plan("boundary", args)
    old, new = current.get("boundary") or {}, after.get("boundary") or {}
    return [
        records._value_row(
            SECTION,
            f"boundary:{key}",
            f"System boundary · {label}",
            old.get(key),
            new.get(key),
            cell=cell,
        )
        for key, label, cell in BOUNDARY_FIELDS
    ]


def _boundary_readback(args: dict, rows: list[dict]) -> list[Any]:
    basis = _stored()
    if basis is None:
        return [UNREADABLE for _ in rows]
    stored = basis.get("boundary") or {}
    cells = {key: cell for key, _, cell in BOUNDARY_FIELDS}
    out = []
    for row in rows:
        key = row["field"].split(":", 1)[1]
        out.append(records._read_value(row, stored.get(key), cells.get(key)))
    return out


for _tool, _change in (
    ("set_study_criterion", "override"),
    ("reset_study_criterion", "reset"),
):
    register(
        _tool,
        Adapter(
            "settings_edit",
            _criterion_preview(_change),
            _criterion_readback,
            section_id="scenarios",
            binding=_binding,
        ),
    )
register(
    "set_study_boundary",
    Adapter(
        "settings_edit",
        _boundary_preview,
        _boundary_readback,
        section_id="scenarios",
        binding=_binding,
    ),
)
