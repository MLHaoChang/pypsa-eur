# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Drawing until the interruptions a year are decided against a goal, on the draws and at
the looks of the hours short (integrated design, issue 04; GK A2, 24 December 2026).

``InterruptionDraws`` is the ``also`` of ``enough_draws.draw_plan``:

* At each look the range is so wide that all looks together are wrong at most 2.5 % of
  the time on either side. A plan is missed as soon as one period is, so the lower side
  is shared among the periods as well.
* The first clear answer stands. The run goes on until the hours are clear too.
* "Reached" needs none of the guards the hours have (outages drawn often enough, draws
  with a shortfall): an outage that no draw holds is always in the upper end, with the
  most it could give (``unseen_outage``).
* More draws settle neither what the upper end lacks nor the order of load shedding, so
  the run doesn't go on for those.
"""

from __future__ import annotations

from services.adequacy.metrics import HOURS_PER_YEAR
from services.adequacy.outage_frequency import NOT_DECIDED, Tally
from services.adequacy.outage_range import (
    RANGE_HOLDS_GOAL,
    TAILS,
    draws_needed,
    plan_against_goal,
)

__all__ = ["InterruptionDraws"]


class InterruptionDraws:
    """At most ``goal`` interruptions a year of the critical load. ``count`` goes into
    the simulation (``mc.mc_adequacy(..., count=)``)."""

    def __init__(self, tally: Tally, goal: float):
        self.tally, self.goal, self.count = tally, float(goal), tally.count
        #: Whether more draws would change nothing.
        self.done = False
        self._answer: dict = {}
        self._tails = TAILS

    def __call__(self, n: int, looks: int) -> bool:
        """The look at ``n`` draws, one of ``looks``: whether the answer is clear."""
        if self.done:
            return True
        periods = sum(map(self.tally.judged, self.tally.hours))
        low, high = (x / looks for x in TAILS)
        self._tails = (low / max(periods, 1), high)
        figures = self.tally.by_period(draws=n, tails=self._tails)
        answer = plan_against_goal(figures, self.goal)
        self.done = answer.get("state") != NOT_DECIDED or not any(
            RANGE_HOLDS_GOAL in p.get("reasons", ()) for p in answer["periods"].values()
        )
        ranges = {
            label: {s: p[s]["range"] for s in self.tally.counts}
            for label, p in figures.items()
            if "not_judged" not in p
        }
        self._answer = {**answer, "draws": n, "ranges": ranges}
        return self.done

    def _needed(self, n: int) -> int | None:
        """Draws that would settle every range that holds the goal, if the counts and
        their spread stay; None when no number would."""
        out = [n]
        for label, p in self._answer["periods"].items():
            if RANGE_HOLDS_GOAL not in p.get("reasons", ()):
                continue
            hours = self.tally.hours[label]
            events = self.tally.count.draws(label, "events")
            for s in self.tally.counts:
                more, _short = self.tally.exact.get(label, {}).get(s, (0.0, 0.0))
                goal = self.goal * hours / HOURS_PER_YEAR - more
                one = self.tally.most[label][s]
                seen = self.tally.count.seen(label, "events", events[s][:n], one)
                out.append(draws_needed(seen, n, goal, self._tails))
        return None if None in out else max(out)

    def result(self, run: dict) -> dict:
        """``Tally.result`` with ``goal``: the answer, the draws and the ranges of the
        look that gave it, and ``settle_draws`` where more draws would decide."""
        out = self.tally.result(run, tails=self._tails)
        goal = {"goal_per_year": self.goal, **self._answer}
        if self._answer and not self.done:
            goal["settle_draws"] = self._needed(self._answer["draws"])
        return {**out, "goal": goal}
