# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Whether the app can mark a study stage as done on a project, read from the stage writers themselves.

A stage is done only by its record, and few stages have a writer (issue 78 of ``dc-template-study-chain``): the runners
of ``bundle_chain`` write on scenario copies, and the user's own optimisation (``run_record``), reliability study
(``study_record``) and the feedback run each write one stage on the project. Where there is none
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
OPTIMISATION, RELIABILITY_STUDY = "optimisation", "reliability_study"
LOAD_PROFILE = "load_profile"
#: The runs of the user's own that mark a stage on the project.
_OWN = (OPTIMISATION, RELIABILITY_STUDY, LOAD_PROFILE)
_IN_COPIES = "only in the copies that “Three futures” makes, on the Scenarios page (in Guided: on the Improve card)"
_NOT_YET = "not possible yet"
UNTRACKED = "Not tracked yet"
NO_ROWS = "This project has no assumption rows, so there was nothing to check."
#: The place alone, for the page's own mode; the report and the chat name both.
_WHERE = {"expert": "on the Scenarios page", "guided": "on the Improve card"}
_MARKED = {"reason": None, "note": None, "line": None}
#: The copies leave the reliability stage out where they cannot draw its diagram (``bundle_chain``).
DIAGRAM_STAGE = "ram"
_NO_DIAGRAM = (
    "not possible yet: its diagram needs one bus marked “Critical bus”, with one source"
)


#: The load profile is made from the data-centre template's own form.
LOAD_STAGE = "load"
_NO_SETUP = "not possible yet: the load profile is made from the data-centre load's set-up, and this project has none"


def writers(stage: str) -> list[str]:
    """What writes ``stage``'s record today."""
    from services.study_chain import (
        bundle_chain,
        feedback_store,
        load_record,
        run_record,
        study_record,
    )

    return (
        [OPTIMISATION] * (stage in run_record.STAGES)
        + [RELIABILITY_STUDY] * (stage == study_record.STAGE)
        + [LOAD_PROFILE] * (stage == load_record.STAGE)
        + [FEEDBACK_RUN] * (stage == feedback_store.STAGE)
        + [SCENARIO_COPY] * (stage in bundle_chain.STAGE_RUNNERS)
    )


UNREAD_NOW = "Can't be checked now"
#: A stage that reads so has nothing left to be marked.
NEEDS_NO_MARK = (R.DONE, R.NOT_APPLICABLE)
#: What is said of a stage that the site may not need, by the row's ``applies``.
APPLIES = {
    R.ABSENT: "The project has no data-centre load.",
    R.UNDECIDED: "The app can't tell whether this project has a data-centre load, so this step stays open. If it has "
    "none, there is nothing to do here.",
    R.UNREAD: "The app can't check now whether this project has a data-centre load.",
}


def shown(project_dir, rows: list[dict], diagram: bool | None = None) -> list[dict]:
    """The rows of ``chain_state`` as the page, the open items and the report show them, each with its ``marking``
    (None once done), what it ``covers``, the ``state`` to read in place of its status, or None, and its
    ``next_run``."""
    out = []
    absent = not_applicable(rows)
    for row in rows:
        if absent & set(map(R.waits_on, row.get("stale_because") or ())):
            row = {**row, "stale_because": not_waiting(row["stale_because"], absent)}
        mark = (
            None
            if row["status"] in NEEDS_NO_MARK
            else of(project_dir, row["stage"], diagram)
        )
        out.append({**row, **words(row, mark)})
    return out


def not_applicable(rows) -> set[str]:
    return {r["stage"] for r in rows if r["status"] == R.NOT_APPLICABLE}


def not_waiting(codes: list[str], absent: set[str]) -> list[str]:
    """``stale_because`` for a reader: a record made before the app could tell that a stage does not apply names it as
    open, and nothing that the user can do would close it."""
    return [
        f"upstream:{up}:{R.NOT_APPLICABLE}" if (up := R.waits_on(c)) in absent else c
        for c in codes
    ]


def words(row: dict, mark: dict | None) -> dict:
    """What every reader adds to a stage's row: its ``marking`` (``mark``), and what follows from the two."""
    return {
        "marking": mark,
        "covers": covers(row),
        "state": state(row, mark),
        "next_run": next_run(row, mark),
    }


def state(row: dict, mark: dict | None) -> str | None:
    """The words to read in place of the row's status, where the status alone would mislead; else None."""
    if row["status"] == R.NOT_APPLICABLE:
        return "Does not apply"
    if row["status"] == R.NOT_RUN and mark["where"] != HERE:
        return UNTRACKED  # the study itself may have run, on its own page
    if R.unread(row):
        return UNREAD_NOW
    if row["status"] == R.DONE and covers(row) == NO_ROWS:
        return "Done, nothing to check"
    if row["status"] == R.DONE:
        return _VERDICT.get((_verdict(row) or {}).get("state"))
    if _study_says(row):
        return "Not finished"  # the study itself has run
    return None


def _verdict(row: dict) -> dict | None:
    """The answer of a done stage on its goal: ``chain_state``'s, or the stored one of a record read by itself."""
    return row.get("verdict") or (row.get("record") or {}).get("verdict")


#: A reached goal needs no more than "Done".
_VERDICT = {"missed": "Done, goal missed", "not_decided": "Done, goal not decided"}
RUN_AGAIN = "Run the optimisation again."
STUDY_AGAIN = "Run the reliability study again."
BOTH_AGAIN = (
    "Run the optimisation if you have not since, then the reliability study again."
)


PROFILE_AGAIN = "Generate the load profile again."
SOLVE_THEN_PROFILE = "Run the optimisation, then generate the load profile again."


def next_run(row: dict, mark: dict | None) -> dict | None:
    """``{"runs", "text"}``: the user's own runs that bring an open stage forward, in order, and the sentence that asks
    for them where the stage is out of date; None where there is no such run, or the inputs come first."""
    from services.study_chain import study_record

    by, status = (mark or {}).get("by") or [], row["status"]
    if (mark or {}).get("where") != HERE or status == R.RUNNING:
        return None
    if OPTIMISATION in by and status == R.OUT_OF_DATE:
        return {"runs": [OPTIMISATION], "text": RUN_AGAIN}
    if LOAD_PROFILE in by:
        if status != R.OUT_OF_DATE:
            return {"runs": [LOAD_PROFILE], "text": None}
        waits = any(map(R.waits_on, row["stale_because"]))
        return (
            {"runs": [OPTIMISATION, LOAD_PROFILE], "text": SOLVE_THEN_PROFILE}
            if waits
            else {"runs": [LOAD_PROFILE], "text": PROFILE_AGAIN}
        )
    if RELIABILITY_STUDY not in by:
        return None
    if status != R.OUT_OF_DATE:
        asked = (row.get("attempt") or {}).get(R.NEXT_RUNS)
        return {"runs": asked or [RELIABILITY_STUDY], "text": None}
    if all(c.startswith(study_record.STUDY_ALONE) for c in row["stale_because"]):
        return {"runs": [RELIABILITY_STUDY], "text": STUDY_AGAIN}
    return {"runs": [OPTIMISATION, RELIABILITY_STUDY], "text": BOTH_AGAIN}


def _study_says(row: dict) -> str | None:
    """Why the project's reliability study has run and left its stage open, or None."""
    attempt = row.get("attempt") or {}
    return attempt.get("reason") if attempt.get(R.NEXT_RUNS) else None


#: The floor is ``ram_exchange``'s ``cover_mw``, on top of the peak, never the total.
FOR_PLANNING = (
    "For planning, the study also gives a firm floor (the spare power to hold on top of the highest load, for when "
    "machines fail) and derates (the share of each machine's power to count on). They fit the sizes of the last "
    "optimisation, and planning does not use them yet."
)


RAMP_IS_INPUT = (
    "The profile is made to keep the ramp limit of the grid connection, so that limit is an input here and not a "
    "result."
)


def covers(row: dict) -> str | None:
    """What a done stage does and does not say, for the page, the chat and the report alike; None where the stage's
    name says it. Of a reliability study that left its stage open, what is missing. A line break
    parts the study's own answer from what it gives planning. ``row`` is the stage's row of ``chain_state``."""
    if said := _study_says(row):
        return said
    if row.get("status") in (R.NOT_APPLICABLE, R.NOT_RUN) and row.get("applies"):
        return APPLIES[row["applies"]]
    if row.get("status") == R.DONE and (found := _verdict(row)):
        note = found.get("note")
        more = RAMP_IS_INPUT if row.get("stage") == LOAD_STAGE else FOR_PLANNING
        return f"{found['line']}.\n{more}{f' {note}' if note else ''}"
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


def _has_setup(project_dir) -> bool:
    from services.solver.load_smoothing_view import project_spec

    return project_spec(project_dir) is not None


def open_diagram(name: str, registry_key: str) -> bool | None:
    """``draws_diagram`` of the open project ``name``; None while it is not open or busy. It never waits."""
    from services import study_chain

    ctx = study_chain._resident(name, registry_key)
    if getattr(ctx, "network", None) is None:
        return None
    try:
        return study_chain.quiet_read(
            ctx, lambda: draws_diagram(ctx.network), wait=False
        )
    except study_chain.NetworkBusy:
        return None


def of(project_dir, stage: str, diagram: bool | None = None) -> dict:
    """``{"where", "by", "reason", "note", "line"}`` of ``stage`` on the project: the reason as a clause, the note as
    the whole statement, the line as the short sentence under the stage on a page where there is more to say than that
    the app does not track it (``lines``: by the page's mode, where it names a place); all None where the app marks it. ``diagram``: ``draws_diagram`` of the open network, None when it
    cannot be read now."""
    by = writers(stage)
    # A scenario copy holds the values it was made with; one that cannot be read is still a copy.
    held, problem = project_meta.read_key_checked(project_dir, B.OVERRIDES_KEY)
    copy = held is not None or problem
    if SCENARIO_COPY in by and copy:
        return {"where": HERE, "by": [SCENARIO_COPY], **_MARKED}
    # what is run by hand on a copy marks nothing there
    own = [] if copy else [w for w in by if w in _OWN]
    no_setup = stage == LOAD_STAGE and own and not _has_setup(project_dir)
    if own and not no_setup and not (stage == DIAGRAM_STAGE and diagram is False):
        return {"where": HERE, "by": own, **_MARKED}
    copies = SCENARIO_COPY in by and site_facts.ships_data_centre(
        template_marker.read_marker(project_dir)
    )
    more, whose = "", "This is a limit of the app, not of your inputs. "
    if stage == DIAGRAM_STAGE and diagram is False:
        copies, reason, more = False, _NO_DIAGRAM, _NO_DIAGRAM.removeprefix(_NOT_YET)
        whose = ""  # the user can mark the bus
    elif no_setup:
        copies, reason, more = False, _NO_SETUP, _NO_SETUP.removeprefix(_NOT_YET)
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
        **(
            {
                "lines": {
                    mode: f"The app tracks this step only in the copies that “Three futures” makes, {place}."
                    for mode, place in _WHERE.items()
                }
            }
            if copies
            else {}
        ),
        "line": f"The app tracks this step {_IN_COPIES}."
        if copies
        else f"The app can't track this step yet{more}."
        if more
        else None,
    }
