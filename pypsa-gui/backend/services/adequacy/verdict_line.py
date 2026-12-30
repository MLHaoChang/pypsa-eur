"""The study's verdict, in the words the Guided Results card opens with.

The workbook's About sheet carries this line so a reader of the file sees the
same verdict the Guided screen gave. It is the lead of
`frontend/src/pages/hubDesign/headline.ts`: the Guided sentence starts with it
and may continue (the top risk, the interval, what would settle it). Built from
`eh_review.review_report(...)["summary"]` alone; `tests/data/verdict_line_cases.json`
is read by this module's test and by `headline.test.ts`, so the two cannot drift.
"""

from __future__ import annotations

from typing import Any

from services.adequacy.fuel_tank import IF_LASTS

from services.adequacy.lole_verdict import finite

# `frontend/src/pages/hubDesign/verdictWords.ts`
_WORD = {
    "pass": "Reliability goal reached",
    "inconclusive": "Reliability goal not decided",
}


def _word(verdict: str) -> str:
    return _WORD.get(verdict, "Reliability goal not reached")


def _num(v: Any) -> float | None:
    return finite(v)


def _g(v: float) -> str:
    return format(v, "g")


def verdict_line(summary: dict | None) -> str | None:
    """The lead of the Guided verdict sentence, or None without a summary. What the verdict assumes about the size of
    a plant's units stands right after it, as there."""
    if not isinstance(summary, dict):
        return None
    line, undecided, units = _lead(summary), _word("inconclusive"), _units(summary)
    # A study saved before the marks were renamed still opens with "Not decided".
    for opening in (undecided, "Not decided"):
        if units and units not in line and line.startswith(opening):
            return f"{opening}{units}{line[len(opening) :]}"
    return line


def _units(summary: dict) -> str:
    said = summary.get("one_unit")
    return said if isinstance(said, str) else ""


def _lead(summary: dict) -> str:
    verdict = (
        summary.get("verdict") if isinstance(summary.get("verdict"), str) else None
    )
    lole = _num(summary.get("mc_lole_h_per_year"))
    target = _num(summary.get("target_lole_h"))
    # E4-11: a staged plan is judged on its worst period, not on the average.
    worst = summary.get("worst_stage")
    where = ""
    if isinstance(worst, dict):
        lole = _num(worst.get("lole_h_per_year"))
        where = f" in the {worst.get('period')} period"
    units = _units(summary)
    # Supply without failure data, or data on a range: the study's own sentence says what the verdict rests on.
    missing = summary.get("no_failure_data")
    if summary.get("no_failure_data_holds") is True and isinstance(missing, str):
        return missing
    ranged = summary.get("assumed_ranges")
    if isinstance(ranged, dict) and ranged.get("text"):
        goal = "" if target is None else f", for a goal of {_g(target)} h a year"
        return f"{ranged['text']} Shortfall: {ranged.get('figure')}{goal}{units}."
    if verdict == "fail" and lole is not None and target is not None:
        return f"{_word('fail')}{units}: about {lole:.1f} h/yr of shortfall{where} vs a {_g(target)} h/yr goal"
    if verdict == "inconclusive" and target is not None:
        return _word("inconclusive")
    if verdict == "pass" and lole is not None and target is not None:
        fuel = f", {IF_LASTS}" if summary.get("fuel_assumed") else ""
        if lole < 0.05:
            return f"{_word('pass')}{units}: no shortfall expected{' in any period' if where else ''}, under the {_g(target)} h/yr goal{fuel}."
        if where:
            return (
                f"{_word('pass')}{units}: the goal of {_g(target)} h/yr is met in every period{fuel}. "
                f"The highest shortfall is about {lole:.1f} h/yr,{where}."
            )
        return f"{_word('pass')}{units}: about {lole:.1f} h/yr of shortfall, under the {_g(target)} h/yr goal{fuel}."
    if lole is not None and target is None:
        if lole < 0.05:
            return "No reliability goal set: the study expects no shortfall. Set a goal to get a verdict."
        return f"No reliability goal set: the study reports {lole:.1f} h/yr of shortfall{f'{where}, the highest' if where else ''}. Set a goal to get a verdict."
    if lole is None and target is None:
        return "No reliability goal set for this site, so the study gave no verdict"
    return "Reliability goal not decided"
