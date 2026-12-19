"""One party's NPV across the project's scenarios (site-commercial-ux 15, K5 slice 2).

Each scenario's figure is the `party_npv` row its own stored investment-case
report already holds (`load_ic_report`, as `gather_scenarios` reads it): nothing
is recalculated. A scenario with no figure reads as a state with a sentence,
never 0.
"""

from __future__ import annotations

import math
from typing import Any

from services.results_workbook.scenarios import Run, Scenarios, _results_text

# How a scenario row reads: `figure` carries `npv`; the rest carry `message`.
STATES = (
    "figure",
    "not_established",
    "not_run",
    "out_of_date",
    "not_comparable",
    "no_report",
    "party_missing",
)

_NO_REPORT = "it has no investment case yet"
_PARTY_MISSING = "it does not have this party"
_NOT_RUN = "Not run yet."
# `reason` codes of a party's NPV that is not established, as the end of a sentence
# (the Results table's words: `partyReasonWords` in PartyNpv.tsx).
_NO_REASON_WORDS = "the case does not say why"
_REASONS = {
    "party_has_no_lines": "no money flows to or from it",
    "party_lines_outside_owner_case": "it has cash outside the owner's case",
    "party_amount_unknown": "a year of its cash is not established",
    "counterfactual_not_established": "the owner's counterfactual is not established",
    "wacc_nominal_missing": "the WACC is not set",
    "party_npv_not_established": "its cash cannot be discounted at the WACC",
}
_OUT_OF_DATE = "its inputs changed since its investment case was run"


def _party_row(report: Any, party: str) -> dict | None:
    sections = report.model_dump(mode="json").get("sections") or {}
    payload = ((sections.get("participants") or {}).get("payload")) or {}
    for row in payload.get("party_npv") or []:
        if (
            isinstance(row, dict)
            and str(row.get("participant", "")).strip().casefold()
            == party.strip().casefold()
        ):
            return row
    return None


_BRANCHED_UNSOLVED = "it is not solved"
_BRANCHED_NO_CASE = "its investment case has not been run"
_BRANCHED_UNREADABLE = "its saved project could not be read"


def gather_branched(
    base_project_id: str,
    *,
    result_df_for,
    ic_key,
    solved_settings_for=None,
    dispatch_ready=None,
) -> tuple[list[Run], list[dict], int]:
    """The scenarios branched from the base (`POST /projects/{base}/scenarios`) that hold a stored
    case report: `(runs, omitted, not_read)`. A branched design differs from the base by intent, so
    none of the sensitivity comparison's likeness checks apply; its own figure is read from its own
    report. A stale one with a stored report is a run (the row reads out of date). One with no stored
    case, or whose saved project cannot be read, is not a run: it is named in `omitted` with why, and
    one bad branch never fails the others. At most `MAX_CASES` branches are read; `not_read` counts the
    rest. Only the base not being a saved project raises (a 404 from `sc._resolve`)."""
    import logging

    from fastapi import HTTPException

    from harness import sensitivity_comparison as sc
    from harness.experiment_execution import is_case_project_name
    from services import chat_tools, project_registry, workflow_tools as wt
    from services.finance.report import load_ic_report
    from services.results_workbook.scenarios import _fill

    log = logging.getLogger(__name__)

    def unread(child) -> dict:
        return {
            "name": child.name,
            "project_id": str(child.id),
            "why": _BRANCHED_UNREADABLE,
            "message": f"Not shown: {_BRANCHED_UNREADABLE}.",
        }

    candidates: list = []
    omitted: list[dict] = []
    with chat_tools._acting() as (
        db,
        user,
    ):  # the DB session ends before any context is loaded
        base = sc._resolve(db, user, base_project_id)
        for child in sorted(
            project_registry.direct_children(db, base), key=lambda c: c.name.lower()
        ):
            if is_case_project_name(child.name):
                continue  # an experiment case, listed by the workbook's experiment gather
            try:  # access first: nothing of a child the user cannot open is read
                child = project_registry.resolve_project(db, user, str(child.id))
            except HTTPException:
                continue
            try:
                spec = wt._read_json(
                    project_registry.project_dir(child) / wt.SENSITIVITY_CASE_FILE
                )
            except Exception as exc:  # noqa: BLE001 -- one bad file never fails the others
                log.warning(
                    "party scenarios: %s's case file unreadable: %s",
                    child.id,
                    exc,
                    exc_info=True,
                )
                omitted.append(unread(child))
                continue
            if spec:
                continue  # a sensitivity run: the workbook's own gather lists it
            candidates.append(child)
    not_read = max(0, len(candidates) - sc.MAX_CASES)
    runs: list[Run] = []
    for child in candidates[: sc.MAX_CASES]:
        try:
            read = sc._read(child)
            reasons = []
            if not read["summary"].get("has_solve"):
                reasons.append("case_unsolved")
            elif not read["fresh"]:
                reasons.append("case_stale")
            run = Run(name=child.name, project_id=str(child.id), reasons=reasons)
            _fill(
                run,
                read,
                result_df_for=result_df_for,
                ic_key=ic_key,
                solved_settings_for=solved_settings_for,
                dispatch_ready=dispatch_ready,
            )
            if "case_unsolved" in run.reasons:
                why = _BRANCHED_UNSOLVED
            elif "case_stale" in run.reasons:
                # `_fill` does not read the report of a stale run: a stored case is what lists it.
                why = (
                    None
                    if load_ic_report(read["ctx"].solver_state) is not None
                    else _BRANCHED_NO_CASE
                )
            elif run.ic_report is None:
                why = _BRANCHED_NO_CASE
            else:
                why = None
        except Exception as exc:  # noqa: BLE001 -- one bad branch never fails the others
            log.warning(
                "party scenarios: %s could not be read: %s",
                child.id,
                exc,
                exc_info=True,
            )
            omitted.append(unread(child))
            continue
        if why is None:
            runs.append(run)
        else:
            omitted.append(
                {
                    "name": child.name,
                    "project_id": str(child.id),
                    "why": why,
                    "message": f"Not shown: {why}.",
                }
            )
    return runs, omitted, not_read


def party_scenario_rows(scen: Scenarios | None, party: str) -> list[dict]:
    """One row per scenario of `scen`: name, project id, state and its figure or sentence.
    Party names are matched case-insensitively, as `_party_npv` matches them; when two
    `party_npv` rows match, the first is read."""
    out = []
    for run in scen.runs if scen else []:
        row: dict = {
            "name": run.name,
            "project_id": run.project_id,
            "state": "figure",
            "npv": None,
            "reason": None,
            "message": None,
        }
        if "case_unsolved" in run.reasons:
            row.update(state="not_run", message=_NOT_RUN)
        elif "case_stale" in run.reasons:
            row.update(state="out_of_date", message=_results_text(run))
        elif run.reasons:
            # The workbook's own sentence: it also words the experiment cases' reasons.
            row.update(state="not_comparable", message=_results_text(run))
        elif run.ic_report is None:
            row.update(state="no_report", message=_NO_REPORT)
        elif (run.case_state or {}).get("stale"):
            row.update(state="out_of_date", message=_OUT_OF_DATE)
        else:
            found = _party_row(run.ic_report, party)
            if found is None:
                row.update(state="party_missing", message=_PARTY_MISSING)
            elif isinstance(found.get("npv"), (int, float)) and math.isfinite(
                found["npv"]
            ):
                row["npv"] = float(found["npv"])
            else:
                reason = found.get("reason") or "party_npv_not_established"
                why = _REASONS.get(reason) or _NO_REASON_WORDS
                row.update(
                    state="not_established",
                    reason=reason,
                    message=f"Not established: {why}.",
                )
        out.append(row)
    return out
