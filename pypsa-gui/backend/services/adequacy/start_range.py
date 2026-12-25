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
smallest F - 1 it is their line on the upper end (``line``, GK A2 (14)). Two
failures that only hurt together grow with F squared, so they are on the safe
side.
"""

from __future__ import annotations

import dataclasses
import math

import numpy as np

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
    failed = np.outer(np.array(model.blocked) / repair, hours)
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
        going = len(mine) * float(fails[mine].mean()) * hours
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
    return max(float(inputs.units[i].mttr_hours) for i, _p in model.sets)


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


def _periods(res: dict, inputs, ci: str, end: int) -> np.ndarray:
    return np.array(
        [float(res["by_period"][lab][ci][end]) for lab, _s, _e in inputs.periods]
    )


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
        repair = max(float(inputs.units[model.sets[k][0]].mttr_hours) for k in sets)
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
    )


def line(inputs, before, run, *, areas=(), least, stop_event=None, draws=None):
    """What the failures that ``before``, a result of ``inputs``, holds too few
    of may add: a ``RareOutage``, or None when it holds enough of every kind.
    ``run`` None: without a run, for ``draws`` draws (``crude``)."""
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
    seen, more, by, draws = _enough(known, few, n)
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
    adds = [
        np.maximum(_periods(res, inputs, ci, 1) - _periods(before, inputs, ci, 0), 0.0)
        * by
        + (0.0 if rest is None else np.array(getattr(rest, field)))
        for ci, field in (("lole_ci", "hours"), ("eue_ci", "mwh"))
    ]
    hours, mwh = (
        tuple(float(min(x, y)) for x, y in zip(new, old))
        for new, old in zip(adds, (bound.hours, bound.mwh))
    )
    return dataclasses.replace(bound, hours=hours, mwh=mwh)


def unknown(inputs, name=NAME, kind=STARTS):
    """Stopped before anything could be said: any hour may be short."""
    from services.adequacy.rare_outages import RareOutage

    weights = np.asarray(inputs.weights, dtype=float)
    load = np.clip(np.asarray(inputs.residual, dtype=float), 0.0, None)
    spans = [slice(a, b) for _label, a, b in inputs.periods]
    return RareOutage(
        name,
        kind,
        (1.0,) * len(spans),
        tuple(float(weights[x].sum()) for x in spans),
        tuple(float((weights[x] * load[x]).sum()) for x in spans),
        10**9,
    )


def raised_by(res: dict, other: dict, inputs) -> dict:
    """``ends_of`` the same study at the worst values, whose hours go out as
    ``worst_starts``."""
    out = ends_of(res, other)
    years = float(inputs.nyears) or 1.0
    out["worst_starts"] = {
        "lole_hours": float(other["lole_hours"]),
        "lole_h_per_year": float(other["lole_hours"]) / years,
        "event_h": other.get("event_h"),
        # Before what is too rare for the draws goes on top.
        "range_h": out["lole_ci"],
        "text": worst_text(
            float(other["lole_hours"]) / years,
            float(res["lole_hours"]) / years,
            apart=_below(other, res),
        ),
    }
    return out


def ends_of(res: dict, other: dict) -> dict:
    """``res`` with its upper ends at least those of ``other``."""
    out = dict(res)
    periods = {k: dict(v) for k, v in (res.get("by_period") or {}).items()}
    for ci in ("lole_ci", "eue_ci"):
        if res.get(ci) is None or other.get(ci) is None:
            continue
        low, high = (float(x) for x in res[ci])
        out[ci] = [low, max(high, float(other[ci][1]))]
        for lab, block in periods.items():
            low, high = (float(x) for x in block[ci])
            block[ci] = [low, max(high, float(other["by_period"][lab][ci][1]))]
    if periods:
        out["by_period"] = periods
    return out


def _below(other: dict, res: dict) -> bool:
    """Whether the whole range of ``other`` lies below that of ``res``."""
    if other.get("lole_ci") is None or res.get("lole_ci") is None:
        return False
    return float(other["lole_ci"][1]) < float(res["lole_ci"][0])


def worst_text(per_year: float, usual: float, *, apart: bool = False) -> str:
    """``usual``: the hours a year at the assumed chance. More failures never help, so fewer hours are chance, unless
    the two ranges lie ``apart``: then no reader should trust them."""
    from services.adequacy.start_failures import START_FAILURE_HIGH

    often = f"({100 * START_FAILURE_HIGH:.3g} % of the starts)"
    if per_year < usual and apart:
        return (
            f"The simulation with generators that fail to start as often as the worst ones measured {often} gave fewer "
            f"hours than this one ({per_year:.3g} h/yr), by more than chance explains. That can't be right: don't rely "
            "on this result, and run the study again with another random seed."
        )
    if per_year < usual:
        return (
            f"Generators that fail to start as often as the worst ones measured {often} make no difference that this "
            "simulation can show. The upper end of the range covers them too."
        )
    return (
        f"With generators that fail to start as often as the worst ones measured {often}, {per_year:.3g} h/yr are "
        "expected. The upper end of the range covers that."
    )


#: Why a pass is withheld when only the worst values break the goal.
HELD = (
    "The goal holds with the assumed chance that a generator fails to start, but not with the worst one measured. "
    "Enter the chance your generators have, or plan more supply."
)


#: After another cause that alone holds the goal back and what the worst values
#: give, where those hold it back on their own too (UX (68)).
AS_WELL = "That alone also keeps the goal from being confirmed: enter the chance your generators have, or plan more supply."


def _way_on(draws: int, most: int, *, chance: bool) -> str:
    """What can still decide the goal: more runs only while more are allowed, the entered chance only where it alone
    holds the goal back."""
    enter = "enter the chance your generators have to fail at a start"
    if draws < most:
        return (
            f"Raise the simulation runs per check{', or ' + enter if chance else ''}."
        )
    way = (
        f"{enter[0].upper()}{enter[1:]}, or plan more supply."
        if chance
        else "Plan more supply."
    )
    return f"This took {draws:,} runs, the most a study can make. {way}"


def unsure(draws: int, most: int) -> str:
    """``HELD`` where the hours at the worst values meet the goal, but not their range."""
    return (
        "The goal holds with the assumed chance that a generator fails to start. With the worst one measured the "
        f"expected hours meet it too, but that isn't certain yet. {_way_on(draws, most, chance=True)}"
    )


def undecided_note(goal: float) -> str:
    return f"the goal of {goal:.3g} h/yr lies between the lower and the upper end of the range"


def undecided_text(
    hours: float,
    low: float,
    high: float,
    goal: float,
    *,
    draws: int,
    most: int,
    covers=(),
) -> str:
    """Why a study with such generators is not decided, and what helps; all hours per year. ``covers``: what the upper
    end covers besides chance, else the worst starts."""
    covers = covers or ("the worst chance measured that a generator fails to start",)
    *first, last = covers
    also = f"{', '.join(first)}{',' * (len(first) > 1)} and {last}" if first else last
    return (
        f"Not decided: about {hours:.3g} h/yr are expected, and {undecided_note(goal)}, {low:.3g} to {high:.3g} h/yr. "
        f"The upper end also covers {also}. "
        f"{_way_on(draws, most, chance=False)}"
    )
