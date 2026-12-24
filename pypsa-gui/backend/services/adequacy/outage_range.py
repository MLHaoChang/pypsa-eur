# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The 95 % range of a count of interruptions a year, and the count against a goal
(integrated design, issue 04, part 3).

Interruptions are few and their weights differ, so the normal range is too narrow.
``weighted_range`` is the gamma interval for weighted sums (Fay and Feuer, 1997) with
a simulated year or week as one event: interruptions within one draw hang together.
"""

from __future__ import annotations

import numpy as np

from services.adequacy.outage_frequency import (
    MISSED,
    NOT_DECIDED,
    ORDER_DECIDES,
    REACHED,
)

#: Draws with an interruption below which the count is no estimate on its own.
MIN_DRAWS_WITH_ONE = 10

#: More draws than this are none anybody makes (``draws_needed``).
MOST_NEEDED = 10**9

FEW_DRAWS = (
    "Fewer than 10 simulated years have an interruption, so only the upper end of the "
    "range stands."
)
UNSEEN = (
    "An outage too rare for the simulated years could interrupt up to {n} times a year; "
    "this is in the upper end."
)
RANGE_HOLDS_GOAL = "The goal lies within the range. More simulated years narrow it."


#: What may lie below and above the range: 95 % between them.
TAILS = (0.025, 0.025)


def _ends(mean, spread, heaviest, draws, tails) -> tuple[float, float]:
    """The range of a mean over ``draws``; ``spread``: the variance of one draw."""
    from scipy.stats import chi2

    var, low = spread / draws, mean
    if var > 0.0:
        low = var / (2.0 * mean) * float(chi2.ppf(tails[0], 2.0 * mean**2 / var))
    # What no draw holds, one outage or several together, may weigh more than what
    # was seen.
    unseen = heaviest / draws
    top, both = mean + unseen, var + unseen**2
    high = both / (2.0 * top) * float(chi2.isf(tails[1], 2.0 * top**2 / both))
    return low, high


def _seen(yearly, one: float) -> tuple[float, float, float]:
    """Mean, variance of one draw and the heaviest one there can be, for ``_ends``."""
    x = np.asarray(yearly, dtype=float)
    # Under ten the sum of squares itself, as for events of a known rate: a handful of
    # draws can be alike by chance and then seem to have no spread.
    few = np.count_nonzero(x) < MIN_DRAWS_WITH_ONE
    spread = float((x**2).mean()) if few else float(x.var())
    return float(x.mean()), spread, max(float(x.max()), one)


def weighted_range(yearly, one: float, tails=TAILS) -> tuple[float, float]:
    """The range of the mean of ``yearly``, the weighted interruptions of each draw.
    ``one``: the most interruptions one outage can give, in the same weights."""
    return _ends(*_seen(yearly, one), np.size(yearly), tails)


def draws_needed(seen, n: int, goal: float, tails=TAILS) -> int | None:
    """About how many draws would tell a mean from ``goal`` if it and its spread stay: a
    doubling of the ``n`` there are, whose mean, its variance and the heaviest draw are
    ``seen``. None beyond ``MOST_NEEDED``."""
    mean, var, heaviest = seen
    more = 1
    while n * more <= MOST_NEEDED:
        low, high = _ends(mean, var, heaviest, more, tails)
        if high <= goal or low > goal:
            return n * more
        more *= 2
    return None


def against_goal(period: dict, goal: float) -> dict:
    """The critical load of one period of ``outage_frequency.interruptions`` against at
    most ``goal`` a year. A site has one order of load shedding and nobody stated it:
    reached when the upper end of every count reaches the goal, missed when the lower
    end of every count misses it, else not decided, with every ``reasons``. While the
    upper end lacks something, the goal is not reached."""
    if "not_judged" in period:
        return {"state": NOT_DECIDED, "reasons": [period["not_judged"]]}
    if "does_not_apply" in period["critical"]:
        return dict(period["critical"])
    ends = [period[s]["range"] for s in period["critical"]["counts"]]
    reached = [high <= goal for _, high in ends]
    missed = [low > goal for low, _ in ends]
    if all(missed):
        return {"state": MISSED}
    lacks = list(period["upper_end_lacks"])
    if all(reached) and not lacks:
        return {"state": REACHED}
    order = [ORDER_DECIDES] if any(reached) and any(missed) else []
    clear = all(r or m for r, m in zip(reached, missed))
    # Last, as more simulated years settle none of the others.
    more = [] if clear else [RANGE_HOLDS_GOAL]
    return {"state": NOT_DECIDED, "reasons": order + lacks + more}


def plan_against_goal(by_period: dict, goal: float) -> dict:
    """A staged plan against ``goal``: its worst period decides. ``periods``: each
    one's own."""
    each = {label: against_goal(p, goal) for label, p in by_period.items()}
    states = [x.get("state") for x in each.values()]
    if None in states:
        return next(dict(x) for x in each.values() if "state" not in x)
    worst = next(s for s in (MISSED, NOT_DECIDED, REACHED) if s in states)
    return {"state": worst, "periods": each}
