# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Whether the app can mark a study stage as done on a project, read from the stage writers themselves.

A stage is done only by its record, and few stages have a writer (issue 78 of ``dc-template-study-chain``): the runners
of ``bundle_chain`` write on scenario copies, and the user's own optimisation (``run_record``) and the feedback run
each write one stage on the project. Where there is none
the limit is the app's and not the user's, so the gate and the chain say it in words.

A page starts the scenario copies ("Three futures") for the templates that ship a data-centre load only, and none starts
the feedback run. So a reason names the copies there, and nothing that the user cannot find elsewhere.
"""

from __future__ import annotations

import logging

from services import project_meta, site_facts, template_marker
from services.study_chain import bundle as B
from services.study_chain import record as R

logger = logging.getLogger(__name__)

#: The app marks the stage on this project; only in the copies that a page makes from it; or not at all yet.
HERE, ELSEWHERE, NOT_YET = "here", "elsewhere", "not_yet"
FEEDBACK_RUN, SCENARIO_COPY = "feedback_run", "scenario_copy"
OPTIMISATION = "optimisation"
_IN_COPIES = "only in the copies that “Three futures” makes, on the Scenarios page (in Guided: on the Improve card)"
_NOT_YET = "not possible yet"
UNTRACKED = "Not tracked yet"
NO_ROWS = "This project has no assumption rows, so there was nothing to check."
_MARKED = {"reason": None, "note": None, "line": None}
#: The copies leave the reliability stage out where they cannot draw its diagram (``bundle_chain``).
DIAGRAM_STAGE = "ram"
_NO_DIAGRAM = (
    "not possible yet: its diagram needs one bus marked “Critical bus”, with one source"
)


def writers(stage: str) -> list[str]:
    """What writes ``stage``'s record today."""
    from services.study_chain import bundle_chain, feedback_store, run_record

    return (
        [OPTIMISATION] * (stage in run_record.STAGES)
        + [FEEDBACK_RUN] * (stage == feedback_store.STAGE)
        + [SCENARIO_COPY] * (stage in bundle_chain.STAGE_RUNNERS)
    )


def shown(project_dir, rows: list[dict], diagram: bool | None = None) -> list[dict]:
    """The rows of ``chain_state`` as the page, the open items and the report show them, each with its ``marking``
    (None once done), what it ``covers`` and the ``state`` to read in place of its status, or None."""
    out = []
    for row in rows:
        mark = (
            None if row["status"] == R.DONE else of(project_dir, row["stage"], diagram)
        )
        out.append(
            {**row, "covers": covers(row), "marking": mark, "state": state(row, mark)}
        )
    return out


def state(row: dict, mark: dict | None) -> str | None:
    """The words to read in place of the row's status, where the status alone would mislead; else None."""
    if row["status"] == R.NOT_RUN and mark["where"] != HERE:
        return UNTRACKED  # the study itself may have run, on its own page
    if row["status"] == R.DONE and covers(row) == NO_ROWS:
        return "Done, nothing to check"
    return None


RUN_AGAIN = "Run the optimisation again."


def needs_optimisation(row: dict) -> bool:
    """Whether the stage is out of date and only the user's own optimisation brings it up to date. ``row`` is one of
    ``shown``'s."""
    by = (row.get("marking") or {}).get("by") or []
    return row.get("status") == R.OUT_OF_DATE and OPTIMISATION in by


def covers(row: dict) -> str | None:
    """What a done stage does and does not say, for the page, the chat and the report alike; None where the stage's
    name says it. ``row`` is the stage's row of ``chain_state``."""
    if row.get("stage") != "inputs" or row.get("status") != R.DONE:
        return None
    if not ((row.get("record") or {}).get("inputs") or {}).get("ledger"):
        return NO_ROWS
    return "Covers the assumption rows the last optimisation used, not later changes to the network."


def draws_diagram(n) -> bool:
    """Whether the copies can draw the reliability diagram of the network. They cannot for a damaged one either, and it
    is no reason to refuse the chain's read."""
    from services.adequacy.rbd import template_rbd

    try:
        template_rbd(n)
    except ValueError:
        return False
    except Exception as exc:  # noqa: BLE001 - e.g. a link to a bus that is not there
        # one line without a traceback: the Guided pages poll this read
        logger.warning(
            "the reliability diagram cannot be checked: %s", type(exc).__name__
        )
        return False
    return True


def of(project_dir, stage: str, diagram: bool | None = None) -> dict:
    """``{"where", "by", "reason", "note", "line"}`` of ``stage`` on the project: the reason as a clause, the note as
    the whole statement, the line as the short sentence under the stage on a page where there is more to say than that the
    app does not track it; all None where the app marks it. ``diagram``: ``draws_diagram`` of the open network, None when it
    cannot be read now."""
    by = writers(stage)
    # A scenario copy holds the values it was made with; one that cannot be read is still a copy.
    held, problem = project_meta.read_key_checked(project_dir, B.OVERRIDES_KEY)
    if SCENARIO_COPY in by and (held is not None or problem):
        return {"where": HERE, "by": [SCENARIO_COPY], **_MARKED}
    if OPTIMISATION in by:
        return {"where": HERE, "by": [OPTIMISATION], **_MARKED}
    copies = SCENARIO_COPY in by and site_facts.ships_data_centre(
        template_marker.read_marker(project_dir)
    )
    more, whose = "", "This is a limit of the app, not of your inputs. "
    if copies and stage == DIAGRAM_STAGE and diagram is False:
        copies, reason, more = False, _NO_DIAGRAM, _NO_DIAGRAM.removeprefix(_NOT_YET)
        whose = ""  # the user can mark the bus
    elif copies:
        reason, more = _IN_COPIES, f", {_IN_COPIES}"
    else:
        reason = _NOT_YET
    return {
        "where": ELSEWHERE if copies else NOT_YET,
        "by": by,
        "reason": reason,
        "note": f"The stage “{R.STAGE_LABELS[stage]}” can't be finished on this project yet{more}. "
        f"{whose}Until then the report lists the stage as not done.",
        "line": f"The app tracks this step {_IN_COPIES}."
        if copies
        else f"The app can't track this step yet{more}."
        if more
        else None,
    }
