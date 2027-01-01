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
requested budget. The horizon and each of its stages carry their own
``event_h``: E4-11 replaces the earlier decision that no per-period verdict
exists (E3).

``stage_verdicts`` holds a goal in h/yr in EVERY stage of a staged plan
(E4-11): the sum over the horizon would let a good early stage pay for a bad
later one.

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

from services.adequacy.metrics import HOURS_PER_YEAR

__all__ = [
    "LOOP_JUDGES_THE_AVERAGE",
    "STAGES_UNREADABLE",
    "decided",
    "deciding_outages",
    "event_hours",
    "finite",
    "goal_fields",
    "STUDY_UNREADABLE",
    "readable_report",
    "lole_verdict",
    "look_width",
    "looks",
    "not_confident_copy",
    "read_stages",
    "settle_text",
    "span",
    "stage_verdicts",
    "in_period",
    "undecided_text",
    "worst_stage",
]


#: Why no number of draws settles a plan whose loads lie apart (E4-38).
APART_REASON = "some supply can't reach every load"


#: ``settle_reason`` where the two results of BATTERY-RELIEF-2 (B5) disagree.
ONE_OF_TWO = "the goal is met by only one of the two results, with and without the batteries' help"


#: ... and where a stop kept the second one from being ready.
OTHER_MISSING = (
    "the run was stopped before the result with the batteries' help was ready"
)


#: ... and where a staged plan was not judged in every stage.
#: ``settle_reason`` of a plan that was stopped between the cases of its assumed failure data (``range_certificate``).
CASE_MISSING = (
    "the run was stopped before every case of the assumed failure data was ready"
)

#: ... and where a stop kept the result with the worst chance of a failed start from being ready (E4-40).
STARTS_MISSING = "the run was stopped before the result with the worst chance of a failed start was ready"

STAGE_MISSING = "the simulation did not report every period"

#: What to do about a fault in the simulation.
FAULT_NEXT = (
    "Run the study again. If this stays, tell the person who looks after the app."
)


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


#: ... and where a stop kept the run from full stores from being ready (``run_up.over_both_starts``).
START_MISSING = (
    "the simulation was stopped before its second run, with full storage at "
    "the start; run the study again"
)


def undecided_by_start(lole, from_full: dict | None, target) -> str | None:
    """Why the goal is not decided where it depends on how full the stores start
    (``run_up.over_both_starts``): only one of the two runs meets it, or the
    second was stopped. None where they agree or there is one run."""
    if not from_full:
        return None
    if from_full["lole_hours"] is None:
        return START_MISSING
    met = lole <= target
    if met == (float(from_full["lole_hours"]) <= target):
        return None
    return only_one_start(met, from_full["why"])


def only_one_start(met: bool, why: str) -> str:
    """That one of the two starts reaches the goal, the empty one if ``met``, and ``why`` nobody can tell which is right."""
    empty, full = ("met", "missed") if met else ("missed", "met")
    return (
        f"with empty storage at the start the goal is {empty}, with full storage it "
        f"is {full}, and {why} to tell which is right"
    )


def lole_verdict(
    lole_h,
    lole_ci,
    target_h,
    event_h,
    n_samples,
    max_draws,
    rare_outages=None,
    withheld: str | None = None,
    *,
    from_full=None,
) -> dict:
    """``{verdict, confident, event_h, settle_draws, settle_reason}`` for one
    estimate against one goal (module docstring). All hours per horizon.

    ``rare_outages``: the lines of ``rare_outages.raise_upper_end``, already in
    ``lole_ci``. One more draw as heavy as the heaviest seen says nothing about
    an outage that was not drawn, so their hours count on that arm too. A line's
    ``at_least_h`` (``rare_outages.joint_line``): what that arm is not below.

    ``withheld`` says why no estimate of this project can pass
    (``critical_load_gate``): it is then ``not_confident`` with that reason, and
    ``withheld`` is in the result; a miss stays a miss.

    ``from_full``: the result from full stores where the run-up was cut
    (``run_up.over_both_starts``): the goal is reached or missed only when both agree (``undecided_by_start``)."""
    lole = float(lole_h)
    target = float(target_h)
    if why := undecided_by_start(lole, from_full, target):
        return {
            "confident": False,
            "event_h": event_h,
            "settle_draws": None,
            "settle_reason": why,
            "undecided_by_start": True,
            "verdict": "not_confident",
        }
    if from_full:
        lole = max(lole, float(from_full["lole_hours"]))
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
    if withheld:
        return {
            **out,
            "verdict": "not_confident",
            "confident": False,
            "settle_reason": withheld,
            "withheld": withheld,
        }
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
        apart = any(r["draws_needed"] is None for r in held)
        need = max(int(r["draws_needed"] or 0) for r in held)
        if min(hi, arm) - rare_h <= target:
            # The simulation alone would pass: these lines hold it back.
            out["held_by"] = [r["name"] for r in held if r["draws_needed"] is not None]
            if apart:
                out["held_by_also"] = ["apart"]
                out["held_apart"] = [
                    r["name"] for r in held if r["draws_needed"] is None
                ]
        if apart:
            out["settle_draws"], out["settle_reason"] = None, APART_REASON
        elif need > max_draws:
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
        return f" over the {years * HOURS_PER_YEAR:,.0f} hours modelled"
    return ""


#: Said beside a loop's verdict on a staged plan until the loops judge every stage (E4-11, second part).
LOOP_JUDGES_THE_AVERAGE = (
    "This search judges the goal on average over the plan, so the goal can still be missed in one period. "
    "Run the Monte Carlo study afterwards: it judges every period."
)

#: How bad a stage's word is, for both LOLE rules (``lole_verdict`` and the
#: certification's own words).
_RANK = {
    None: 0,
    "pass": 0,
    "not_confident": 1,
    "inconclusive": 1,
    "miss": 2,
    "fail": 2,
}


def span(*ranges) -> list[float | None]:
    """The range over all ``ranges``; without an upper end where one of them, a missed goal's, has none (E4-32)."""
    highs = [r[1] for r in ranges]
    return [min(r[0] for r in ranges), None if None in highs else max(highs)]


def worst_stage(stages: list[dict]) -> dict:
    """The stage a staged plan's verdict is about: the worst word first, then the most hours per year."""
    return max(stages, key=lambda s: (_RANK[s["verdict"]], s["lole_h_per_year"]))


def stage_verdicts(by_period, goal_h_per_year: float | None, judge) -> dict | None:
    """``{verdict, stages, worst}`` of a staged plan against a goal in h/yr;
    without a goal the worst stage is the one with the most hours per year.

    ``judge(row, target_h)`` applies one LOLE rule to one stage of the MC's
    ``by_period``, both in hours over that stage, and returns at least
    ``{"verdict"}``. The plan's verdict is that of its ``worst`` stage: the
    worst word first, then the most hours per year. None when no stage is
    given or one has no length (an MC result from before ``years``): the
    caller then has no stages to judge.

    Each stage keeps its own 95 % interval, with no correction for their
    number. A false pass gets no likelier, since every stage must pass; a
    false fail does, by at most 2.5 % per stage (GK A2 (14))."""
    rows = list((by_period or {}).items())
    if not rows or any(not float(r.get("years") or 0.0) > 0.0 for _p, r in rows):
        return None
    stages = []
    for period, row in rows:
        years = float(row["years"])
        lo, hi = (float(x) for x in row["lole_ci"])
        stages.append(
            {
                "period": str(period),
                "years": years,
                "lole_h_per_year": float(row["lole_hours"]) / years,
                "lole_ci_h_per_year": [lo / years, hi / years],
                **judge(
                    row,
                    None if goal_h_per_year is None else float(goal_h_per_year) * years,
                ),
            }
        )
    worst = worst_stage(stages)
    return {"verdict": worst["verdict"], "stages": stages, "worst": worst}


def stages_at_both_ends(
    bad: dict,
    good: dict,
    verdict: str | None,
    *,
    undecided: str,
    ends_settle: bool,
) -> dict:
    """``{stages, worst_stage}`` of a staged plan judged at the bad and at the
    good end of assumed failure data; ``{}`` for a plan with one stage.

    ``bad`` and ``good`` hold the stages each end was judged on, ``verdict`` is
    the plan's over all runs. A stage reaches the goal when it does so at the
    bad end, misses it when it does so at the good end, and is ``undecided`` in
    between. ``ends_settle`` False: another mix can be worse than the bad end,
    or there is none, so under an undecided plan no stage is decided. The hours
    are the bad end's, the range holds both ends'. Of several periods with the
    same answer the worst is the one with the most hours at the bad end, also
    where the plan's note is about another: it names its own period."""
    if not bad.get("stages") or not good.get("stages"):
        return {}
    at_good = {s["period"]: s for s in good["stages"]}
    stages = []
    for s in bad["stages"]:
        g, word = at_good[s["period"]], s["verdict"]
        if word is not None and (
            word != g["verdict"] or (verdict == undecided and not ends_settle)
        ):
            word = undecided
        ci = span(s["lole_ci_h_per_year"], g["lole_ci_h_per_year"])
        stages.append({**s, "verdict": word, "lole_ci_h_per_year": ci})

    def rank(s):
        return _RANK[s["verdict"]], s["lole_h_per_year"]

    worst = max(stages, key=rank)
    if _RANK[worst["verdict"]] != _RANK[verdict]:
        if verdict not in ("fail", "miss"):
            return {"stages": bad["stages"], "worst_stage": bad["worst_stage"]}
        # The ends miss it in different periods: no period is missed whatever
        # the data, and the bad end's worst one gives the hours.
        name = bad["worst_stage"]["period"]
        worst = next(s for s in stages if s["period"] == name)
    return {"stages": stages, "worst_stage": worst}


def undecided_stages(judged: dict, undecided: str) -> dict:
    """The stages of a reached goal that something else holds back, each ``undecided``."""
    if not judged.get("stages"):
        return {}
    stages = [{**s, "verdict": undecided} for s in judged["stages"]]
    worst = judged["worst_stage"]["period"]
    return {
        "stages": stages,
        "worst_stage": next(s for s in stages if s["period"] == worst),
    }


#: What a reader says when ``read_stages`` finds a period it cannot read.
STAGES_UNREADABLE = (
    "The study's periods cannot be read. Run the reliability study again."
)


STUDY_UNREADABLE = (
    "The stored reliability study cannot be read. Run the reliability study again."
)


def readable_report(report) -> bool:
    """Whether the parts of a STORED study report are where its readers look for them, and its result
    is one that a study can have. A study record travels with an exported project, so it can hold anything."""

    def none_or_object(x) -> bool:
        return x is None or isinstance(x, dict)

    if not isinstance(report, dict):
        return False
    if not all(
        none_or_object(report.get(key))
        for key in ("sections", "pipeline", "completeness")
    ):
        return False
    result = (report.get("sections") or {}).get("certification")
    if not (none_or_object(result) and none_or_object((result or {}).get("payload"))):
        return False

    def none_or_number(x) -> bool:
        return x is None or finite(x) is not None

    cert = (result or {}).get("payload") or {}
    ci, word = cert.get("lole_ci") or (), cert.get("verdict")
    return (
        (word is None or word in ("pass", "inconclusive", "fail"))
        and isinstance(ci, (list, tuple))
        and len(ci) in (0, 2)
        and all(map(none_or_number, ci))
        and all(
            none_or_number(cert.get(key))
            for key in ("lole_h_per_year", "target_lole_h", "horizon_years")
        )
    )


def finite(v) -> float | None:
    """A number of a stored record as a float; None for anything else, a
    truth value, infinity and an integer too large for a float included."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        f = float(v)
    except OverflowError:
        return None
    return f if math.isfinite(f) else None


def _readable_stage(s) -> bool:
    if not isinstance(s, dict):
        return False
    period, ci, word = s.get("period"), s.get("lole_ci_h_per_year"), s.get("verdict")
    if not isinstance(period, str) or not 0 < len(period) <= 40:
        return False
    if (
        not period.isprintable()
    ):  # half a surrogate pair has no UTF-8, so no answer could carry it
        return False
    if not isinstance(ci, (list, tuple)) or len(ci) != 2:
        return False
    years, hours, lo, hi = map(finite, (s.get("years"), s.get("lole_h_per_year"), *ci))
    if ci[1] is None and word not in (None, "pass"):
        hi = math.inf  # a missed goal's range is open at the top (E4-32)
    if None in (years, hours, lo, hi) or years <= 0 or hours < 0 or lo > hi:
        return False
    for key in ("critical_pocket_bound_h_per_year", "resolution_floor_h_per_year"):
        v = s.get(key)
        if v is not None and (finite(v) is None or finite(v) < 0):
            return False
    return word is None or (isinstance(word, str) and word in _RANK)


def read_stages(payload: dict) -> tuple[list[dict], dict | None] | None:
    """``(stages, worst)`` of a STORED certification, ``([], None)`` for a plan
    with one period. A study record travels with an exported project, so its
    fields can hold anything: None when any stage, or the one named the worst,
    cannot be read. The reader then says ``STAGES_UNREADABLE`` and judges
    nothing, never the stages that are left."""
    stages, worst = payload.get("stages"), payload.get("worst_stage")
    if stages is None and worst is None:
        return [], None
    if not isinstance(stages, list) or not stages or not isinstance(worst, dict):
        return None
    if not all(map(_readable_stage, stages)):
        return None
    by_period = {s["period"]: s for s in stages}
    name = worst.get("period")
    if len(by_period) < len(stages) or not isinstance(name, str):
        return None
    named = by_period.get(name)
    return None if named is None else (stages, named)


def settle_text(goal: dict) -> str:
    """What would settle a ``not_confident`` verdict, in plain words (D5;
    UX (20) asked for plainer words than "if the mean and spread hold")."""
    if goal.get("settle_draws") is not None:
        return (
            f"about {int(goal['settle_draws']):,} draws would settle it, if "
            "the estimate and its range stay as they are"
        )
    return f"more draws alone will not settle it ({goal.get('settle_reason')})"


def _after(base_restored: bool) -> str:
    return (
        "The study ran on a copy, so your network is unchanged and does "
        "not hold that plan."
        if base_restored
        else "The closing re-solve of your original plan did not complete, "
        "so the network you have now may be neither your own plan nor "
        "that one: re-solve before you use it."
    )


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
    if goal.get("withheld"):
        return (
            f"Reliability goal not decided: no plan was confirmed to meet {target_h:g} h. The "
            f"nearest, at {lever}, estimates {float(mc['lole_hours']):.3g} h, at "
            f"or below the goal, but it is not a pass. {goal['withheld']} "
            + _after(base_restored)
        )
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
        from services.adequacy.rare_outages import failures_of

        event_clause = (
            f"the draws hold too few {failures_of(goal['held_by'])} to rule them out"
        )
    if goal.get("held_apart"):
        event_clause = _apart_text(goal)
    settle = settle_text(goal)
    if goal.get("limit_draws"):
        said = _undecided_text(mc, goal, target_h, lever, years)
    else:
        said = (
            f"Reliability goal not decided: no plan was confirmed to meet {target_h:g} h. The "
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
    from services.adequacy.critical_feeders import after_colon
    from services.adequacy.rare_outages import failures_of

    if goal.get("feeder_text"):
        return (
            f"Reliability goal not decided for the plan at {lever}: "
            f"{after_colon(goal['feeder_text'])} "
        )
    head = (
        f"Reliability goal not decided: after {int(mc['n_samples']):,} draws, the most the loop "
        f"makes for one plan, it can't be said whether the plan at {lever} meets "
        f"the goal of at most {target_h:g} h of shortfall{_span(years)}. Its estimate is {float(mc['lole_hours']):.3g} h, "
        f"{range_text(goal, 1.0)}. "
    )
    if goal.get("settle_draws") is not None:
        return f"{head}{_draws_wanted(goal)}Plan a little more supply, or allow more shortfall. "
    if goal.get("held_by_also"):
        return head + _held_by_also(goal)
    if not goal.get("held_by"):
        return head + (
            "The estimate lies on the goal itself, so more draws would not decide it. "
            "Plan a little more supply, or allow more shortfall. "
        )
    rare = failures_of(goal["held_by"])
    return head + (
        f"{rare[0].upper()}{rare[1:]} are too rare to draw "
        "often enough. Check their outage data, or plan supply for such an outage. "
    )


def _apart_text(goal: dict) -> str:
    """Of the parts of a site that no open connection joins (E4-38)."""
    return (
        f"no open connection {' or '.join(goal['held_apart'])}, so a surplus in one part may hide a shortfall in "
        "another"
    )


def _draws_wanted(goal: dict) -> str:
    """How many draws would decide a plan; no count above the most that the app makes."""
    if int(goal["settle_draws"]) <= int(goal.get("limit_draws") or goal["settle_draws"]):  # fmt: skip
        return f"About {int(goal['settle_draws']):,} draws would decide it. "
    if goal.get("stopped"):
        return ""
    return "More draws than the app can make would be needed. "


def _held_by_also(goal: dict) -> str:
    """What else than single rare outages keeps a plan undecided, and what to do."""
    from services.adequacy.rare_outages import failures_of

    said = ""
    if goal.get("held_apart"):
        said += (
            f"N{_apart_text(goal)[1:]}. Join the parts, or study each one on its own. "
        )
    if goal.get("held_by"):
        rare = failures_of(goal["held_by"])
        said += f"{rare[0].upper()}{rare[1:]} are too rare to draw often enough. "
    if "joint" in goal["held_by_also"]:
        said += "Units that rarely fail at the same time may cost more than the draws show. "
    if "start" in goal["held_by_also"]:
        said += (
            "How full the storage is at the start of the modelled time can still change the result: "
            "model a longer time, or plan a little more supply. "
        )
    if goal.get("held_by") or "joint" in goal["held_by_also"]:
        said += "Check their outage data, or plan supply for such an outage. "
    return said


def in_period(why: str, period) -> str:
    """``why`` of the period the verdict is about. "Reliability goal not decided" stays in front: the page and the workbook put what a
    verdict assumes right after it."""
    head = "Reliability goal not decided: "
    if why.startswith(head):
        return f"{head}in the {period} period, {why[len(head) :]}"
    return f"In the {period} period: {why}"


def undecided_text(res: dict, target_h: float, years: float) -> str:
    """Why a study could not decide a plan (E4-32), per year as its goal is set; of a staged plan, in the period that
    the verdict is about (E4-11)."""
    goal = res["goal"]
    res = {**res, **(goal.get("of") or {})}
    if goal.get("worst_stage"):
        worst = goal["worst_stage"]
        own = {k: v for k, v in goal.items() if k not in ("stages", "worst_stage", "of")}  # fmt: skip
        own["range_h"] = worst["lole_ci_h_per_year"]
        figures = {**res, "lole_hours": worst["lole_h_per_year"], "goal": own}
        return in_period(
            undecided_text(figures, target_h / years, 1.0), worst["period"]
        )
    if goal.get("settle_reason") == STAGE_MISSING:
        return f"Reliability goal not decided: {STAGE_MISSING}, so the goal could not be checked in each one. {FAULT_NEXT}"
    if goal.get("undecided_by_start"):
        return f"Reliability goal not decided: {goal['settle_reason']}."
    if goal.get("settle_reason") in (OTHER_MISSING, CASE_MISSING, STARTS_MISSING):
        return f"Reliability goal not decided: {goal['settle_reason']}. Run the study again to the end."
    if goal.get("held_starts"):
        from services.adequacy.start_range import held_text

        return f"Reliability goal not decided: {held_text(goal, target_h / years)}"
    if goal.get("feeder_text"):
        from services.adequacy.critical_feeders import after_colon

        return f"Reliability goal not decided: {after_colon(goal['feeder_text'])}"
    where = range_text(
        {"range_h": [None if x is None else x / years for x in goal["range_h"]]}, 1.0
    )
    if goal.get("settle_reason") == ONE_OF_TWO:
        return (
            f"Reliability goal not decided: {ONE_OF_TWO}. The shortfall is {where}/yr, and the goal is {target_h / years:.3g} h/yr. "
            "State which connection limits the site, or plan a little more supply."
        )  # fmt: skip
    drawn = f"{int(res['n_samples']):,} simulated draws"
    head = (
        f"Reliability goal not decided: stopped after {drawn}. "
        if goal.get("stopped")
        else f"Reliability goal not decided: after {drawn}, the most there are, it is not clear whether the goal is met. "
    ) + (
        f"The estimate is {float(res['lole_hours']) / years:.3g} h/yr without supply, {where}/yr, "
        f"and the goal is {target_h / years:.3g} h/yr. "
    )
    ways_on = "Plan a little more supply, or allow more shortfall."
    if goal.get("top_starts"):
        from services.adequacy.start_range import top_text

        head += top_text(goal, target_h / years)
        ways_on = "Enter the chance your generators have, plan a little more supply, or allow more shortfall."
    if goal.get("settle_draws") is not None:
        head += _draws_wanted(goal)
        return head + (
            "Run the study again to the end." if goal.get("stopped") else ways_on
        )
    if goal.get("held_by_also") or goal.get("held_by"):
        head += _held_by_also({"held_by_also": (), **goal}).rstrip()
        if goal.get("stopped") and "joint" in goal.get("held_by_also", ()):
            head += " Or run the study again to the end: more draws can show it."
        if goal.get("top_starts"):
            head += " Entering the chance your generators have can help too."
        return head
    return head + (
        f"The estimate lies on the goal itself, so more draws would not decide it. {ways_on}"
    )


def goal_fields(nearest, final) -> dict:
    """A finished loop record's ``event_h`` / ``settle_draws`` /
    ``settle_reason`` / ``range_h`` / ``feeder_text`` / ``feeds_note``: the nearest iterate's goal verdict when the loop ended
    not confident, else the final iterate's, else all None."""
    row = nearest if nearest is not None else final
    goal = ((row or {}).get("mc") or {}).get("goal") or {}
    return {
        k: goal.get(k)
        for k in (
            "event_h",
            "settle_draws",
            "settle_reason",
            "range_h",
            "feeder_text",
            "feeds_note",
        )
    }
