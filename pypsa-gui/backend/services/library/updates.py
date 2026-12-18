"""SCU 05 L3: which pinned Library items of a project have a later version, and
what changed (read-only).

A project pins a tariff (`import_tariff_ref`), a connection agreement
(`connection.library_ref`) and contracts (`contracts[i].library_ref`). For each
pin whose Library item has a later version this returns the pinned and latest
refs and the fields that differ between the two payloads, `{key, old, new}`.
It never moves a pin: the user's click does (the editor merges the changes,
leaving a field the user edited alone, and saves under the config's revision).

The pinned payload is the project's own copy when there is one, else the
org's Library (`items.resolve`). A pin whose payload cannot be read is left
out: `bundle_pins.check_pins` already reports it.

Pure service: imports neither routers nor `solver_service` (plan gate rubric).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session as DBSession

from models.commercial import LibraryItemRef
from services.library import common
from services.library import items as I

log = logging.getLogger(__name__)

# Keys a project owns: never part of "what changed in the Library".
PROJECT_KEYS = frozenset({"id", "library_ref"})


def diff_payloads(pinned: dict, latest: dict) -> list[dict]:
    """`[{key, old, new}]` for each key whose value differs, sorted by key.
    A key one side lacks reads `None` on that side (`present_old`/`present_new`
    say which). Project-owned keys are left out."""
    out = []
    for key in sorted((pinned.keys() | latest.keys()) - PROJECT_KEYS):
        if key in pinned and key in latest and pinned[key] == latest[key]:
            continue
        out.append(
            {
                "key": key,
                "old": pinned.get(key),
                "new": latest.get(key),
                "present_old": key in pinned,
                "present_new": key in latest,
            }
        )
    return out


def _effective(kind: str, payload: dict) -> dict:
    """The payload with its model's defaults filled in, as a project's stored copy
    holds it: a Library payload leaves defaults out, a saved contract keeps them, so
    comparing the raw payload to the stored item would call an untouched defaulted
    field the user's own."""
    body = I.validate_payload(kind, payload).model_dump(mode="json")
    return {"type": payload["type"], **body} if kind == "contract" else body


def _slots(commercial: dict) -> list[tuple[dict, str, str | None]]:
    """(ref dict, slot, contract id) for every Library item pin in the config."""
    out: list[tuple[dict, str, str | None]] = []
    ref = commercial.get("import_tariff_ref")
    if isinstance(ref, dict):
        out.append((ref, "tariff", None))
    conn = commercial.get("connection")
    if isinstance(conn, dict) and isinstance(conn.get("library_ref"), dict):
        out.append((conn["library_ref"], "connection", None))
    for c in commercial.get("contracts") or []:
        if isinstance(c, dict) and isinstance(c.get("library_ref"), dict):
            out.append((c["library_ref"], "contract", str(c.get("id"))))
    return out


def _one(
    db: DBSession, org_id: UUID, raw: dict, project_dir: Path | None
) -> dict | None:
    try:
        pinned = LibraryItemRef.model_validate(raw)
    except ValueError:
        return None
    if common.is_common(pinned.kind, pinned.id):
        return None
    latest = I.latest_ref(db, org_id, pinned.kind, pinned.id)
    if latest is None or latest.version <= pinned.version:
        return None
    try:
        old = _effective(
            pinned.kind, I.resolve(db, org_id, pinned, project_dir=project_dir)
        )
        new = _effective(pinned.kind, I.resolve(db, org_id, latest))
    except Exception:  # noqa: BLE001 — a read for display must never break the page
        log.warning(
            "library update for %s %r v%s left out: its payload could not be read",
            pinned.kind,
            pinned.id,
            pinned.version,
            exc_info=True,
        )
        return None
    changes = diff_payloads(old, new)
    if not changes:
        return None
    return {
        "pinned": pinned.model_dump(mode="json"),
        "latest": latest.model_dump(mode="json"),
        "changes": changes,
    }


def available_updates(
    db: DBSession, org_id: UUID, commercial: Any, project_dir: Path | None = None
) -> list[dict]:
    """One entry per pin with a later Library version whose payload differs:
    `{slot: tariff|connection|contract, contract_id, pinned, latest, changes}`."""
    if not isinstance(commercial, dict):
        return []
    found = []
    for raw, slot, contract_id in _slots(commercial):
        entry = _one(db, org_id, raw, project_dir)
        if entry is not None:
            found.append({"slot": slot, "contract_id": contract_id, **entry})
    return found
