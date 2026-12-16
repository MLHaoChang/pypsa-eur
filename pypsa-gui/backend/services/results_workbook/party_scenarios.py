"""One party's NPV across the project's scenarios (site-commercial-ux 15, K5 slice 2).

Each scenario's figure is the `party_npv` row its own stored investment-case
report already holds (`load_ic_report`, as `gather_scenarios` reads it): nothing
is recalculated. A scenario with no figure reads as a state with a sentence,
never 0.
"""

from __future__ import annotations

import math
from typing import Any

from services.results_workbook.scenarios import Scenarios, _results_text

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
