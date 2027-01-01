# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-40: how far failed starts and shared failures can push a result up.

How often sets fail to start is hardly known for a site, so the upper end of a
result has to hold for the worst values measured as well (``Starts.high``): the
study is simulated once more with them (``raised_by``).

Some of these failures are too rare for the draws, such as a cause that takes
four sets at once. They are not an outage at any hour, which ``rare_outages``
could bring about in every draw: a set fails to start when it is called, and
when that is differs from draw to draw. So one more run makes each kind F times
as frequent (``raised``). The run before holds each kind once, so what the other
one is short of beyond it is (F - 1) times what the kind adds, and divided by the
smallest F - 1 it is their line on the upper end (``line``, GK A2 (14)). Both runs
have only so many draws, so the difference counts at an upper end of its own that
is too low with a chance of at most ``error``. Two failures that only hurt together grow with F squared, so they are on the safe
side.
"""

from __future__ import annotations

import dataclasses
import math
from statistics import NormalDist

import numpy as np

from services.adequacy.starts import repair_hours

__all__ = [
    "STARTS",
    "crude",
    "events",
    "line",
    "raised",
    "raised_by",
    "unknown",
    "worst",
]

#: The ``kind`` of the line, see ``rare_outages.RareOutage``.
STARTS = "failed starts"
NAME = "failed starts and shared failures"
#: The same inside a sentence.
PLAIN = "failed starts and failures that hit several generators at once"

#: Failures per draw that the run with more of them holds, all kinds together,
#: and how many of each kind it holds at least in every period.
PER_DRAW = 0.5
SEEN = 30.0
#: The share of a failure's hours that others may hide in it, since an hour is
#: short only once; fewer failures per draw where it would be more.
OVERLAP = 0.1
#: It takes at most this many times the draws of the run before, and a kind that
#: it can't make this many times as frequent gets the bound without a run.
MORE = 40
LEAST_FACTOR = 1.5
#: No set fails to start more often than this in it.
MOST = 0.5


@dataclasses.dataclass(frozen=True)
class Event:
    """One kind of failure: ``size`` sets of ``group`` (its place in
    ``Starts.groups``, None for the set ``alone``) at a start or while
    ``running``. ``per_draw``: how many a draw holds, per period."""

    group: int | None
    alone: int | None
    size: int
    running: bool
    per_draw: tuple


def worst(inputs):
    """``inputs`` with the sets at the worst values measured, or None."""
    high = getattr(inputs.starts, "high", None)
    return None if high is None else dataclasses.replace(inputs, starts=high)


def _settled(inputs, areas, stop_event):
    if areas:
        from services.adequacy import mc_zonal

        z = mc_zonal.ZonalInputs(hub=inputs, areas=tuple(areas))
        return mc_zonal.settled(z, stop_event=stop_event).hub
    from services.adequacy.starts import settled

    return settled(inputs, stop_event=stop_event)


def _hours(inputs) -> np.ndarray:
    step_h = inputs.step_h
    return np.array(
        [
            float(b - a) if step_h is None else float(np.sum(step_h[a:b]))
            for _label, a, b in inputs.periods
        ]
    )


def events(inputs) -> list[Event]:
    """Every kind of failure of the sets of ``inputs`` (``starts.settled``)."""
    model = inputs.starts
    hours = _hours(inputs)
    repair = np.array([float(inputs.units[i].mttr_hours) for i, _p in model.sets])
    # A set is out for one repair after each, so this many keep it out that long.
    failed = np.outer(np.array(model.blocked) / repair_hours(inputs), hours)
    rate = np.array(model.running or [0.0] * len(repair))
    fails = rate / (1.0 - rate) / repair
    out, grouped = [], set()
    for n, g in enumerate(model.groups):
        mine = list(g.members)
        grouped |= set(mine)
        found = failed[mine].sum(axis=0)
        own = 1.0 - sum(x for _k, x in g.starts)
        out.append(Event(n, None, 1, False, tuple(found * own)))
        out += [Event(n, None, k, False, tuple(found * x / k)) for k, x in g.starts]
        going = float(fails[list(g.failing)].sum()) * hours
        out += [Event(n, None, k, True, tuple(going * x / k)) for k, x in g.running]
    out += [
        Event(None, k, 1, False, tuple(failed[k]))
        for k in range(len(repair))
        if k not in grouped
    ]
    return [e for e in out if max(e.per_draw) > 0.0 and _chance(model, e) > 0.0]


def _chance(model, e: Event) -> float:
    if e.running:
        return 1.0
    sets = [e.alone] if e.group is None else model.groups[e.group].members
    return max(model.sets[k][1] for k in sets)


def rare(found: list[Event], draws: int, least: float) -> list[Event]:
    """Those of which ``draws`` draws hold fewer than ``least`` in a period."""
    return [e for e in found if any(0.0 < x * draws < least for x in e.per_draw)]


def _repair(inputs) -> float:
    model = inputs.starts
    own = max(float(inputs.units[i].mttr_hours) for i, _p in model.sets)
    return max(own, float(repair_hours(inputs).max()))


def raised(inputs, few: list[Event]):
    """``(inputs, {kind: factor})``: the settled ``inputs`` with each of ``few``
    made more frequent, and how much more of it there really is. Half of the
    failures that a draw may hold go to all kinds by the same factor, since only
    the smallest counts, the other half to each kind alike, so that the rarest is
    seen too."""
    model = inputs.starts
    each = {(e.group, e.alone, e.size, e.running): sum(e.per_draw) for e in few}
    total = sum(each.values())
    # Failures per draw at which the busiest period reaches ``OVERLAP``.
    busy = max(
        sum(e.per_draw[k] for e in few) / h for k, h in enumerate(_hours(inputs))
    )
    most = min(PER_DRAW, OVERLAP * total / (busy * _repair(inputs)))
    factor = {
        key: max(most / 2 / total, most / 2 / len(few) / n, 1.0)
        for key, n in each.items()
    }

    def f(*key):
        return factor.get(key, 1.0)

    sets, groups, grows = list(model.sets), [], np.ones(len(model.sets))
    running = np.array(model.running or [0.0] * len(sets), dtype=float)
    out = np.zeros(len(sets))
    for n, g in enumerate(model.groups):
        chance = max(model.sets[k][1] for k in g.members)
        own = 1.0 - sum(x for _k, x in g.starts)

        def grown(own=own, g=g, n=n):
            return own * f(n, None, 1, False) + sum(
                x * f(n, None, k, False) for k, x in g.starts
            )

        if chance * grown() > MOST:
            # Every kind at a start by the same part, so none is left out.
            down = MOST / (chance * grown())
            for key in [k for k in factor if k[0] == n and not k[3]]:
                factor[key] = max(factor[key] * down, 1.0)
        all_ = grown()
        mine = list(g.members)
        grows[mine] = all_
        more = sum(x * (f(n, None, k, True) - 1.0) for k, x in g.running)
        out[mine] += more * running[mine] / (1.0 - running[mine])
        groups.append(
            dataclasses.replace(
                g,
                starts=tuple((k, x * f(n, None, k, False) / all_) for k, x in g.starts),
                running=tuple((k, x * f(n, None, k, True)) for k, x in g.running),
            )
        )
    for key in [k for k in factor if k[0] is None]:
        _n, k, _size, _running = key
        p = model.sets[k][1]
        factor[key] = max(min(factor[key], MOST / p), 1.0)
        grows[k] = factor[key]
    for k, (i, p) in enumerate(sets):
        sets[k] = (i, min(p * grows[k], 1.0))
    longer = np.array(model.blocked) * grows
    changed = dataclasses.replace(
        model,
        sets=tuple(sets),
        groups=tuple(groups),
        blocked=tuple(np.minimum(longer, MOST)),
        high=None,
        measured={},
    )
    # A set that is out can't fail again: with more failures there is less time
    # for them.
    out += longer - np.array(model.blocked)
    for key in factor:
        mine = [key[1]] if key[0] is None else list(model.groups[key[0]].members)
        factor[key] /= 1.0 + float(out[mine].max())
    return dataclasses.replace(inputs, starts=changed), factor


def _enough(inputs, few: list[Event], draws: int):
    """``(those a run can raise far enough, the raised inputs, 1 / what the
    difference is divided by, draws)``, the others left to ``crude``."""
    few = list(few)
    while few:
        more, factor = raised(inputs, few)
        real = [factor[(e.group, e.alone, e.size, e.running)] for e in few]
        need = [
            SEEN / (x * min(n for n in e.per_draw if n > 0.0))
            for e, x in zip(few, real)
        ]
        keep = [
            e
            for e, x, n in zip(few, real, need)
            if x >= LEAST_FACTOR and n <= MORE * draws
        ]
        if len(keep) == len(few):
            hidden = _repair(inputs) * max(
                sum(e.per_draw[k] * x for e, x in zip(few, real)) / h
                for k, h in enumerate(_hours(inputs))
            )
            by = 1.0 / (min(real) - 1.0) / (1.0 - min(hidden, 0.5))
            return few, more, by, max(draws, math.ceil(max(need)))
        few = keep
    return [], None, 0.0, draws


def _most_more(more: dict, before: dict, ci: str, figure: str, z: float) -> float:
    """How much higher the mean of ``more`` may be than that of ``before``, both rows of a result, ``z`` standard errors
    of their difference up. The upper end of ``more`` may hold hours beside its draws (feeders it missed), which count
    in full. A lower end cut off at 0 no longer says how much of the width is the draws': then the worse of the two."""

    def errors(row):
        mean, (low, high) = float(row[figure]), row[ci]
        widest = (float(high) - mean) / 1.96
        return (mean / 1.96, widest) if low <= 0.0 else ((mean - float(low)) / 1.96,)

    noise = max(errors(before))
    mean, high = float(more[figure]), float(more[ci][1])
    beside = [
        high - 1.96 * own + z * math.hypot(own, noise)
        for own in (min(x, (high - mean) / 1.96) for x in errors(more))
    ]
    return max(max(beside) - float(before[figure]), 0.0)


def crude(inputs, few: list[Event], *, store: bool, draws: int, least: float):
    """The line without a run: at most every hour of a draw that holds one, and
    without a battery only the hours until the last of the sets is back."""
    from services.adequacy.rare_outages import RareOutage

    if not few:
        return None
    model = inputs.starts
    weights = np.asarray(inputs.weights, dtype=float)
    load = np.clip(np.asarray(inputs.residual, dtype=float), 0.0, None)
    out = np.zeros(len(inputs.periods))
    for e in few:
        sets = [e.alone] if e.group is None else model.groups[e.group].members
        repair = max(
            float(inputs.units[model.sets[k][0]].mttr_hours)
            if e.running
            else float(repair_hours(inputs)[k])
            for k in sets
        )
        lasts = repair * sum(1.0 / k for k in range(1, e.size + 1))
        n = np.array(e.per_draw)
        out += n if store else n * np.minimum(lasts / _hours(inputs), 1.0)
    part = np.minimum(out, 1.0)
    spans = [slice(a, b) for _label, a, b in inputs.periods]
    seen = [x for e in few for x in e.per_draw if x > 0.0]
    return RareOutage(
        NAME,
        STARTS,
        tuple(min((e.per_draw[k] for e in few), default=0.0) for k in range(len(out))),
        tuple(p * float(weights[x].sum()) for p, x in zip(part, spans)),
        tuple(p * float((weights[x] * load[x]).sum()) for p, x in zip(part, spans)),
        math.ceil(least / min(seen)),
        least=least,
    )


def line(inputs, before, run, *, areas=(), least, stop_event=None, draws=None, error=0.025):  # fmt: skip
    """What the failures that ``draws`` draws of ``inputs`` hold too few of may
    add: a ``RareOutage``, or None when they hold enough of every kind. The run
    with more of them stands beside ``before``, a result of ``inputs`` whose
    draws are those meant without ``draws``. ``run`` None: without a run (``crude``). ``error``: the chance allowed that
    it is too low in any period."""
    from services.adequacy.mc import BatchStopped
    from services.adequacy.rare_outages import _stores

    n = int(draws or before["n_samples"])
    try:
        known = _settled(inputs, areas, stop_event)
    except BatchStopped:
        return unknown(inputs)
    if known.starts is None:
        return None
    few = rare(events(known), n, least)
    bound = crude(known, few, store=bool(_stores(inputs, areas)), draws=n, least=least)
    if bound is None or run is None or (stop_event is not None and stop_event.is_set()):
        return bound
    seen, more, by, draws = _enough(known, few, int(before["n_samples"]))
    if not seen:
        return bound
    try:
        res = run(more, areas, draws)
    except BatchStopped:
        return bound
    if int(res["n_samples"]) < draws:
        return bound
    rest = crude(
        known,
        [e for e in few if e not in seen],
        store=bool(_stores(inputs, areas)),
        draws=n,
        least=least,
    )
    z = NormalDist().inv_cdf(1.0 - error / len(inputs.periods))
    labels = [lab for lab, _s, _e in inputs.periods]
    adds = [
        np.array([_most_more(res["by_period"][lab], before["by_period"][lab], ci, figure, z) for lab in labels])
        * by
        + (0.0 if rest is None else np.array(getattr(rest, field)))
        for ci, figure, field in (("lole_ci", "lole_hours", "hours"), ("eue_ci", "eue_mwh", "mwh"))
    ]  # fmt: skip
    hours, mwh = (
        tuple(float(min(x, y)) for x, y in zip(new, old))
        for new, old in zip(adds, (bound.hours, bound.mwh))
    )
    return dataclasses.replace(bound, hours=hours, mwh=mwh)


def unknown(inputs):
    """Stopped before anything could be said: any hour may be short."""
    from services.adequacy.rare_outages import RareOutage

    weights = np.asarray(inputs.weights, dtype=float)
    load = np.clip(np.asarray(inputs.residual, dtype=float), 0.0, None)
    spans = [slice(a, b) for _label, a, b in inputs.periods]
    return RareOutage(
        NAME,
        STARTS,
        (1.0,) * len(spans),
        tuple(float(weights[x].sum()) for x in spans),
        tuple(float((weights[x] * load[x]).sum()) for x in spans),
        10**9,
        least=10**9,
    )


def raised_by(res: dict, other: dict, inputs) -> dict:
    """``res`` with the upper ends of ``other``, the same study at the worst values, whose hours go out as
    ``worst_starts`` and whose lines say what is on that end: more failed starts never help. Where chance gives
    ``other`` the lower figure, the higher end of the two."""
    from services.adequacy.lole_verdict import span

    out = dict(res)
    theirs = other.get("by_period") or {}
    periods = {k: dict(v) for k, v in (res.get("by_period") or {}).items()}
    for mine, there in [
        (out, other),
        *((x, theirs[lab]) for lab, x in periods.items()),
    ]:
        # Each figure by itself: chance can give more hours and less energy.
        for ci, figure in (("lole_ci", "lole_hours"), ("eue_ci", "eue_mwh")):
            if mine.get(ci) is not None and there.get(ci) is not None:
                bounds = float(there[figure]) >= float(mine[figure])
                high = (there[ci] if bounds else span(mine[ci], there[ci]))[1]
                mine[ci] = [mine[ci][0], high]
        if there.get("rare_outages"):
            mine["rare_outages"] = there["rare_outages"]
        else:
            mine.pop("rare_outages", None)
    if periods:
        out["by_period"] = periods
    years = float(inputs.nyears) or 1.0
    worst = {
        "lole_hours": float(other["lole_hours"]),
        "lole_h_per_year": float(other["lole_hours"]) / years,
        "usual_h_per_year": float(res["lole_hours"]) / years,
        "apart": _below(other, res),
        "staged": len(periods) > 1,
    }
    out["worst_starts"] = {**worst, "text": worst_text(worst)}
    return out


def in_bad_case(res: dict) -> dict:
    """``res``, the bad case of a study that runs the good one too, with ``worst_starts`` that say so."""
    worst = res.get("worst_starts")
    if not worst:
        return res
    said = {**worst, "text": worst_text(worst, bad_case=True)}
    return {**res, "worst_starts": said}


def _below(other: dict, res: dict) -> bool:
    """Whether the whole range of ``other`` lies below that of ``res``."""
    if other.get("lole_ci") is None or res.get("lole_ci") is None:
        return False
    high = other["lole_ci"][1]
    return high is not None and float(high) < float(res["lole_ci"][0])


def worst_text(worst: dict, *, bad_case: bool = False) -> str:
    """``worst``: ``raised_by``'s, with the hours a year at the assumed chance (``usual_h_per_year``). More failures
    never help, so fewer hours are chance, unless the two ranges lie ``apart``: then no reader should trust them. The
    hours are the whole plan's, which a ``staged`` one says, as other figures beside them are one period's."""
    from services.adequacy.start_failures import START_FAILURE_HIGH

    per_year, usual = worst["lole_h_per_year"], worst["usual_h_per_year"]
    often = f"({100 * START_FAILURE_HIGH:.3g} % of the starts)"
    if per_year < usual and worst.get("apart"):
        return (
            f"The simulation with generators that fail to start as often as the worst ones measured {often} gave fewer "
            f"hours than this one ({per_year:.3g} h/yr), by more than chance explains. That can't be right: don't rely "
            "on this result, and run the study again with another random seed."
        )
    now, then = f"{usual:.3g}", f"{per_year:.3g}"
    if per_year < usual or now == then:
        return (
            f"Generators that fail to start as often as the worst ones measured {often} make no difference that this "
            "simulation can show. The upper end of the range covers them too."
        )
    where = " and ".join(
        (["over all periods together"] if worst.get("staged") else [])
        + (["in the bad case of the failure data"] if bad_case else [])
    )
    who = f"{where}, generators" if where else "generators"
    return (
        f"{who[0].upper()}{who[1:]} that fail to start as often as the worst ones measured {often} raise the shortfall "
        f"from {now} to {then} h/yr. The upper end of the range covers that."
    )


#: Why a pass is withheld when only the worst values break the goal.
HELD = (
    "The goal holds with the assumed chance that a generator fails to start, but not with the worst one measured. "
    "Enter the chance your generators have, or plan more supply."
)


#: ... where the result at the assumed chance is still open too, which more draws or better outage data can't help.
HELD_OPEN = (
    "So the goal can't be called met, whatever the result with the assumed chance of a failed start turns out to be. "
    "Enter the chance your generators have, or plan more supply."
)

#: ... and where they may hold it with the worst one too.
UNSURE = (
    "The goal holds with the assumed chance that a generator fails to start, but it isn't certain with the worst one "
    "measured. Enter the chance your generators have, or plan more supply."
)


def top_text(goal: dict, target: float) -> str:
    """What the upper end counts where the result at the worst values sets it and neither is decided; ``target`` in
    h/yr."""
    from services.adequacy.start_failures import START_FAILURE_HIGH

    hours = f"{goal['top_starts']['h_per_year']:.3g}"
    if hours == f"{target:.3g}":
        hours = f"about {hours}"
    return (
        "The upper end counts generators that fail to start as often as the worst ones measured "
        f"({100 * START_FAILURE_HIGH:.3g} % of the starts), where {hours} h/yr are expected. "
    )


def held_text(goal: dict, target: float) -> str:
    """Why the worst values alone hold back a pass (``enough_draws``), and what helps; ``target`` in h/yr."""
    from services.adequacy.start_failures import START_FAILURE_HIGH

    missed = goal["settle_reason"] in (HELD, HELD_OPEN)
    hours = f"{float(goal['held_starts']['h_per_year']):.3g}"
    if hours == f"{target:.3g}":
        hours = f"a little more than {hours}" if missed else f"about {hours}"
    return (
        f"with generators that fail to start as often as the worst ones measured ({100 * START_FAILURE_HIGH:.3g} % of "
        f"the starts), {hours} h/yr without electricity are expected, and the goal is {target:.3g} h/yr. "
        + (goal["settle_reason"] if missed else UNSURE)
    )
