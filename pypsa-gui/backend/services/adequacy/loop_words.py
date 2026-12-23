# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""What a finished search of the two reliability loops says about the values it
tried. Both loops look for the loosest standard whose plan meets the goal, so
they say the same things about a cap and about a margin; `Lever` holds the
words that differ. Every sentence is decided from the record's fields."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from services.adequacy.coupling import MAX_LOOP_SOLVES, SEARCH_TOLERANCE, unfinished
from services.adequacy.lever_text import format_lever_value
from services.adequacy.private_study import FINAL_WITHHELD


def percent(m: float) -> str:
    """A margin in words; the smallest one the search tries is not "0.0%"."""
    return f"{m:.2%}" if 0 < m < 5e-4 else f"{m:.1%}"


def cap_text(e: float) -> str:
    """A cap as the study's table shows it (``compact`` in LoopPanel.tsx): two
    decimals from 1 up, two significant figures below. The exact value
    (``format_lever_value``) is only for a sentence that tells the user what
    to set."""
    d = Decimal(e)
    step = Decimal("0.01") if e >= 1 else Decimal(1).scaleb(d.adjusted() - 1)
    text = format(d.quantize(step, ROUND_HALF_UP), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


@dataclass(frozen=True)
class Lever:
    noun: str  # "margin"
    named: str  # "reserve margin"
    key: str  # the row's field
    value: Callable[[float], str]
    looser: str  # the word for a weaker standard: "lower"
    loosest: str  # "lowest"
    tightest: str  # "largest"
    #: How many times stricter `a` is than `b`.
    ratio: Callable[[float, float], float]

    def strictness(self, row) -> float:
        return self.ratio(row[self.key], 1.0)


MARGIN = Lever(
    "margin",
    "reserve margin",
    "lever_value",
    percent,
    "lower",
    "lowest",
    "largest",
    lambda a, b: (1.0 + a) / (1.0 + b),
)
CAP = Lever(
    "cap",
    "energy cap",
    "eps_permyriad",
    lambda e: f"{cap_text(e)}‱",
    "looser",
    "loosest",
    "tightest",
    lambda a, b: b / a,
)


def hours(value: float, basis: str) -> str:
    """Expected shortfall in the study's own basis, as its table shows it: hours
    per year only when the horizon is a year (`metrics.resolve_time_basis`)."""
    return f"{value:.3g} {'h/yr' if basis == 'hours_per_year' else 'h'}"


def _sampled(rows) -> list[dict]:
    return [r for r in rows or [] if r.get("mc")]


def _undecided(row, target: float) -> bool:
    return row["mc"]["lole_ci"][0] <= target


def _unset(lever: Lever, value: float) -> bool:
    """No standard at all: a cap that allows all of the demand to be shed, or
    a margin of 0."""
    return value >= 10_000.0 if lever is CAP else value <= 0.0


def _apart(lever: Lever, a: float, b: float) -> tuple[str, str]:
    """Two values in words, exact when the table's digits make them one."""
    said = lever.value(a), lever.value(b)
    if lever is CAP and said[0] == said[1]:
        return f"{format_lever_value(a)}‱", f"{format_lever_value(b)}‱"
    return said


def _at(lever: Lever, value: float) -> str:
    if _unset(lever, value):
        return f"without a {lever.noun}"
    return f"at a {lever.noun} of {lever.value(value)}"


def _range(row, basis) -> str:
    low, high = row["mc"]["lole_ci"]
    return f"{hours(low, basis).split()[0]} to {hours(high, basis)}"


def answer_copy(lever: Lever, final, rows) -> str:
    """That the answer is the loosest value tried, or nothing when a looser one
    met the goal too (a dearer plan)."""
    passed = [r for r in _sampled(rows) if r["mc"]["goal"]["verdict"] == "pass"]
    if any(lever.strictness(r) < lever.strictness(final) for r in passed):
        return ""
    return f", the {lever.loosest} {lever.noun} tried that meets the goal"


def next_looser_copy(lever: Lever, bracket, rows, target: float, basis) -> str:
    """What the next looser value turned out to be, for a met verdict, and the
    values left between the two."""
    b = bracket or {}
    tight, loose = b.get("tight"), b.get("loose")
    if tight is None:
        return ""
    if loose is None:
        return f" {lever.noun.capitalize()}s {lever.looser} than {lever.value(tight)} were not tried."
    if b["loose_outcome"] == "miss":
        row = max(
            (
                r
                for r in _sampled(rows)
                if r["mc"]["goal"]["verdict"] != "pass"
                and lever.ratio(tight, r[lever.key]) > 1.0
            ),
            key=lever.strictness,
        )
        value = row[lever.key]
        lead = (
            f" The plan without a {lever.noun} "
            if _unset(lever, value)
            else f" The next {lever.looser} {lever.noun} tried, {_apart(lever, tight, value)[1]}, "
        )
        text = lead + (
            f"is not decided ({_range(row, basis)})."
            if _undecided(row, target)
            else f"misses the goal ({hours(row['mc']['lole_hours'], basis)})."
        )
    else:
        text = (
            f" The next {lever.looser} {lever.noun}, {_apart(lever, tight, loose)[1]}, gave no result, "
            f"so a {lever.looser} {lever.noun} may also meet the goal."
        )
    if lever.ratio(tight, loose) > 1.0 + SEARCH_TOLERANCE:
        text += between_copy(lever, tight, loose)
    return text


def between_copy(lever: Lever, tight: float, loose: float) -> str:
    low, high = sorted((tight, loose))
    if _unset(lever, high):
        return f" {lever.noun.capitalize()}s {lever.looser} than {lever.value(low)} were not all tried."
    low, high = _apart(lever, low, high)
    return f" {lever.noun.capitalize()}s between {low} and {high} were not all tried."


def untried_copy(lever: Lever, bracket) -> str:
    """The range a spent budget left open."""
    b = bracket or {}
    tight, loose = b.get("tight"), b.get("loose")
    if tight is not None and loose is not None:
        return between_copy(lever, tight, loose)
    if loose is None and tight is None:
        return ""
    stricter = {"lower": "higher", "looser": "tighter"}[lever.looser]
    word, value = (stricter, loose) if tight is None else (lever.looser, tight)
    if _unset(lever, value):
        return f" Not all {lever.noun}s were tried."
    return f" {lever.noun.capitalize()}s {word} than {lever.value(value)} were not all tried."


def proof_copy(lever: Lever, proof, bracket, rows, basis, *, own) -> str:
    """What an ``unreachable`` verdict rests on: the values solved. ``own`` is
    the value the user set, or None."""
    if proof == "none_feasible":
        if own is not None:
            where = f"at your own {lever.named}, {lever.value(own)}"
        elif lever is CAP:
            where = "without an energy cap"
        else:  # a margin of 0 is no constraint to solve
            where = (
                f"at a {lever.named} of {lever.value(rows[0][lever.key])}, the "
                "smallest this search tries"
            )
        return (
            f"No feasible plan exists even {where}. The reliability goal is not what "
            "stops it. Run a plain solve to see which constraint cannot hold."
        )
    if proof == "bracket_closed":
        loose, tight = _apart(lever, bracket["loose"], bracket["tight"])
        at = "Without a" if _unset(lever, bracket["loose"]) else "At a"
        of = "" if _unset(lever, bracket["loose"]) else f" of {loose}"
        return (
            f"{at} {lever.noun}{of} the plan misses the goal, "
            f"and at {tight} no feasible plan exists. No "
            f"{lever.noun} between them is left to try. "
        )
    if proof != "tightest_missed":
        return ""
    row = max(_sampled(rows), key=lever.strictness)
    text = (
        f"The {lever.tightest} {lever.noun} this search allows, {lever.value(row[lever.key])}, "
        f"was solved and misses the goal: its plan has an expected shortfall of "
        f"{hours(row['mc']['lole_hours'], basis)}. "
    )
    lost = [lever.value(r[lever.key]) for r in unfinished(rows)]
    if lost:
        text += f"The solve{'s' if len(lost) > 1 else ''} at {', '.join(lost)} did not finish. "
    return text


def budget_copy(lever: Lever, max_solves: int, bracket) -> str:
    """The end of a search that ran out of solves."""
    text = (
        f"The solve budget ({max_solves}) was spent without verifying a plan that "
        "meets the target. Nothing here says the target is unreachable, only that "
        "this search did not reach it." + untried_copy(lever, bracket)
    )
    if max_solves < MAX_LOOP_SOLVES:
        text += f" A run may take up to {MAX_LOOP_SOLVES} solves."
    return text


def undecided_copy(lever: Lever, rows, target: float, basis) -> str:
    """The end of a search with a miss that the draws do not settle: the one
    closest to the goal."""
    row = min(
        (r for r in _sampled(rows) if _undecided(r, target)),
        key=lambda r: (r["mc"]["lole_hours"], lever.strictness(r)),
    )
    return (
        f"No plan was found that meets the goal, but the plan {_at(lever, row[lever.key])} is not "
        f"decided: its expected shortfall is {hours(row['mc']['lole_hours'], basis)}, over the "
        f"goal of {hours(target, basis)}, but its range ({_range(row, basis)}) reaches the "
        "goal. More draws can decide it; more solves can't."
    )


NOT_CHECKED = " The plan was not checked for a cheaper one."


def own_setting_copy(
    lever: Lever,
    final,
    target: float,
    basis,
    *,
    own,
    restore: str,
    word,
    base_restored: bool,
    other_standard: bool = False,
) -> str:
    """The user's own setting is the answer: a value they set, or none.
    ``other_standard``: the other loop's standard is set, so the plan carries
    one that may be stricter than the goal needs."""
    shortfall = (
        f"meets the goal of {hours(target, basis)} (expected shortfall "
        f"{hours(final['mc']['lole_hours'], basis)})."
    )
    if own is None:
        text = (
            f"No {lever.named} is needed: the plan without one already {shortfall} "
            "Your settings are unchanged."
        )
        if other_standard:
            text += NOT_CHECKED
    else:
        text = (
            f"Your own {lever.named}, {lever.value(own)}, already {shortfall} "
            f"Your {lever.noun} of {lever.value(own)} stays in the settings.{NOT_CHECKED}"
        )
    if restore != "final":
        return text + " The study ran on a copy, so your network is unchanged."
    if own is not None:  # without one, "unchanged" is said above
        text += " No setting was changed."
    if word == FINAL_WITHHELD:
        return (
            text + " Your network was edited during the run, so it was not re-solved."
        )
    if not base_restored:
        return text + (
            " The final re-solve failed, so your network does not hold that "
            "plan yet. Re-solve to hold it."
        )
    return text + " Your network was re-solved and holds that plan."
