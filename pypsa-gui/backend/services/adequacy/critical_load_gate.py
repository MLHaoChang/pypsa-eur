# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""No reliability pass on a critical load that is too small (E6-04).

A data centre made before E6-04, or one whose curtailable share leaves no room,
can keep a critical share below its IT load. The must-stay-on load every
reliability study reads is then too small, so its miss is a miss, but its pass
is not shown: the study reads "not decided" with the reason.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

FIELD = "critical_load_note"
#: What a reader of the note does next, where it stands without the study's own.
NEXT = "Correct it in the Data centre card, then run this again."


def short_note(project_dir) -> str | None:
    """Why this project's reliability pass is withheld, or None: a critical
    share that carries the IT load, or no data-centre load spec."""
    from services.adequacy.dc_backup import DcBackupError, project_spec
    from services.dc_load_inputs import critical_shortfall

    if not project_dir:
        return None
    try:
        from project_templates import eh_templates

        _tid, spec, _planning = project_spec(project_dir, eh_templates)
        return critical_shortfall(spec)
    except (DcBackupError, OSError, ValueError, TypeError, AttributeError, KeyError):
        return None  # not a data centre with a readable load spec


def open_project_note() -> str | None:
    """``short_note`` of the open project; None when none is open."""
    from services.pypsa_service import PyPSAService

    try:
        directory = PyPSAService.get_active_context().storage_dir
    except Exception:  # noqa: BLE001 - no project open, or none can be resolved
        logger.debug("no open project to read a critical load from", exc_info=True)
        return None
    return short_note(directory)


def with_next(note: str | None) -> str | None:
    """``note`` with its next step; None stays None."""
    return f"{note} {NEXT}" if note else None


def withheld(cert: dict | None, note: str | None) -> dict | None:
    """A certification payload with its pass withheld for ``note`` (a copy);
    any other verdict, or no note, comes back as it was."""
    if not note or not isinstance(cert, dict) or cert.get("verdict") != "pass":
        return cert
    return {**cert, "verdict": "inconclusive", "confident": False, FIELD: note}


def withheld_report(body: dict, note: str | None) -> dict:
    """A stored study report with its pass withheld for ``note`` (a copy)."""
    sections = body.get("sections")
    section = sections.get("certification") if isinstance(sections, dict) else None
    cert = section.get("payload") if isinstance(section, dict) else None
    held = withheld(cert, note)
    if held is cert:
        # A damaged certification beside a stored pass: the pass alone goes.
        return (
            {**body, "certified": False}
            if note and body.get("certified") is True
            else body
        )
    return {
        **body,
        "certified": False,
        "sections": {
            **sections,
            "certification": {**section, "payload": held, "note": note},
        },
    }
