# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-39: outages that rarely come together and cost supply when they do.

Two units out 1 % of the time, either of which carries the load, are out
together 0.876 h a year. With repairs of 200 h, 200 simulated years hold about
1.75 such outages, and one run in six holds none: its range reads 0 to 0.
``rare_outages`` looks at one unit at a time, and each of them is drawn often.

So where a run holds ``rare_outages.MIN_DRAWN`` years with a shortfall or fewer, the upper
end of its range is at least the lower of

* **the figure without storage** (``short_hours``): the chance of every
  combination of outages in every hour, worked out and not drawn, times the
  hours it leaves short. Storage only charges from what is left over, so it only
  takes hours away; without storage this is the true figure.
* **what so few years allow** (``unfavourable_end``), at most a chance of
  ``ERROR`` too low, storage included.

From there to ``rare_outages.FADED`` years the difference fades out, so that one
draw more does not move the range by a jump.

What cannot be followed exactly counts on the unfavourable side and is named, so the figure is
too high, never too low: with too many units of different size, or with a
size that changes by the hour, some count with what they surely give; the units
at a must-stay-on bus count for that bus alone. Like the simulation it knows no
fuel tank that runs empty (E4-43) and no losses of a feeder on the way to such a
bus (E4-34).
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field, replace
from functools import lru_cache

import numpy as np

from services.adequacy.assumed_ranges import machines_in
from services.adequacy.run_up import kept

#: The chance that ``unfavourable_end`` is too low, over all periods and all
#: moments a run may stop at.
ERROR = 0.025
#: Outages gone through one by one in each hour: 1,024 combinations.
MAX_CHAINS = 10
#: Different sums of unit sizes kept.
MAX_LEVELS = 20_000
#: Combinations x hours, with the sums of unit sizes worked out for them: a few
#: seconds of work.
MAX_CELLS = 2e7
#: Levels kept of a park of many machines (``_park_states``): up to the number of
#: machines out that is exceeded with each of these chances, and all of them.
PARK_TAILS = (0.5, 0.2, 0.05, 1e-2, 1e-3, 1e-5, 1e-8)
PARK_LEVELS = len(PARK_TAILS) + 1
#: One of the sums a ``_Levels`` goes through, in cells.
SUM_CELLS = 1 / 8
#: What ``figures`` names where nothing could be followed.
EVERYTHING = "the whole site"
#: ... because generators have to start (E4-40), which no chance per hour says.
STARTS = "failed starts"
#: MW a comparison may be off by rounding, as ``mc.SHORTFALL_TOL``.
TOL = 1e-6


# ── the statistics ──────────────────────────────────────────────────────────


def highest_chance(seen: int, years: int, error: float) -> float:
    """Clopper-Pearson: the highest chance a year that still shows ``seen`` or
    fewer in ``years`` with probability ``error``."""
    from scipy.stats import beta

    if seen >= years:
        return 1.0
    return float(beta.ppf(1.0 - error, seen + 1, years - seen))


def error_of(looks: int, converged: bool) -> float:
    """The part of ``ERROR`` for a run that stopped after ``looks`` batches. Half
    is for a run that went to its last draw; the rest is shared among the batches
    after which one may stop early, as it looks at its draws before it does."""
    return ERROR / 2.0 / (looks * (looks + 1) if converged else 1)


def shares_of(error: float, inputs) -> tuple[float, float]:
    """``error``, the chance that an upper end is too low by what the draws don't show, split in advance: what outages
    together may add, and what rare failed starts may (E4-40, ``start_range.line``). Without generators that have to
    start the first has all of it."""
    if inputs.starts is None:
        return error, 0.0
    return error / 2.0, error / 2.0


def unfavourable_end(count: int, years: int, worst: float, error: float) -> float:
    """The upper end of the mean over ``years`` draws of which ``count`` are above
    0, when from any moment on a draw gathers no more than ``worst`` on average.

    A year is short with a chance of at most ``highest_chance``; from its first
    short hour on it gathers at most ``worst``."""
    return highest_chance(count, years, error) * worst


# ── the figure without storage ──────────────────────────────────────────────


@dataclass(frozen=True)
class _Chain:
    """One thing that is up or out: ``mw`` ``(H,)`` while it is up, and the units
    it takes along (a shared event). ``plant``: of a plant of several units
    (E4-56), its units' shares and its laws, one per length of a step.
    ``machines``: of a park, how many equal machines it has, each of which fails
    on its own with ``q``."""

    q: float
    left: float  # the share of what is known of its state that a step leaves
    mw: np.ndarray | None = None
    members: frozenset = frozenset()
    name: str = ""
    plant: tuple | None = None
    machines: int = 1

    def states(self, lag: int | None) -> tuple:
        """``((part that is up, chance), ...)``, all up first; at the worst
        ``lag`` steps after an hour."""
        if self.plant is not None:
            return _plant_states(*self.plant, lag)
        out = self.out(lag)
        if self.machines > 1:
            return _park_states(self.machines, out)
        return (1.0, 1.0 - out), (0.0, out)

    def out(self, lag: int | None) -> float:
        """Its chance to be out; or the highest one ``lag`` steps after an hour,
        whatever its state was in it."""
        if lag is None:
            return self.q
        # Out in that hour is the worst start, unless a step mostly turns the
        # state around (``left`` below 0): then it is up, after an odd ``lag``.
        known = self.left**lag
        return self.q + (1.0 - self.q if known >= 0.0 else -self.q) * known


@lru_cache(maxsize=4096)
def _park_states(machines: int, out: float) -> tuple:
    """``_Chain.states`` of a park of ``machines``, each out with the chance
    ``out``. A larger park has too many levels to go through: ``PARK_LEVELS`` of
    them stay, and what lies between two counts as the one with more out."""
    from scipy.stats import binom

    down = np.arange(machines + 1)
    p = binom.pmf(down, machines, out)
    if machines >= PARK_LEVELS:
        over = binom.sf(down, machines, out)  # the chance of more than so many
        at = [int(np.argmax(over <= x)) for x in PARK_TAILS]
        kept = sorted({*at, machines})
        p = np.add.reduceat(p, [0, *(k + 1 for k in kept[:-1])])
        down = np.array(kept)
    return tuple(
        (1.0 - float(d) / machines, float(x)) for d, x in zip(down, p) if x > 0.0
    )


@lru_cache(maxsize=4096)
def _plant_states(shares: tuple, laws: tuple, lag: int | None) -> tuple:
    """``_Chain.states`` of a plant with the units ``shares``. ``laws``: the first
    is that of the shortest step, which forgets the state it was in the slowest."""
    from services.adequacy import plant_chain

    # Per number of units, the chance that at least so many are out.
    least = np.max([np.cumsum(x.stationary[::-1])[::-1] for x in laws], axis=0)
    even = len(laws) == 1
    if lag is not None:
        after = np.linalg.matrix_power(laws[0].transitions, lag)
        tails = np.cumsum(after[:, ::-1], axis=1)[:, ::-1]
        worst = tails.max(axis=0)
        # From all of them out, the ones still out are any of them.
        even = bool(np.all(worst - tails[-1] <= 1e-12) and np.all(worst >= least))
        least = np.maximum(worst, least)
    least[0] = 1.0
    down = np.maximum(-np.diff(least, append=0.0), 0.0)
    down /= down.sum()
    if even:
        parts = plant_chain.levels(shares, down)
    else:  # the largest ones first
        big = np.concatenate([[0.0], np.cumsum(sorted(shares, reverse=True))])
        parts = [
            (max(1.0 - x / big[-1], 0.0) if j < len(shares) else 0.0, p)
            for j, (x, p) in enumerate(zip(big, down))
        ]
    return tuple((float(x), float(p)) for x, p in sorted(parts, reverse=True) if p > 0)


def _plant(u, span, step_h) -> tuple | None:
    """``_Chain.plant`` of ``u`` in the steps ``span``; None for one unit."""
    from services.adequacy import plant_chain

    shares = plant_chain.shares_at(u, span.start)
    if not shares:
        return None
    whole = math.fsum(shares)
    lengths = [None] if step_h is None else np.unique(step_h)
    laws = tuple(
        plant_chain.law_at(u, len(shares), 0, None if d is None else [d])
        for d in lengths
    )
    return tuple(x / whole for x in shares), laws


def _chain(x, step_h, mw=None, members=(), plant=None, machines=1) -> _Chain:
    from services.adequacy.mc import transition_probs

    shortest = {} if step_h is None else {"step_h": float(np.min(step_h))}
    t = transition_probs(float(x.q), x.mttr_hours, name=x.name, **shortest)
    left = 1.0 - t.p_fail - t.p_repair
    return _Chain(float(x.q), left, mw, frozenset(members), x.name, plant, machines)


class _TooMuch(Exception):
    """More work than ``MAX_CELLS``, or a stop: the figure counts at its worst."""


class _Stopped(_TooMuch):
    """A stop, whose figure is not kept."""


class _Levels:
    """The distribution of the sum of units of fixed size. ``sums``: how many it went through."""

    def __init__(self, chains, lag):
        mw, p = np.zeros(1), np.ones(1)
        self.sums = 0
        self.left_out = []
        for c in sorted(chains, key=lambda c: -float(c.mw[0])):
            states = c.states(lag)[::-1]
            self.sums += mw.size * len(states)
            more, back = np.unique(
                np.round(
                    np.concatenate([mw + part * float(c.mw[0]) for part, _ in states]),
                    9,
                ),
                return_inverse=True,
            )
            if more.size > MAX_LEVELS:
                self.left_out.append(c.name)  # counts as out for good
                continue
            p = np.bincount(back, np.concatenate([p * x for _, x in states]))
            mw = more
        self.mw, self.p = mw, p
        self.below = np.concatenate([[0.0], np.cumsum(p)])
        self.mean_below = np.concatenate([[0.0], np.cumsum(p * mw)])

    def short(self, need) -> np.ndarray:
        """``(2, ...)``: the chance of less than ``need`` MW and the MW missing."""
        k = np.searchsorted(self.mw, need - TOL, side="left")
        need = np.where(k > 0, need, 0.0)
        return np.stack(
            [self.below[k], np.maximum(need * self.below[k] - self.mean_below[k], 0.0)]
        )


def _combinations(chains, lag):
    """``(chance, the part of each that is up)`` of every combination."""
    for found in itertools.product(*(c.states(lag) for c in reversed(chains))):
        chance = math.prod(p for _, p in reversed(found))
        if chance > 0.0:
            yield chance, [part for part, _ in reversed(found)]


def _bits(chains) -> float:
    """The combinations of ``chains`` as so many things that are up or out."""
    return sum(math.log2(max(len(c.states(None)), 2)) for c in chains)


@dataclass
class _Side:
    """Supply on one bus: units of fixed size by position, others one by one, and
    what surely arrives."""

    fixed: dict
    varying: list
    sure: np.ndarray
    roughly: list = field(default_factory=list)


def _side(units, mine, hours, span, step_h, planned, room: float, hit=()) -> _Side:
    """The units ``mine`` in one period; ``room``: how many may go one by one;
    ``hit``: those a shared event takes down."""
    from services.adequacy.copt import _availability_mw

    side = _Side({}, [], np.zeros(span.stop - span.start))
    varying = []
    for i in mine:
        u = units[i]
        mw = np.asarray(_availability_mw(u, hours), dtype=float)[span]
        if i in planned:
            mw = np.where(planned[i][span], 0.0, mw)
        never = float(u.q) <= 0.0  # fails by itself
        if never and i not in hit:
            side.sure = side.sure + mw
            continue
        chain = (
            _Chain(0.0, 0.0, mw, name=u.name)
            if never
            else _chain(
                u,
                step_h,
                mw,
                plant=_plant(u, span, step_h),
                machines=machines_in(u, span.start, span.stop),
            )
        )
        if chain.machines >= PARK_LEVELS:
            side.roughly.append(chain.name)
        if np.ptp(mw) <= 1e-9:
            side.fixed[i] = chain
        else:
            varying.append((i, chain))
    varying.sort(key=lambda x: -float(x[1].mw.mean()))
    for i, c in varying:
        if _bits([c]) <= room:
            room -= _bits([c])
            side.varying.append((i, c))
            continue
        # Always there: the least it has in any hour while it is up.
        side.fixed[i] = replace(c, mw=np.full(c.mw.shape, c.mw.min()))
        side.roughly.append(c.name)
    return side


@dataclass(frozen=True)
class _Area:
    """One grid side: its Links, the outages all of them share, and what is behind."""

    links: list  # (position, chain)
    modes: list
    sure: np.ndarray
    firm: np.ndarray
    ratio: np.ndarray
    grid: _Side | None
    load: np.ndarray | None


class _Period:
    """What supplies the hub and its must-stay-on buses in one period."""

    def __init__(self, inputs, areas, span, planned_out, stop_event=None):
        self.stop_event = stop_event
        n = span.stop - span.start
        step_h = None if inputs.step_h is None else inputs.step_h[span]
        planned = {int(i): np.asarray(m, dtype=bool) for i, m in planned_out}
        hours = np.asarray(inputs.residual).size

        #: What counts on the unfavourable side.
        self.roughly = {p.name for p in inputs.pockets}

        # Members of an event that never happens are not taken down by it.
        hit = {
            int(i) for e in inputs.common_cause if float(e.q) > 0.0 for i in e.members
        }

        def side(units, mine, planned, room, hit=hit):
            made = _side(units, mine, hours, span, step_h, planned, room, hit)
            self.roughly.update(made.roughly)
            return made

        units = inputs.units
        at = {u.name: i for i, u in enumerate(units)}
        self.pockets = []
        apart = set()
        for p in inputs.pockets:
            own = [at[x] for x in p.units if x in at]
            apart |= set(own)
            self.pockets.append((p, own))
        links = {int(i) for a in areas for i in a.import_idx}
        self.events = [
            _chain(e, step_h, members=e.members)
            for e in inputs.common_cause
            if float(e.q) > 0.0
        ]
        self.gone = frozenset()  # events too many to go through: always out
        room = MAX_CHAINS
        if len(self.events) > room:
            self.gone = frozenset().union(*(e.members for e in self.events[room:]))
            self.roughly.update(e.name for e in self.events[room:])
            self.events = self.events[:room]
        room -= len(self.events)
        self.areas = []
        for a in areas:
            idx = [int(i) for i in a.import_idx]
            exact = side(units, idx, planned, math.inf)
            chains = [(i, c) for i, c in exact.fixed.items()] + exact.varying
            most = max(len(idx), _bits(c for _, c in chains))
            if most + len(a.common_mode) > room:
                self.areas.append(None)  # counts as cut off
                self.roughly.update(units[i].name for i in idx)
                continue
            modes = [
                _chain(_Named(m.link, m.q, m.mttr_hours), step_h)
                for m in a.common_mode
                if float(m.q) > 0.0
            ]
            room -= _bits(c for _, c in chains) + len(modes)
            grid = None
            if a.grid is not None:
                masks = {int(i): np.asarray(m, bool) for i, m in a.grid.planned_out}
                every = range(len(a.grid.units))
                # The events name the hub's units, not these.
                grid = side(a.grid.units, every, masks, 0, hit=())
            self.areas.append(
                _Area(
                    chains,
                    modes,
                    exact.sure,
                    np.asarray(a.firm_import_mw, dtype=float)[span],
                    np.asarray(a.delivery_ratio, dtype=float)[span],
                    grid,
                    None if a.grid is None else a.grid.residual[span],
                )
            )
        firm = sum(
            (np.asarray(a.firm_import_mw, dtype=float)[span] for a in areas),
            np.zeros(n),
        )
        self.need = np.asarray(inputs.residual, dtype=float)[span] + firm
        rest = [i for i in range(len(units)) if i not in apart | links]
        self.hub = side(units, rest, planned, room)
        room -= _bits(c for _, c in self.hub.varying)
        self.own = []
        for p, own in self.pockets:
            there = side(units, own, planned, room)
            room -= _bits(c for _, c in there.varying)
            feeders = [
                _chain(
                    _Named(*f),
                    step_h,
                    np.asarray(p.feeder_mw[k], dtype=float)[span]
                    if p.feeder_mw
                    else np.full(n, math.inf),
                )
                for k, f in enumerate(p.feeders)
            ]
            load = np.asarray(p.load, dtype=float)[span]
            # Feeders beyond the limit count as out.
            self.own.append((there, feeders[:MAX_CHAINS], load))
        self.chains = [
            *self.events,
            *(c for a in self.areas if a for c in (*(x for _, x in a.links), *a.modes)),
            *(c for _, c in self.hub.varying),
            *(c for side, _, _ in self.own for _, c in side.varying),
        ]
        self.n = n

    def cells(self) -> float:
        """About how many hours are looked at, over all combinations."""
        grids = 1.0
        for a in self.areas:
            if a and a.grid is not None:
                grids *= _Levels(a.grid.fixed.values(), None).mw.size
        feeders = sum(2 ** len(f) for _, f, _ in self.own)
        return 2.0 ** _bits(self.chains) * self.n * (grids + feeders) + self.sum_cells()

    def sum_cells(self) -> float:
        """The cells it takes to work out the sums of unit sizes, once for each set of units that the shared events
        take out of a side."""
        sides = [a.grid for a in self.areas if a and a.grid is not None]
        cells = sum(_Levels(s.fixed.values(), None).sums for s in sides)
        for side in (self.hub, *(own for own, _, _ in self.own)):
            hit = sum(1 for e in self.events if e.members & side.fixed.keys())
            cells += 2.0**hit * _Levels(side.fixed.values(), None).sums
        return cells * SUM_CELLS

    def short(self, lag=None) -> np.ndarray:
        """``(2, H)``: per hour the chance of a shortfall and the MW missing."""
        total = np.zeros((2, self.n))
        kept: dict = {}

        def levels(side, down):
            key = (id(side), down & frozenset(side.fixed))
            if key not in kept:
                kept[key] = _Levels(
                    [c for i, c in side.fixed.items() if i not in down], lag
                )
                self.roughly.update(kept[key].left_out)
            return kept[key]

        def there(side, up, down):
            mw = side.sure
            for i, c in side.varying:
                if up[id(c)] and i not in down:
                    mw = mw + up[id(c)] * c.mw
            return mw

        for chance, on in _combinations(self.chains, lag):
            if self.stop_event is not None and self.stop_event.is_set():
                raise _Stopped
            up = {id(c): x for c, x in zip(self.chains, on)}
            down = self.gone.union(*(e.members for e in self.events if not up[id(e)]))
            needs = [(1.0, self.need - there(self.hub, up, down))]
            for a in self.areas:
                if a is None:
                    continue
                if not all(up[id(m)] for m in a.modes):
                    continue
                offered = a.sure + a.firm
                for i, c in a.links:
                    if up[id(c)] and i not in down:
                        offered = offered + up[id(c)] * c.mw
                if a.grid is None:
                    needs = [(p, need - offered) for p, need in needs]
                    continue
                has = levels(a.grid, frozenset())
                needs = [
                    (
                        p * float(q),
                        need
                        - np.minimum(
                            offered,
                            np.maximum(a.grid.sure + mw - a.load, 0.0) * a.ratio,
                        ),
                    )
                    for p, need in needs
                    for mw, q in zip(has.mw, has.p)
                ]
            hub = levels(self.hub, down)
            here = sum(p * hub.short(need) for p, need in needs)
            for side, feeders, load in self.own:
                own, sure = levels(side, down), there(side, up, down)
                for p, ins in _combinations(feeders, lag):
                    into = sum((f.mw for f, x in zip(feeders, ins) if x), np.zeros(1))
                    need = np.broadcast_to(np.maximum(load - sure - into, 0.0), self.n)
                    here = here + p * own.short(need)
            here[0] = np.minimum(here[0], 1.0)
            total += chance * here
        return total


@dataclass(frozen=True)
class _Named:
    name: str
    q: float
    mttr_hours: float


def _lags(steps: int) -> list[int]:
    out, at = [], 0
    while at < steps:
        out.append(at)
        at = max(at + 1, at * 5 // 4)
    return out


def _worst(period, w) -> np.ndarray:
    """Hours and MWh short on average from any step on, everything out in it."""
    lags = [*_lags(period.n), period.n]
    best = np.zeros((2, period.n))
    for a, b in zip(lags, lags[1:]):
        # From ``a`` to ``b`` steps after it as at ``a``, which is worse.
        ends = np.concatenate(
            [np.zeros((2, 1)), np.cumsum(period.short(a) * w, axis=1)], axis=1
        )
        at = np.arange(period.n)
        best += (
            ends[:, np.minimum(at + b, period.n)]
            - ends[:, np.minimum(at + a, period.n)]
        )
    return best.max(axis=1)


def _whole(inputs, k: int) -> tuple[np.ndarray, np.ndarray]:
    """The weights and the load of period ``k``."""
    _label, start, end = inputs.periods[k]
    load = np.asarray(inputs.residual, dtype=float)[start:end]
    return np.asarray(inputs.weights, dtype=float)[start:end], np.clip(load, 0.0, None)


def _of_period(inputs, areas, k: int, starts: bool, stop_event=None) -> tuple:
    """Period ``k`` whatever was drawn: ``(hours and MWh without storage, those from the worst start on, what counts
    roughly)``; without ``starts`` the second is every hour."""
    states = inputs.planned_states or ((1.0, inputs.planned_out),)
    span = slice(*inputs.periods[k][1:])
    w, load = _whole(inputs, k)
    whole = np.array([w.sum(), (w * load).sum()])
    exact, worst, roughly = np.zeros(2), whole, frozenset()
    for share, planned in states:
        try:
            period = _Period(inputs, areas, span, planned, stop_event)
            cells = period.cells()
            if cells > MAX_CELLS:
                raise _TooMuch
            exact = exact + share * (period.short() * w).sum(axis=1)
            roughly |= period.roughly
            if starts and len(states) == 1 and cells * len(_lags(period.n)) <= MAX_CELLS:  # fmt: skip
                worst = _worst(period, w)
        except _Stopped:
            raise
        except _TooMuch:
            return whole, whole, roughly | {EVERYTHING}
    return np.minimum(exact, whole), np.minimum(worst, whole), roughly


def figures(
    inputs,
    areas=(),
    *,
    counts=None,
    years: int = 0,
    error=ERROR,
    roughly=None,
    stop_event=None,
) -> list[np.ndarray]:
    """Per period ``(hours, MWh)`` that the mean over the horizon is not above:
    without storage; with ``counts``, short ones among ``years`` draws per
    period, what these allow where that is lower, which is too low with a chance
    of at most ``error``. ``roughly``: a set that takes the names
    of what counts on the unfavourable side; ``EVERYTHING`` where it is all, as in
    what is left once ``stop_event`` is set, ``STARTS`` where failed starts are why."""
    starts, limits = counts is not None, (MAX_CHAINS, MAX_LEVELS, MAX_CELLS, SUM_CELLS)
    # Generators that have to start fail when they are called: only what so few
    # short years allow is left.
    called = getattr(inputs, "starts", None) is not None
    out = []
    for k in range(len(inputs.periods)):
        # Each look and each stage of a study asks again. ``areas`` goes along so that no other gets its id.
        try:
            if called:
                raise _Stopped
            (end, worst, names), _areas = kept(
                inputs,
                ("joint outages", k, starts, *limits, *map(id, areas)),
                lambda k=k: (_of_period(inputs, areas, k, starts, stop_event), areas),
            )
        except _Stopped:
            w, load = _whole(inputs, k)
            end = worst = np.array([w.sum(), (w * load).sum()])
            names = {STARTS if called else EVERYTHING}
        if roughly is not None:
            roughly |= names
        if starts:
            allowed = [
                unfavourable_end(
                    counts[k], years, float(x), error / len(inputs.periods)
                )
                for x in worst
            ]
            end = np.minimum(end, allowed)
        out.append(end)
    return out
