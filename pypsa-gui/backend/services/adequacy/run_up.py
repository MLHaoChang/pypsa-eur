# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-35: storage where a few modelled hours stand for the year.

There the hours are repeated: week follows week. A simulation that starts
every draw with full stores forgets that an outage of the week before has
emptied them. So each draw first runs through the same hours again, a run-up
that is not counted, and its stores enter the counted hours as the outages
before left them.

* The counted hours keep their outages bit for bit: the run-up is drawn
  backwards from the state each chain has in the first counted hour
  (``mc._run_up_chain``), on a stream of its own. Only the energy in the
  stores changes.
* The run-up starts at the level at which the hours without any outage repeat
  themselves, reached from full.
* It is long enough for that level not to matter. Stores that start full and
  stores that start empty, with the same outages and maintenance windows, are
  equally full after as many repeats as ``_met`` finds: a store can drain
  slower than it refills. The run-up is twice as long, since the share of draws
  that take longer shrinks by the same factor again.
* What the start can still change is measured, in hours short, and goes on the
  upper end of the range (``Plan.left``, ``raised``).
* Where a year does not settle it, the stores start empty and the result says so.
* It has at most ``STEPS_MAX`` steps. Where it should be longer, it is cut to that
  and the result says so. Only the stores notice: the outages in the counted hours
  are drawn first and have their long-run chances, however long the run-up is. The
  same draws then run from empty and from full stores: the figures are those from
  empty ones, the range covers both, and a goal is reached or missed only if both
  runs say so (``over_both_starts``).
* It is at least as many repeats as cover ``REPAIRS`` times the longest repair
  time and a refill from empty without outages: an outage too rare for the
  draws of ``_met`` has that long to show.

Where a period is made of several sampled days or weeks, each of these
stretches has a run-up and a starting level of its own: the hour before a week
in July is not the last one of a week in January.

Nothing changes, bit for bit, without a store, or where a period's hours are a
year or stand for themselves alone.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from types import SimpleNamespace

import numpy as np
import pandas as pd

from services.adequacy.metrics import HOURS_PER_YEAR

#: The run-up in longest repair times: 0.7 % of outages last longer.
REPAIRS = 5.0
#: The most steps of all run-ups of a simulation together; at least one repeat in
#: any case.
STEPS_MAX = 876_000
#: Steps x draws simulated at once (``draws_at_once``): 2,000 draws of ten years.
CELLS_MAX = 175_200_000
#: Sets x steps x draws at once: a quarter of a gigabyte for their states, and as much again while they are sorted.
SET_CELLS = 250_000_000
#: Of a store's size: two levels that count as the same.
LEVEL_TOL = 1e-6
#: ``_met``: its draws, how many of 100 may still differ, and by how much of a
#: store's size.
TRIAL_DRAWS = 200
TRIAL_SHARE = 0.01
TRIAL_TOL = 1e-3
#: ``extend``'s ``alone`` for the last step before a period, however short.
SPAN = 1e-6


NOT_REFILLED = (
    "The level of the storage does not settle: whether it starts full or empty still "
    "makes a difference after a year of the modelled hours. The simulation starts it "
    "empty, so there can be fewer hours without supply than it says. If the storage "
    "should refill, check that enough supply can charge it."
)
#: The two notes of a run-up that was cut (``over_both_starts``).
_TWICE = (
    "ran twice, with empty and with full storage at the start. The hours without supply "
    "are those with empty storage, and the range covers both runs."
)
#: In place of ``_TWICE`` where the second run was stopped.
_STOPPED = (
    "was stopped before its second run, with full storage at the start, so the range is "
    "as wide as it can be. Run the study again."
)
NOT_REFILLED_CUT = (
    "The level of the storage does not settle: whether it starts full or empty still "
    f"makes a difference after {{}} of the modelled hours. So the simulation {_TWICE} If "
    "the storage should refill, check that enough supply can charge it."
)

SHORTENED = (
    "The repair time of “{}” ({:,.0f} h) is too long for this simulation, which repeats "
    f"the modelled hours at most {{}} before it starts to count. So it {_TWICE} "
    "Check this repair time."
)


EACH_ALONE = (
    "The modelled time is {n} separate stretches, and each is repeated on its own. "
    "Storage that carries energy from one season to the next therefore helps less here "
    "than in reality, so there can be fewer hours without supply than the simulation "
    "says. Model a full year to count it in full."
)


@dataclass(frozen=True)
class Plan:
    """``repeats`` before the counted hours; ``start``: per stretch
    (``stretches_in``) the MWh in each store of the hub, then of each grid area,
    at their start."""

    repeats: int
    start: dict
    refills: bool
    longest_repair_h: float
    #: Per period label the hours and MWh short that start can still change.
    left: dict = field(default_factory=dict)
    #: The most stretches a period that is repeated has.
    stretches: int = 1
    #: Whether ``STEPS_MAX`` cut it short, and what has the longest repair.
    shortened: bool = False
    longest: str = ""

    @property
    def open_because(self) -> str:
        """Why nobody can tell which level the stores start at, where the run-up was cut."""
        return (
            f"the repair time of “{self.longest}” is too long"
            if self.refills
            else "the simulation is too short"
        )


def _hours(inputs, start: int, end: int) -> float:
    return float(
        end - start if inputs.step_h is None else inputs.step_h[start:end].sum()
    )


def repeated(inputs) -> tuple[bool, ...]:
    """Per period, whether its hours stand for more than themselves in a year."""
    w = np.asarray(inputs.weights, dtype=float)
    return tuple(
        (h := _hours(inputs, a, b)) < HOURS_PER_YEAR - 1e-6
        and float(w[a:b].sum()) > h * (1 + 1e-6)
        for _, a, b in inputs.periods
    )


def stretch_starts(snapshots, weights, step_h, periods) -> tuple[int, ...]:
    """``MCInputs.stretches``: in the periods that are repeated the steps that
    do not begin where the one before them ends. Without dates there are none."""
    raw = snapshots
    if isinstance(raw, pd.MultiIndex):
        raw = raw.get_level_values(-1)
    if not isinstance(raw, pd.DatetimeIndex):
        return ()
    gap = np.diff(raw.to_numpy()) / np.timedelta64(1, "h")
    step = np.ones(len(raw)) if step_h is None else np.asarray(step_h, dtype=float)
    jumps = 1 + np.flatnonzero(~np.isclose(gap, step[:-1]))
    axis = SimpleNamespace(weights=weights, step_h=step_h, periods=periods)
    return tuple(
        int(h)
        for (_, a, b), x in zip(periods, repeated(axis))
        if x
        for h in jumps[(jumps > a) & (jumps < b)]
    )


def stretches_in(inputs, label, start: int, end: int) -> dict:
    """``{first step: name}`` of the stretches of the period ``label``: the first
    has the period's own label, the others are ``(label, 1)``, ..."""
    later = [h for h in inputs.stretches if start < h < end]
    return {start: label, **{h: (label, k) for k, h in enumerate(later, 1)}}


def _repeated_stretches(inputs) -> list:
    """``(label of the period, name, first step, end)`` of what is repeated."""
    out = []
    for (label, a, b), x in zip(inputs.periods, repeated(inputs)):
        if x:
            places = stretches_in(inputs, label, a, b)
            ends = [*list(places)[1:], b]
            out += [(label, k, h, e) for (h, k), e in zip(places.items(), ends)]
    return out


def _longest_repair(inputs, areas) -> tuple[float, str]:
    """The longest repair time and what has it, by the name a reader knows."""
    named = [*inputs.units, *inputs.common_cause]
    chains = [(x, q, m) for p in inputs.pockets for x, q, m in (*p.feeders, *p.outlets)]
    for a in areas:
        events = getattr(a, "common_mode", ()) or ()
        chains += [(c.link, c.q, c.mttr_hours) for c in events]
        if a.grid is not None:
            named += a.grid.units
    chains += [(u.name, u.q, u.mttr_hours) for u in named]
    found = [(float(m), str(x)) for x, q, m in chains if float(q) > 0.0]
    hours, name = max(found, default=(0.0, ""))
    return hours, name.removeprefix("link:")


def _never_out(x):
    return replace(x, q=0.0)


def _quiet(inputs):
    """``inputs`` without any outage."""
    pockets = tuple(
        replace(
            p,
            feeders=tuple((x, 0.0, m) for x, _, m in p.feeders),
            outlets=tuple((x, 0.0, m) for x, _, m in p.outlets),
        )
        for p in inputs.pockets
    )
    return replace(
        inputs,
        units=tuple(_never_out(u) for u in inputs.units),
        common_cause=(),
        planned_out=(),
        planned_states=(),
        pockets=pockets,
        starts=None,
    )


def _quiet_areas(areas) -> tuple:
    return tuple(
        replace(a, common_mode=(), grid=None if a.grid is None else _quiet(a.grid))
        for a in areas
    )


def before_alone(inputs, *, stores: bool) -> float:
    """``alone`` of ``extend`` for a count of interruptions (issue 04): with a
    store the year before, else the last step."""
    if all(repeated(inputs)):
        return 0.0
    return HOURS_PER_YEAR if stores else SPAN


def copies(inputs, repeats: int, alone: float = 0.0) -> list:
    """``[(share, inputs)]``: each copy of the hours in the year with
    ``repeats`` repeats before it, those before it in the year where the
    maintenance windows make them differ (E4-10). ``alone``: as ``extend``'s,
    with at least one repeat."""
    if not inputs.planned_states:
        return [(1.0, extend(inputs, repeats, alone=alone) if repeats else inputs)]
    if not repeats or not inputs.planned_year:
        runs = [(s, out, None) for s, out in inputs.planned_states]
    else:
        runs = histories(inputs.planned_states, inputs.planned_year, repeats)
    return [
        (s, extend(x, repeats, earlier=past, alone=alone) if repeats else x)
        for s, out, past in runs
        for x in (replace(inputs, planned_states=(), planned_out=out),)
    ]


def _trial(inputs, run, areas, full: dict, repeats: int) -> tuple:
    """Stores that start full against stores that start empty, ``repeats`` before
    the counted hours, with the same outages: ``(share of the draws that end
    them with stores not equally full, in the copy of the hours where it is
    largest; {period: (hours, MWh) more short from empty, over all copies})``."""
    empty = {lab: [np.zeros_like(x) for x in v] for lab, v in full.items()}
    places = _repeated_stretches(inputs)
    which = [p[0] for p, x in zip(inputs.periods, repeated(inputs)) if x]
    there = tuple(extend_area(a, inputs, repeats) if repeats else a for a in areas)
    apart, more = 0.0, {lab: np.zeros(2) for lab in which}
    for share, x in copies(inputs, repeats):
        ends: list[dict] = [{}, {}]
        draws = min(TRIAL_DRAWS, sets_at_once(x, np.asarray(x.residual).size))
        first, then = (
            run(x, there, start, end, None, draws)
            for start, end in zip((full, empty), ends)
        )
        differs = np.zeros(draws, dtype=bool)
        for _, k, _, _ in places:
            for a, b, size in zip(ends[0][k], ends[1][k], full[k]):
                differs |= np.any(
                    np.abs(a - b) > TRIAL_TOL * size[:, None] + 1e-9, axis=0
                )
        for lab in which:
            more[lab] += [share * (b - a).mean() for a, b in zip(first[lab], then[lab])]
        apart = max(apart, float(differs.mean()))
    return apart, {lab: np.clip(x, 0.0, None) for lab, x in more.items()}


def _met(inputs, run, areas, full: dict, most: int) -> tuple | None:
    """``(repeats, *_trial)``: after how many repeats, the counted hours among
    them, all but ``TRIAL_SHARE`` of the draws forget whether their stores
    started full or empty. None: not after ``most``."""
    n = 1
    while True:
        apart, more = _trial(inputs, run, areas, full, n - 1)
        if apart <= TRIAL_SHARE:
            return n, apart, more
        if n >= most:
            return None
        n = min(max(n + 1, n * 3 // 2), most)


def make_plan(inputs, run, *, areas=(), from_level: float | None = None) -> Plan | None:
    """The run-up of ``inputs``, or None where there is none. ``run(inputs,
    areas, start, end, sizes, draws)`` simulates from the levels in ``start``
    (None: full) and puts those it ends with in ``end`` and the stores' sizes in
    ``sizes``. ``from_level``: start at this share of the stores' size instead
    (tests)."""
    from services.adequacy.starts import without_stores

    which = repeated(inputs)
    if not any(which):
        return None
    places = _repeated_stretches(inputs)
    shortest = min(_hours(inputs, a, b) for _, _, a, b in places)
    most_in_one = max(sum(p[0] == lab for p in places) for lab, *_ in places)
    # A store that has not found its level after a year of them is given up.
    allowed = max(STEPS_MAX // sum(b - a for _, _, a, b in places), 1)
    year = math.ceil(HOURS_PER_YEAR / shortest)
    most = min(year, allowed)
    quiet, calm = _quiet(inputs), _quiet_areas(areas)
    full: dict = {}
    end: dict = {}
    run(quiet, calm, None, end, full, 1)
    if not any(x.size for levels in full.values() for x in levels):
        if inputs.starts is None:
            return None
        # E4-40: no storage, but sets that may still be under repair.
        n = without_stores(inputs)
        return Plan(n, full, True, _longest_repair(inputs, areas))

    def same(a: dict, b: dict) -> bool:
        return all(
            np.all(np.abs(x - y) <= LEVEL_TOL * np.maximum(size, 1e-9))
            for lab in full
            for x, y, size in zip(a[lab], b[lab], full[lab])
        )

    def settle(level: dict, until: dict | None) -> tuple:
        for k in range(1, most + 1):
            after: dict = {}
            run(quiet, calm, level, after, None, 1)
            if same(after, level if until is None else until):
                return after, k
            level = after
        return level, None

    level, found = settle(end, None)
    nothing = {lab: [np.zeros_like(x) for x in v] for lab, v in full.items()}
    _, refill = settle(nothing, level)
    met = None
    if found is not None and refill is not None:
        met = _met(inputs, run, areas, full, most)
    refills = met is not None
    repair, name = _longest_repair(inputs, areas)
    repeats = max(math.ceil(min(REPAIRS * repair / shortest, STEPS_MAX)), 1) + (
        refill or most
    )
    repeats = max(repeats, min(2 * met[0], most) if refills else most)
    shortened = max(repeats, 0 if refills else year) > allowed
    repeats = min(repeats, allowed)
    if from_level is not None:
        level = {lab: [x * float(from_level) for x in v] for lab, v in full.items()}
    else:
        left = {}
        if refills and not shortened:
            # Measured, and not below what one draw in many leaves: as many
            # repeats again keep at most the same share of the difference.
            _, now = _trial(inputs, run, areas, full, repeats)
            left = {
                lab: tuple(float(x) for x in np.maximum(now[lab], met[1] * met[2][lab]))
                for lab in now
            }
        # A period that stands for itself starts full, as it always did.
        settled = level if refills and not shortened else nothing
        level = {**full, **{k: settled[k] for _, k, _, _ in places}}
        return Plan(repeats, level, refills, repair, left, most_in_one, shortened, name)
    return Plan(repeats, level, refills, repair, {}, most_in_one, shortened, name)


def kept(owner, key, make):
    """``make()``, worked out once per ``owner`` (a frozen dataclass) and
    ``key``: every batch of draws asks for the same plan."""
    plans = owner.__dict__.get("_run_up_plans")
    if plans is None:
        plans = {}
        object.__setattr__(owner, "_run_up_plans", plans)
    if key not in plans:
        plans[key] = make()
    return plans[key]


def plan_of(inputs, areas=(), *, stop_event=None) -> Plan | None:
    """The run-up a simulation of ``inputs`` (and its grid ``areas``) has."""
    from services.adequacy import mc, mc_zonal

    if areas:
        z = mc_zonal.ZonalInputs(hub=inputs, areas=areas)
        return mc_zonal.run_up_plan(z, stop_event=stop_event)
    return mc.run_up_plan(inputs, stop_event=stop_event)


def _last_steps(inputs, start: int, end: int, hours: float) -> np.ndarray:
    """The steps of the period that make up its last ``hours``, the period
    repeated as often as that takes."""
    step = np.ones(end - start) if inputs.step_h is None else inputs.step_h[start:end]
    times, rest = divmod(float(hours), float(step.sum()))
    # From the end: how many steps reach ``rest``.
    n = (
        0
        if rest <= 0.0
        else 1 + int(np.searchsorted(np.cumsum(step[::-1]), rest - 1e-9))
    )
    whole = [np.arange(start, end)] * int(times)
    return np.concatenate([np.arange(end - min(n, end - start), end), *whole])


def behind(inputs, repeats: int, alone: float = 0.0) -> np.ndarray:
    """The step of ``inputs`` behind each step of ``extend``."""
    return _steps(inputs, repeats, alone)[0]


def _steps(inputs, repeats: int, alone: float = 0.0) -> tuple:
    """``(the step of ``inputs`` behind each step with the run-ups, the new
    periods, ``MCInputs.run_up``)``."""
    index, periods, before, at = [], [], [], 0
    ends = {a: b for _, _, a, b in _repeated_stretches(inputs)}
    for label, a, b in inputs.periods:
        begin = at
        if alone and a not in ends:
            index.append(_last_steps(inputs, a, b, alone))
            at += index[-1].size
            before.append((begin, at))
        while a < b:
            end = ends.get(a, b)
            n = (end - a) * repeats if a in ends else 0
            index += [np.arange(a, end)] * (repeats if n else 0) + [np.arange(a, end)]
            if n:
                before.append((at, at + n))
            at += n + end - a
            a = end
        periods.append((label, begin, at))
    return np.concatenate(index), tuple(periods), tuple(before)


def _series(x, index):
    return None if x is None else np.ascontiguousarray(np.asarray(x)[index])


def extend(inputs, repeats: int, *, earlier=None, alone: float = 0.0):
    """``inputs`` with ``repeats`` repeats before each stretch that is repeated;
    their weight is 0. ``earlier``: ``planned_out`` of each repeat, the first
    first; without it nothing is out for maintenance there. ``alone``: a period
    that stands for itself has its own last ``alone`` hours before it, with
    their maintenance, for a count of interruptions (issue 04)."""
    index, periods, before = _steps(inputs, repeats, alone)
    counted = _counted(periods, before)

    def units(us):
        from services.adequacy.mc import with_certain_outage

        out = []
        for u in us:
            if any(x is not None for x in (u.profile, u.capacity_series, u.aside)):
                longer = replace(
                    u,
                    profile=_series(u.profile, index),
                    capacity_series=_series(u.capacity_series, index),
                    machines_by_step=_series(u.machines_by_step, index),
                    aside=_series(u.aside, index),
                )
                # The mark is no field, so ``replace`` leaves it behind.
                certain = getattr(u, "certain_outage", False)
                u = with_certain_outage(longer, certain) if certain else longer
            out.append(u)
        return tuple(out)

    masks: dict[int, np.ndarray] = {}

    def out(planned, where):
        for i, m in planned:
            mine = masks.setdefault(int(i), np.zeros(index.size, dtype=bool))
            mine[where] |= np.asarray(m, dtype=bool)[index[where]]

    out(inputs.planned_out, counted)
    # A period on its own is the one whose run-up is not repeats of a stretch.
    firsts = dict(zip((a for _, a, _ in periods), repeated(inputs)))
    own = {x for x in before if not firsts.get(x[0], True)}
    for start, end in own:
        out(inputs.planned_out, slice(start, end))
    if earlier:
        for start, end in (x for x in before if x not in own):
            size = (end - start) // repeats
            for k, planned in enumerate(earlier):
                out(planned, slice(start + k * size, start + (k + 1) * size))
    return replace(
        inputs,
        units=units(inputs.units),
        residual=_series(inputs.residual, index),
        weights=np.where(counted, np.asarray(inputs.weights, dtype=float)[index], 0.0),
        periods=periods,
        step_h=_series(inputs.step_h, index),
        storage=tuple(
            s
            if s.capacity_series is None
            and s.energy_series is None
            and s.connected is None
            and s.chargeable is None
            and not s.limits
            else replace(
                s,
                capacity_series=_series(s.capacity_series, index),
                energy_series=_series(s.energy_series, index),
                connected=_series(s.connected, index),
                chargeable=_series(s.chargeable, index),
                limits=tuple((g, _series(most, index)) for g, most in s.limits),
            )
            for s in inputs.storage
        ),
        hidden=None
        if inputs.hidden is None
        else replace(
            inputs.hidden,
            hours=_series(inputs.hidden.hours, index),
            mw=_series(inputs.hidden.mw, index),
        ),
        aside=tuple(a.at(index) for a in inputs.aside),
        demand=_series(inputs.demand, index),
        pockets=tuple(
            replace(
                p,
                load=_series(p.load, index),
                **{
                    x: tuple(_series(mw, index) for mw in getattr(p, x))
                    for x in ("feeder_mw", "back_mw", "back_eff")
                },
            )
            for p in inputs.pockets
        ),
        import_firm=tuple((x, _series(mw, index)) for x, mw in inputs.import_firm),
        planned_out=tuple(sorted(masks.items())),
        planned_states=(),
        run_up=before,
        stretches=tuple(
            a for a, _ in before if a not in {start for _, start, _ in periods}
        ),
    )


def extend_area(area, inputs, repeats: int, alone: float = 0.0):
    """A ``GridArea`` of the hub ``inputs`` on the steps of ``extend``."""
    index = behind(inputs, repeats, alone)
    return replace(
        area,
        grid=None
        if area.grid is None
        else extend(
            replace(area.grid, stretches=inputs.stretches), repeats, alone=alone
        ),
        firm_import_mw=_series(area.firm_import_mw, index),
        delivery_ratio=_series(area.delivery_ratio, index),
        aside=tuple((name, _series(ratio, index)) for name, ratio in area.aside),
    )


def _counted(periods, run_up) -> np.ndarray:
    out = np.ones(max((b for _, _, b in periods), default=0), dtype=bool)
    for first, end in run_up:
        out[first:end] = False
    return out


def counted(inputs) -> np.ndarray:
    """Per step whether it is counted: not part of the run-up."""
    return _counted(inputs.periods, inputs.run_up)


def histories(planned_states, planned_year, repeats: int) -> list:
    """``[(share, planned_out, planned_out of each repeat before it)]``: the
    copies of the hours in the year (``planned_year``: each one's place in
    ``planned_states``), those with the same past as one."""
    order = [int(k) for k in planned_year]
    kinds: dict[tuple, int] = {}
    for c, k in enumerate(order):
        past = tuple(order[(c - j) % len(order)] for j in range(repeats, 0, -1))
        kinds[past, k] = kinds.get((past, k), 0) + 1
    out = []
    for k, (share, planned) in enumerate(planned_states):
        mine = {past: x for (past, own), x in kinds.items() if own == k}
        total = sum(mine.values())
        for past, x in mine.items():
            out.append(
                (share * x / total, planned, [planned_states[j][1] for j in past])
            )
        if not mine:  # only takes hours back that were counted twice
            out.append((share, planned, []))
    return out


def raised(res: dict, plan: Plan | None) -> dict:
    """``res`` (an MC result) with what the start of its stores can still change
    on the upper ends of ``lole_ci`` and ``eue_ci``, per period and in total."""
    left = {} if plan is None else {k: v for k, v in plan.left.items() if any(v)}
    if not left:
        return res
    out = {**res, "by_period": dict(res.get("by_period") or {})}
    for k, ci in enumerate(("lole_ci", "eue_ci")):
        for lab, more in left.items():
            row = out["by_period"].get(lab)
            if row and row.get(ci):
                row = {**row, ci: [row[ci][0], row[ci][1] + more[k]]}
                out["by_period"][lab] = row
        if res.get(ci):
            out[ci] = [res[ci][0], res[ci][1] + sum(x[k] for x in left.values())]
    return out


def draws_at_once(inputs, plan: Plan | None, repeats: int = 0) -> int:
    """How many draws of ``inputs`` with their run-up (``plan``'s, or one of ``repeats``) one batch may hold; two at
    the least, as one has no spread."""
    steps = np.asarray(inputs.residual).size
    if repeats := repeats if plan is None else plan.repeats:
        steps += repeats * sum(b - a for *_, a, b in _repeated_stretches(inputs))
    return max(min(CELLS_MAX // max(steps, 1), sets_at_once(inputs, steps)), 2)


def sets_at_once(inputs, steps: int) -> int:
    """How many draws of ``steps`` fit the memory that the state of each generator that has to start takes: one cell a
    set, step and draw (``starts.Run.up``). Without such sets nothing limits it."""
    if inputs.starts is None:
        return CELLS_MAX
    return max(SET_CELLS // max(steps * len(inputs.starts.sets), 1), 1)


def most_repeats(inputs) -> int:
    """No run-up of ``inputs`` has more repeats, whichever of its units and stores are out."""
    places = _repeated_stretches(inputs)
    if not inputs.storage or not places:
        return 0
    shortest = min(_hours(inputs, a, b) for *_, a, b in places)
    allowed = max(STEPS_MAX // sum(b - a for *_, a, b in places), 1)
    repair, _name = _longest_repair(inputs, ())
    repeats = max(math.ceil(min(REPAIRS * repair / shortest, STEPS_MAX)), 1)
    return min(repeats + math.ceil(HOURS_PER_YEAR / shortest), allowed)


def over_both_starts(empty: dict, full: dict | None, why: str, inputs) -> dict:
    """``empty``, the figures of a run-up that was cut, with ranges that cover those of the same draws from full
    stores too; also per period. ``from_full``, for ``lole_verdict``: the LOLE from full stores and ``why`` it can't
    be told which is right (``Plan.open_because``). ``full`` None (stopped): nothing is known of it, so the ranges go from 0 to all hours and
    the whole load, and that LOLE is None."""
    hours = np.asarray(inputs.weights, dtype=float)
    mwh = hours * np.clip(np.asarray(inputs.residual, dtype=float), 0.0, None)

    def both(a: dict, b: dict | None, span=slice(None)) -> dict:
        ends = {
            k: [
                min(a[k][0], b[k][0] if b else 0.0),
                max(a[k][1], b[k][1] if b else float(all_of[span].sum())),
            ]
            for k, all_of in (("lole_ci", hours), ("eue_ci", mwh))
            if a.get(k)
        }
        return {
            **a,
            **ends,
            "from_full": {"lole_hours": b and b["lole_hours"], "why": why},
        }

    at = {k: slice(a, b) for k, a, b in inputs.periods}
    rows = {
        k: both(row, full and full["by_period"][k], at[k])
        for k, row in empty["by_period"].items()
    }
    return {**both(empty, full), "by_period": rows}


def ran_once(notes) -> list[str]:
    """``notes`` where the second run was stopped."""
    out = list(notes)
    for subject in ("it", "the simulation"):
        ran, stopped = f"So {subject} {_TWICE}", f"{subject.capitalize()} {_STOPPED}"
        out = [x.replace(ran, stopped) for x in out]
    return out


def disclosure(plan: Plan | None, fields: dict, res: dict | None = None) -> dict:
    """``fields`` (``mc.clock_field``) with the run-up of the result, and where
    the storage does not refill a line in the notes on its clock, which every
    reader of a result shows."""
    if plan is None:
        return fields
    out = {
        **fields,
        "run_up": {
            "repeats": plan.repeats,
            "longest_repair_h": plan.longest_repair_h,
            "refills": plan.refills,
        },
    }
    if hours := sum(h for h, _ in plan.left.values()):
        out["run_up"]["start_can_add_h"] = hours
    notes = [] if plan.refills else [NOT_REFILLED]
    if plan.shortened:
        out["run_up"]["shortened"] = True
        notes = [
            SHORTENED.format(
                plan.longest,
                plan.longest_repair_h,
                "once" if plan.repeats == 1 else f"{plan.repeats} times",
            )
            if plan.refills
            else NOT_REFILLED_CUT.format(
                "1 repeat" if plan.repeats == 1 else f"{plan.repeats} repeats"
            )
        ]
        start = (res or {}).get("from_full")
        if start and start["lole_hours"] is None and "to_come" not in start:
            notes = ran_once(notes)
    if plan.stretches > 1:
        out["run_up"]["stretches"] = plan.stretches
        notes.append(EACH_ALONE.format(n=plan.stretches))
    if notes:
        clock = fields.get("clock") or {}
        out["clock"] = {**clock, "notes": [*clock.get("notes", ()), *notes]}
    return out
