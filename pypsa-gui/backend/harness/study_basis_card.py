"""
DC study chain 38 (PR B): the cards of the study basis's write tools.

``set_study_criterion``, ``reset_study_criterion`` and ``set_study_boundary``
each preview as a settings_edit card. The preview checks access and the DC
template first (``chat_scope.dc_project``), then another user's project lock,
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

from harness.edit_card import Adapter, _refuse, register
from harness.edit_card_records import _read_value, _refuse_foreign_lock, _value_row

SECTION = "Study basis"
BOUNDARY_FIELDS = (
    ("poc", "Point of connection"),
    ("assets_in", "Assets inside the boundary"),
    ("assets_out", "Assets outside the boundary"),
    ("grid_role", "Grid role"),
)


def _project():
    from services.study_chain.chat_scope import dc_project

    project = dc_project()  # access and the DC template first
    _refuse_foreign_lock(project)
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


def _stored() -> dict:
    """The basis as stored now, read afresh (the readback's source)."""
    from services import study_chain

    view = study_chain.study_basis(_project().directory)
    return view.get("basis") or {}


def _binding(args: dict) -> dict:
    """The stored basis the card was previewed against, as a fingerprint."""
    from services import study_chain

    view = study_chain.study_basis(_project().directory)
    body = json.dumps(view.get("basis"), sort_keys=True, default=str)
    return {"stored_basis": hashlib.sha256(body.encode()).hexdigest()[:16]}


def _criterion_rows(cid: str, old: dict, new: dict) -> list[dict]:
    from services.study_chain import basis as B

    spec = B.CRITERIA[cid]
    label = f"{spec['label']} ({cid})"
    return [
        _value_row(
            SECTION,
            f"basis:{cid}:value",
            label,
            old.get("value"),
            new.get("value"),
            unit=spec.get("unit") or "",
        ),
        _value_row(
            SECTION,
            f"basis:{cid}:note",
            f"{label} · why",
            old.get("note"),
            new.get("note"),
        ),
        _value_row(
            SECTION,
            f"basis:{cid}:source",
            f"{label} · source",
            old.get("source"),
            new.get("source"),
        ),
    ]


def _criterion_preview(change: str):
    def preview(args: dict) -> list[dict]:
        cid = args.get("cid")
        current, after = _plan(change, args)
        return _criterion_rows(cid, current["criteria"][cid], after["criteria"][cid])

    return preview


def _criterion_readback(args: dict, rows: list[dict]) -> list[Any]:
    stored = (_stored().get("criteria") or {}).get(args.get("cid")) or {}
    return [
        _read_value(row, stored.get(row["field"].rsplit(":", 1)[1])) for row in rows
    ]


def _boundary_preview(args: dict) -> list[dict]:
    current, after = _plan("boundary", args)
    old, new = current.get("boundary") or {}, after.get("boundary") or {}
    rows = [
        _value_row(
            SECTION,
            f"boundary:{key}",
            f"System boundary · {label}",
            old.get(key),
            new.get(key),
        )
        for key, label in BOUNDARY_FIELDS
    ]
    rows.append(
        _value_row(
            SECTION,
            "boundary:note",
            "System boundary · why",
            old.get("note"),
            new.get("note"),
        )
    )
    return rows


def _boundary_readback(args: dict, rows: list[dict]) -> list[Any]:
    stored = _stored().get("boundary") or {}
    return [_read_value(row, stored.get(row["field"].split(":", 1)[1])) for row in rows]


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
