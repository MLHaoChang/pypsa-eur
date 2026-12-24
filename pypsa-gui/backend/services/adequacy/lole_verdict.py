"""
The rules that hold a sampled LOLE against a goal: ``lole_verdict``, for a
fixed number of draws (adequacy loops 04, GK A (25)), and ``decided``, for one
look of a plan drawn until it is decided (E4-27; ``enough_draws``).

``lole_verdict`` compares a sampled LOLE estimate with a goal, both in hours
over the same horizon (``lole_hours`` and a ``loop_goal`` target are
per-horizon already):

* ``miss`` — the estimate is above the goal;
* ``pass`` — the estimate is at or below the goal and EITHER its confidence
  interval's upper bound is too (``confident``), OR one more sampled draw as
  heavy as the heaviest seen would still leave it at or below the goal;
* ``not_confident`` — otherwise: at or below the goal, but not confidently,
  and one more such draw would put it above. That is never a pass.

**One more sampled draw as heavy as the heaviest seen, never less than one
shortfall hour at the heaviest snapshot** is
``event_h = max(w_max, d_max) / n`` (GK A (26), E1–E4): the estimate's
quantum is one draw, and one outage spans consecutive snapshots, so one more
sampled event moves the mean by that draw's whole shortfall over ``n``.
``d_max`` is the heaviest single draw's LOLE, taken from exactly the per-draw
array the mean is taken over; ``w_max`` is the largest positive weight of
the array the MC accumulated LOLE with (snapshot weight × period years, so it
is per-horizon on a multi-period network). The ``w_max`` floor keeps an
estimate with nothing sampled (0 h) from passing a goal it cannot resolve.
``n`` is the draws that produced the estimate (adaptive stopping), never the
requested budget. Only the horizon's ``event_h`` is emitted; no per-period
verdict exists (E3).

``settle_draws`` names what would settle a ``not_confident`` estimate: about
``ceil(n · ((ci_hi − lole) / (goal − lole))²)`` draws if the mean and spread
hold, the count at which the interval's upper bound reaches the goal (in user
text: "if the estimate and its range stay as they are"). It is ``None`` with a
reason when that count is above the engine cap (in user text, "the limit of N
draws"), when the estimate equals the goal, or when the interval is
degenerate.
"""

from __future__ import annotations

import math
from statistics import NormalDist

__all__ = [
    "decided",
    "deciding_outages",
    "event_hours",
    "goal_fields",
    "lole_verdict",
    "look_width",
    "looks",
    "not_confident_copy",
    "settle_text",
    "undecided_text",
]


def event_hours(weights, n_samples, draws) -> float | None:
    """One more sampled draw as heavy as the heaviest seen, never less than
    one shortfall hour at the heaviest snapshot: ``max(w_max, d_max) / n``.
    ``draws`` is the per-draw LOLE array the estimate is the mean of.
    ``None`` when there is no draw, or neither a positive weight nor a
    shortfall."""
    n = int(n_samples or 0)
    if n <= 0:
        return None
    w_max = max((float(w) for w in weights if float(w) > 0.0), default=0.0)
    d_max = max((float(d) for d in draws), default=0.0)
    quantum = max(w_max, d_max)
    return quantum / n if quantum > 0.0 else None


def _settle(lole: float, hi: float, target: float, n: int, max_draws: int):
    if not (math.isfinite(hi) and hi > lole):
        return None, "the confidence interval is degenerate"
    if not target > lole:
        return None, "the estimate equals the goal"
    need = math.ceil(n * ((hi - lole) / (target - lole)) ** 2)
    if need > max_draws:
        return None, f"beyond the limit of {max_draws} draws"
    return need, None


def deciding_outages(lines, excess_h) -> list[dict]:
    """The fewest of ``rare_outages``' lines, largest first, without which the
    upper end would be ``excess_h`` lower: the ones that hold a pass back."""
    out = []
    for line in sorted(lines or (), key=lambda x: -float(x["upper_h"])):
        if excess_h <= 0.0:
            break
        out.append(line)
        excess_h -= float(line["upper_h"])
    return out


def lole_verdict(
    lole_h, lole_ci, target_h, event_h, n_samples, max_draws, rare_outages=None
) -> dict:
    """``{verdict, confident, event_h, settle_draws, settle_reason}`` for one
    estimate against one goal (module docstring). All hours per horizon.

    ``rare_outages``: the lines of ``rare_outages.raise_upper_end``, already in
    ``lole_ci``. One more draw as heavy as the heaviest seen says nothing about
    an outage that was not drawn, so their hours count on that arm too. A line's
    ``at_least_h`` (``rare_outages.joint_line``): what that arm is not below."""
    lole = float(lole_h)
    target = float(target_h)
    hi = float(lole_ci[1]) if lole_ci is not None else math.nan
    confident = math.isfinite(hi) and hi <= target
    out = {
        "confident": bool(confident),
        "event_h": event_h,
        "settle_draws": None,
        "settle_reason": None,
    }
    if lole > target:
        out["verdict"] = "miss"
        return out
    rare_h = sum(float(r["upper_h"]) for r in rare_outages or ())
    # E4-39: nor is the figure below what is worked out for outages together.
    least = max(
        (float(r.get("at_least_h") or 0.0) for r in rare_outages or ()), default=0.0
    )
    arm = math.inf if event_h is None else max(lole + float(event_h) + rare_h, least)
    if confident or arm <= target:
        out["verdict"] = "pass"
        return out
    out["verdict"] = "not_confident"
    out["settle_draws"], out["settle_reason"] = _settle(
        lole, hi - rare_h, target, int(n_samples), int(max_draws)
    )
    if rare_h > 0.0:
        # Below the goal on either arm once these are seen; all of them when
        # the simulation's own range is above it too.
        held = deciding_outages(rare_outages, min(hi, arm) - target)
        need = max(int(r["draws_needed"]) for r in held)
        if min(hi, arm) - rare_h <= target:
            # The simulation alone would pass: these lines hold it back.
            out["held_by"] = [r["name"] for r in held]
        if need > max_draws:
            out["settle_draws"], out["settle_reason"] = (
                None,
                (f"beyond the limit of {int(max_draws)} draws"),
            )
        elif out["settle_draws"] is not None or hi - rare_h <= target:
            out["settle_draws"] = max(need, out["settle_draws"] or 0)
            out["settle_reason"] = None
    return out


#: How often all looks of one plan together may be wrong, both sides.
LOOKS_ERROR = 0.05

#: No look before this many draws.
MIN_LOOK = 500


def looks(first: int, limit: int) -> tuple[int, ...]:
    """The draw counts at which a plan is judged, fixed beforehand: ``first`` (at
    least ``MIN_LOOK``), doubled up to ``limit``, which is always the last."""
    counts = [max(int(first), MIN_LOOK)]
    while counts[-1] * 2 < limit:
        counts.append(counts[-1] * 2)
    return (*counts, limit) if counts[-1] < limit else tuple(counts)


def look_width(count: int) -> float:
    """The half width of a look's range in standard errors, so that ``count``
    looks together are wrong at most ``LOOKS_ERROR``: 2.81 for ten."""
    return NormalDist().inv_cdf(1.0 - LOOKS_ERROR / (2.0 * count))


def deciding_range(
    mean: float, sem: float, event_h, target: float, width: float, rare_h: float = 0.0
) -> tuple[float, float]:  # fmt: skip
    """The range that decides a plan at one look (E4-27; GK A2 (14)), and the only
    one a loop shows: drawing stops when an estimate looks good, so the usual 95 %
    range missed the true hours in up to 12 % of plans.

    The lower end is ``width`` standard errors down. The upper end adds the hours of
    outages too rare to draw (``rare_h``) and the larger of ``width`` errors and one
    more draw like the heaviest. Below the goal the error is taken as it would be if
    the true value were at the goal, times √(goal/mean): with few heavy draws the
    mean and its error are both too small. Without that, up to 13 % of plans exactly
    at the goal passed instead of 2.5 %."""
    low = max(mean - width * sem, 0.0)
    if 0.0 < mean < target:
        sem = sem * math.sqrt(target / mean)
    return low, mean + rare_h + max(width * sem, float(event_h or 0.0))


def decided(
    mean: float, sem: float, event_h, target: float, width: float,
    rare_h: float = 0.0, seen: bool = True,
) -> str | None:  # fmt: skip
    """``"pass"``, ``"miss"`` or None at one look of a plan that can still be
    drawn further. All hours per horizon.

    * miss: the ``deciding_range`` lies above the goal.
    * pass: everything that can fail was drawn often enough (``seen``), and the
      range does not reach above the goal."""
    low, high = deciding_range(mean, sem, event_h, target, width, rare_h)
    if low > target:
        return "miss"
    return "pass" if seen and event_h is not None and high <= target else None


def range_text(goal: dict, years: float) -> str:
    """Where a plan's true hours lie, in words; "" for a loop from before E4-27."""
    if goal.get("range_h") is None:
        return ""
    low, high = goal["range_h"]
    if high is None:
        return f"almost surely above {low:.3g} h{_span(years)}"
    return f"almost surely between {low:.3g} and {high:.3g} h{_span(years)}"


def met_range_text(final: dict | None, years: float) -> str:
    """The sentence that ends the verdict of a loop that met its goal."""
    mc = (final or {}).get("mc") or {}  # only a loop that met its goal has one
    where = range_text(mc.get("goal") or {}, years)
    return f" Its estimated shortfall is {mc['lole_hours']:.3g} h, {where}." if where else ""  # fmt: skip


def _span(years: float) -> str:
    if round(years, 2) > 1.0:
        return f" over the {years:.3g} years"
    if round(years, 2) < 1.0:
        return f" over the {years * 8760.0:,.0f} hours modelled"
    return ""


def settle_text(goal: dict) -> str:
    """What would settle a ``not_confident`` verdict, in plain words (D5;
    UX (20) asked for plainer words than "if the mean and spread hold")."""
    if goal.get("settle_draws") is not None:
        return (
            f"about {int(goal['settle_draws']):,} draws would settle it, if "
            "the estimate and its range stay as they are"
        )
    return f"more draws alone will not settle it ({goal.get('settle_reason')})"


def not_confident_copy(
    mc: dict, target_h: float, lever: str, base_restored: bool = True,
    years: float = 1.0,
) -> str:  # fmt: skip
    """A loop's verdict for status ``not_confident``: the nearest iterate's
    ``mc`` block (with its ``goal``) against the goal. ``lever`` names the
    iterate's setting, e.g. ``"ε = 0.035‱"``. The loop leaves the user's
    own config on this status (adequacy loops 04, D4): it ran on a private
    copy (template-e2e 59), so ``base_restored`` is True and the last
    sentence says the network is unchanged; False still says the network may
    not be the user's plan rather than claiming it is (GK A (26)). ``target_h``
    and the estimate count the whole horizon of ``years``."""
    goal = mc["goal"]
    hi = mc["lole_ci"][1]
    event = goal.get("event_h")
    # UX (20): no figure here; on a one-draw estimate it equals the estimate
    # and reads as a typo.
    event_clause = (
        "one more sampled draw as heavy as the heaviest seen would put it above"
        if event is not None
        else "the study did not report how much one more sampled draw is worth"
    )
    if goal.get("held_by"):
        from services.adequacy.rare_outages import outages_of

        event_clause = (
            f"the draws hold too few outages {outages_of(goal['held_by'])} "
            "to rule them out"
        )
    settle = settle_text(goal)
    if goal.get("limit_draws"):
        said = _undecided_text(mc, goal, target_h, lever, years)
    else:
        said = (
            f"Not decided: no plan was confirmed to meet {target_h:g} h. The "
            f"nearest, at {lever}, estimates {float(mc['lole_hours']):.3g} h, at "
            f"or below the goal, but the top of its 95% range is "
            f"{float(hi):.3g} h and {event_clause}, so it is not a pass. "
            f"{settle[0].upper()}{settle[1:]}. "
        )
    return said + (
        "The study ran on a copy, so your network is unchanged and does "
        "not hold that plan."
        if base_restored
        else "The closing re-solve of your original plan did not complete, "
        "so the network you have now may be neither your own plan nor "
        "that one: re-solve before you use it."
    )


def _undecided_text(mc: dict, goal: dict, target_h: float, lever: str, years: float) -> str:  # fmt: skip
    """A plan drawn up to the limit without a decision (``enough_draws``)."""
    from services.adequacy.rare_outages import quoted

    head = (
        f"Not decided: after {int(mc['n_samples']):,} draws, the most the loop "
        f"makes for one plan, it can't be said whether the plan at {lever} meets "
        f"the goal of at most {target_h:g} h of shortfall{_span(years)}. Its estimate is {float(mc['lole_hours']):.3g} h, "
        f"{range_text(goal, 1.0)}. "
    )
    if goal.get("settle_draws") is not None:
        return head + (
            f"About {int(goal['settle_draws']):,} draws would decide it. Plan a "
            "little more supply, or allow more shortfall. "
        )
    if goal.get("held_by_also"):
        return head + _held_by_also(goal)
    if not goal.get("held_by"):
        return head + (
            "The estimate lies on the goal itself, so more draws would not decide it. "
            "Plan a little more supply, or allow more shortfall. "
        )
    return head + (
        f"Outages of {quoted(goal['held_by'])} are too rare to draw "
        "often enough. Check their outage data, or plan supply for such an outage. "
    )


def _held_by_also(goal: dict) -> str:
    """What else than single rare outages keeps a plan undecided, and what to do."""
    from services.adequacy.rare_outages import quoted

    said = ""
    if goal.get("held_by"):
        said += (
            f"Outages of {quoted(goal['held_by'])} are too rare to draw often enough. "
        )
    if "joint" in goal["held_by_also"]:
        said += "Units that rarely fail at the same time may cost more than the draws show. "
    if "start" in goal["held_by_also"]:
        said += (
            "How full the storage is at the start of the modelled hours still makes a difference: "
            "model a longer time. "
        )
    if goal.get("held_by") or "joint" in goal["held_by_also"]:
        said += "Check their outage data, or plan supply for such an outage. "
    return said


def undecided_text(res: dict, target_h: float, years: float) -> str:
    """Why a study could not decide a plan (E4-32), per year as its goal is set."""
    goal = res["goal"]
    low, high = (None if x is None else x / years for x in goal["range_h"])
    drawn = f"{int(res['n_samples']):,} simulated draws"
    head = (
        f"Not decided: stopped after {drawn}. "
        if goal.get("stopped")
        else f"Not decided: too few draws. {drawn[0].upper()}{drawn[1:]} are the most there are. "
    ) + (
        f"The estimate is {float(res['lole_hours']) / years:.3g} h/yr without supply, almost surely "
        f"between {low:.3g} and {high:.3g} h/yr, and the goal is {target_h / years:.3g} h/yr. "
    )
    if goal.get("settle_draws") is not None:
        head += f"About {int(goal['settle_draws']):,} draws would decide it. "
        return head + (
            "Run the study again to the end."
            if goal.get("stopped")
            else "Plan a little more supply, or allow more shortfall."
        )
    if goal.get("held_by_also") or goal.get("held_by"):
        return head + _held_by_also({"held_by_also": (), **goal}).rstrip()
    return head + (
        "The estimate lies on the goal itself, so more draws would not decide it. "
        "Plan a little more supply, or allow more shortfall."
    )


def goal_fields(nearest, final) -> dict:
    """A finished loop record's ``event_h`` / ``settle_draws`` /
    ``settle_reason`` / ``range_h``: the nearest iterate's goal verdict when the loop ended
    not confident, else the final iterate's, else all None."""
    row = nearest if nearest is not None else final
    goal = ((row or {}).get("mc") or {}).get("goal") or {}
    return {
        k: goal.get(k) for k in ("event_h", "settle_draws", "settle_reason", "range_h")
    }
