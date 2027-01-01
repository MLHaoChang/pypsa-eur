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


def stored_note(cert: dict) -> str:
    """The note of a stored certification; "" when it holds none or no text. A
    study travels with an imported project, so the field can hold anything."""
    from services.adequacy.eh_review import _stored_text

    return _stored_text(cert.get(FIELD), 1000)


def _stages(judged: dict, undecided: str) -> dict:
    """What changes in a staged plan's periods (E4-11): none of them passes."""

    def held(stage):
        if isinstance(stage, dict) and stage.get("verdict") == "pass":
            return {**stage, "verdict": undecided}
        return stage

    out = {}
    rows, worst = judged.get("stages"), judged.get("worst_stage")
    if isinstance(rows, list) and any(held(s) is not s for s in rows):
        out["stages"] = [held(s) for s in rows]
    if held(worst) is not worst:
        out["worst_stage"] = held(worst)
    return out


def _ranges(said):
    """What assumed failure data says of a pass that is withheld: both cases,
    and no verdict. A stored block that cannot be read says nothing."""
    from services.adequacy.range_certificate import undecided

    try:
        return undecided(said)
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
        return None


def withheld(cert: dict | None, note: str | None) -> dict | None:
    """A certification payload with its pass withheld for ``note`` (a copy), in
    each period of a staged plan too; a miss, or no note, comes back as it was."""
    if not note or not isinstance(cert, dict):
        return cert
    changed = _stages(cert, "inconclusive")
    if cert.get("verdict") == "pass":
        changed |= {"verdict": "inconclusive", "confident": False, FIELD: note}
        if cert.get("assumed_ranges"):
            changed["assumed_ranges"] = _ranges(cert["assumed_ranges"])
        if str(cert.get("feeds_note") or "").startswith("The goal is met"):
            changed["feeds_note"] = None  # said beside a pass (`feeds_note`)
    return {**cert, **changed} if changed else cert


def held_back(goal: dict, why: str | None) -> dict:
    """``goal`` by the rule of `withheld_goal`, for ``why`` that already names its next step: also for a verdict that a
    plan brings with it (drawn until decided), which no `lole_verdict` call sees."""
    if not why or not goal:
        return goal
    goal = {**goal, **_stages(goal, "not_confident")}
    if goal["verdict"] == "pass" or goal.get("settle_draws") is not None:
        goal |= {
            "verdict": "not_confident",
            "confident": False,
            "settle_draws": None,
            "settle_reason": why,
            "withheld": why,
        }
    return goal


def withheld_goal(goal: dict | None, said: dict | None, note: str | None):
    """``(goal, said)`` of the reliability check by the same rule: a pass, or a
    verdict more draws would settle, is not confident for ``note``. ``said``:
    what its assumed failure data says."""
    if not note or not goal:
        return goal, said
    reached = goal["verdict"] == "pass"
    goal = held_back(goal, with_next(note))
    return goal, _ranges(said) if reached and said else said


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
