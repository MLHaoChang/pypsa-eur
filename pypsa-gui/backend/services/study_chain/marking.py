# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Whether the app can mark a study stage as done on a project, read from the stage writers themselves.

A stage is done only by its record, and few stages have a writer (issue 78 of ``dc-template-study-chain``): the runners
of ``bundle_chain`` write on scenario copies, and the feedback run writes one stage on the project. Where there is none
the limit is the app's and not the user's, so the gate and the chain say it in words.
"""

from __future__ import annotations

from services import project_meta
from services.study_chain import bundle as B
from services.study_chain import record as R

#: The app marks the stage on this project; only by the run ``by`` names; or not at all yet.
HERE, ELSEWHERE, NOT_YET = "here", "elsewhere", "not_yet"
FEEDBACK_RUN, SCENARIO_COPY = "feedback_run", "scenario_copy"
_WHERE = {FEEDBACK_RUN: "by the feedback run", SCENARIO_COPY: "in a scenario copy"}


def writers(stage: str) -> list[str]:
    """What writes ``stage``'s record today."""
    from services.study_chain import bundle_chain, feedback_store

    return [FEEDBACK_RUN] * (stage == feedback_store.STAGE) + [SCENARIO_COPY] * (
        stage in bundle_chain.STAGE_RUNNERS
    )


def of(project_dir, stage: str) -> dict:
    """``{"where", "by", "reason", "note"}`` of ``stage`` on the project: the reason as a clause, the note as the
    whole statement; both None where the app marks it."""
    by = writers(stage)
    # A scenario copy holds the values it was made with; one that cannot be read is still a copy.
    held, problem = project_meta.read_key_checked(project_dir, B.OVERRIDES_KEY)
    if SCENARIO_COPY in by and (held is not None or problem):
        return {"where": HERE, "by": by, "reason": None, "note": None}
    reason = (
        f"the app marks it as done only {' or '.join(_WHERE[w] for w in by)}"
        if by
        else "the app can't mark it as done yet"
    )
    return {
        "where": ELSEWHERE if by else NOT_YET,
        "by": by,
        "reason": reason,
        "note": f"The stage “{R.STAGE_LABELS[stage]}” can't be finished on this project yet: {reason}. "
        "This is a limit of the app, not of your inputs. Until then the report lists the stage as not done.",
    }
