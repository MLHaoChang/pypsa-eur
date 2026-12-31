"""How a plan with process units was made and checked, in words (E1-30, part 2): the study report's sentence, and
the same one for the user's own solve.

Five states, never mixed: ``real_starts`` (planned with real starts and stops, so there is nothing to check),
``passed``, ``flagged``, ``not_verified``, and none without a process unit. A plan whose check did not run, or ran
only in part, is ``not_verified``, never ``passed``."""

from __future__ import annotations

import math

from services.solver import process_uc, real_starts

REAL = "real_starts"
PASSED = "passed"
FLAGGED = "flagged"
NOT_VERIFIED = "not_verified"

_WHY = {
    "time_limit": "no plan with real starts was found within the time limit",
    "infeasible": "no plan with real starts exists for this site",
}


def summary(n, check: dict | None) -> dict | None:
    """``{"state", "gap", "gap_eur", "text"}`` of the plan solved on ``n``, or None without a process unit.
    ``check`` is the start and stop check of that solve (`process_uc.binary_check`)."""
    if not len(process_uc.process_committable(n)):
        return None
    rec = real_starts.plan_record(n)
    if rec.get("process_uc_mode") == "binary" and not rec.get(
        "linearized_unit_commitment"
    ):
        gap, eur = rec.get("reached_gap"), real_starts.gap_eur(n)
        return {"state": REAL, "gap": gap, "gap_eur": eur, "text": _real(rec, gap, eur)}
    state, words = _checked(n, check)
    if rec.get("plan_why") == "infeasible" and state != FLAGGED:
        words = []  # no plan with real starts exists: that is the check's answer
    return {
        "state": state,
        "gap": None,
        "gap_eur": None,
        "text": " ".join([_relaxed(n, rec), *words]),
    }


def warns(plan: dict) -> bool:
    """Whether a reader must know it before using the plan: made without real starts, or far or unknown from the
    best one."""
    gap = plan["gap"]
    return plan["state"] != REAL or gap is None or gap > real_starts.COMPARE_ABOVE


def _real(rec: dict, gap: float | None, eur: float | None) -> str:
    text = "Process units are planned with real starts and stops."
    if gap is None or eur is None:
        text += " How far this plan is from the best one is not known."
    elif gap > 1e-6:
        text += f" The plan costs at most {_pct(gap)} ({_eur(eur)}) more than the best possible one."
    if rec.get("plan_method") == real_starts.RELAXED_SIZES:
        text += (
            " Its first sizes come from a plan without them, because that search was stopped before it "
            "found a better one."
        )
    if rec.get("plan_method") == real_starts.RELAXED_SIZES or (
        gap is not None and gap > real_starts.COMPARE_ABOVE
    ):
        text += f" {real_starts.BETTER_PLAN}"
    return text


def _relaxed(n, rec: dict) -> str:
    why = _WHY.get(str(rec.get("plan_why")))
    if why is None and rec.get("plan_why") is not None:
        why = "no plan with real starts was found"
    whole_year = why is None and process_uc.is_year_base(n)
    because = (
        ", because it covers every hour of a year"
        if whole_year
        else f", because {why}"
        if why
        else ""
    )
    text = f"This plan lets process units run below their minimum load{because}."
    if rec.get("plan_why") == "infeasible":
        text += " So the site can't be run as planned. Check the minimum loads and the demand for the product."
    elif why:
        text += " How much more real starts would cost is not known."
        if rec.get("plan_why") == "time_limit":
            text += f" {real_starts.BETTER_PLAN}"
    if rec.get("process_uc_mode") == "plain":
        text += " Their starts and stops were looked at in sample weeks only."
    return text


_NOT_CHECKED = "It was not checked against real starts and stops."


def _checked(n, check: dict | None) -> tuple[str, list[str]]:
    """The check is stored with the project, so anything can stand in it: what can't be read counts as not checked."""
    try:
        state, words = _read_check(check)
        " ".join(
            words
        ).encode()  # half a surrogate pair can't be written into an answer
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return NOT_VERIFIED, [_NOT_CHECKED]
    return state, words


def _number(value) -> float | None:
    """A stored number, None where none is given; `ValueError` for anything else."""
    from services.adequacy.lole_verdict import finite

    if value is None:
        return None
    got = finite(value)
    if got is None:
        raise ValueError("no finite number")
    return got


def _read_check(check: dict | None) -> tuple[str, list[str]]:
    status = (check or {}).get("status")
    rows = (check or {}).get("periods") or []
    flagged = [r for r in rows if r.get("flagged")]
    if status == "ok" and rows and not flagged and check.get("flagged") is False:
        return PASSED, ["The check of real starts and stops found no large difference."]
    if not flagged:
        return NOT_VERIFIED, [_NOT_CHECKED]
    words = []
    for r in flagged:
        parts = []
        if (delta := _number(r.get("delta"))) is not None and delta > 0:
            parts.append(_eur(delta))
        for bus, e in sorted((r.get("extra_shortfall") or {}).items()):
            if e.get("above_tolerance"):
                t = _number(e.get("t"))
                parts.append(
                    f"{t:,.0f} t less product"
                    if t is not None
                    else f"{_number(e['value']):,.0f} {e['unit']} less from {bus}"
                )
        where = f"In {r['period']}" if r.get("period") is not None else "In this plan"
        words.append(
            f"{where}, real starts and stops add {' and '.join(parts) or 'cost'} in the checked window "
            "(counted for all the hours it stands for, discounted). The cost of the plan leaves this out."
        )
    if status != "ok" or any(r.get("status") != "ok" for r in rows):
        words.append("Other periods could not be checked.")
    return FLAGGED, words


#: Beside the tables of a study whose main plan was made without real starts.
UNCHECKED_TABLES = (
    "The costs of the study's comparisons (frontier, levers, redundancy, contingency planning) come from "
    "plans made the same way, which were not checked."
)


def report_notes(plan: dict | None, compared: bool) -> list[str]:
    """The sentences for a study report, first in its notes: only what a reader should be careful with, so none for a
    plan with real starts (its text stands in the report's ``process_plan``)."""
    if plan is None or plan["state"] == REAL:
        return []
    return [plan["text"], *([UNCHECKED_TABLES] if compared else [])]


def _pct(x: float) -> str:
    return f"{x * 100:.2g} %"


def _eur(x: float) -> str:
    if not math.isfinite(x):
        return "an unknown amount"
    return f"{x / 1e6:,.2f} million EUR" if abs(x) >= 1e6 else f"{x:,.0f} EUR"
