# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-40: gensets that fail to start.

A set that stands still has to start when it is called, and it can fail to. An
outage rate that takes a set out at any hour, called or not, spreads those
failures over the year; in truth they come when the load needs the set.

* Everything that does not start is used first: must-take, imports, other
  units. Sets that run go on, then the next ones are started in the order of
  the fleet until the need is covered. Each start fails with the set's chance,
  and the next set is tried in the same step. Batteries give last.
* A set that failed to start is out for a repair like after any outage. A set
  that is not needed stops, and has to start again.
* The stated outage rate stays the total (``settled``): a first simulation
  measures the share of the time failed starts take a set out, and its other
  outages are lowered by that much.
* Charging a battery is no call: any set that could run may do it, as before.
* Sets of one ``Group`` can fail together, at a start and while running, for a
  cause they share. The chance goes by how many sets a cause takes
  (``Group``), and is part of each set's own rate, not on top of it. A cause
  found at a start keeps the sets it takes from starting, called or not; one
  that comes while running takes them out. Each set has a repair of its own.
* The random numbers are the sets' own (``_KEY``): with a chance of 0 every
  draw is what it was, bit for bit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np

#: The spawn key the starts' streams sit under, as ``mc._POCKET_STREAM_KEY``.
_KEY = 0x0FEED40
#: The first simulation (``settled``): steps x draws, the most draws, its seed,
#: how often it is repeated at most, and by which share of a set's stated rate
#: two in a row may differ in the end.
MEASURE_CELLS = 8_000_000
MEASURE_DRAWS = 4000
MEASURE_SEED = 40
MEASURE_ROUNDS = 6
MEASURE_TOL = 0.01
#: How many of the repeated hours it counts in a row.
MEASURE_REPEATS = 20


#: How many sets one failure event takes, by group size: ``{sets in the group:
#: {sets it takes: share of the events}}``, as (mean, upper 95 % end), the rest
#: of the events takes one. Idaho National Laboratory, CCF Parameter
#: Estimations, 2020 Update, INL/EXT-21-62940 rev. 1, emergency diesel
#: generators (https://nrcoe.inl.gov/publicdocs/CCF/ccfparamest2020rev1.pdf):
#: fail to start p. 381 and 382, fail to run p. 387 and 388.
SHARED_STARTS = {
    2: {2: (0.00828, 0.0216)},
    3: {2: (0.00466, 0.0125), 3: (0.00268, 0.00876)},
    4: {2: (0.00377, 0.00978), 3: (0.00225, 0.007), 4: (0.0012, 0.00468)},
    5: {
        2: (0.00354, 0.00832),
        3: (0.00246, 0.00651),
        4: (0.00131, 0.00433),
        5: (0.000349, 0.00179),
    },
    6: {
        2: (0.00255, 0.0063),
        3: (0.00211, 0.00555),
        4: (0.00141, 0.00426),
        5: (0.000682, 0.00268),
        6: (0.00025, 0.00133),
    },
    7: {
        2: (0.00248, 0.00566),
        3: (0.00195, 0.00479),
        4: (0.00152, 0.00407),
        5: (0.000959, 0.00301),
        6: (0.00038, 0.00166),
        7: (7.22e-05, 0.000412),
    },
    8: {
        2: (0.00201, 0.00475),
        3: (0.00147, 0.00384),
        4: (0.00128, 0.00351),
        5: (0.001, 0.00299),
        6: (0.000578, 0.0021),
        7: (0.0002, 0.00103),
        8: (0.000109, 0.000629),
    },
}
SHARED_RUNNING = {
    2: {2: (0.0138, 0.0332)},
    3: {2: (0.011, 0.0243), 3: (0.00348, 0.0113)},
    4: {2: (0.00706, 0.0162), 3: (0.00455, 0.012), 4: (0.00154, 0.00599)},
    5: {
        2: (0.00552, 0.0121),
        3: (0.0042, 0.00999),
        4: (0.00215, 0.00642),
        5: (0.00043, 0.00221),
    },
    6: {
        2: (0.00401, 0.00916),
        3: (0.00344, 0.00824),
        4: (0.00243, 0.00653),
        5: (0.00107, 0.00385),
        6: (0.000308, 0.00165),
    },
    7: {
        2: (0.00359, 0.00773),
        3: (0.00284, 0.00657),
        4: (0.00235, 0.00578),
        5: (0.00148, 0.00425),
        6: (0.000539, 0.00222),
        7: (8.67e-05, 0.000495),
    },
    8: {
        2: (0.003, 0.00663),
        3: (0.00218, 0.00532),
        4: (0.00198, 0.00498),
        5: (0.0016, 0.00433),
        6: (0.000887, 0.00296),
        7: (0.000279, 0.00138),
        8: (0.000132, 0.000761),
    },
}


def shares(table: dict, size: int, *, high: bool) -> tuple:
    """``Group.starts`` or ``Group.running`` for ``size`` sets. An event that
    takes k sets is a failure of each of the k, so the share of one set's
    failures is k x the share of the events, over all of them. The source ends
    at eight: a larger group gets the shares of eight."""
    row = table.get(min(int(size), max(table)), {})
    events = {k: x[int(high)] for k, x in row.items()}
    failures = 1.0 + sum((k - 1) * x for k, x in events.items())
    return tuple((k, k * x / failures) for k, x in events.items())


@dataclass(frozen=True)
class Group:
    """Sets that can fail for a cause they share. ``members``: their places in
    ``Starts.sets``. ``starts`` and ``running``: ``((k, share), ...)``, the
    share of one set's failures that take k sets of the group, itself among
    them. Such a cause comes m / k x share x the chance of one set (m: the
    group's size) and takes any k of them alike."""

    members: tuple
    starts: tuple = ()
    running: tuple = ()


def _partners(others, k: int, v: float) -> list:
    """The ``k`` of ``others`` that ``v`` in [0, 1) picks, every choice alike."""
    others, picked = list(others), []
    at = min(int(v * math.comb(len(others), k)), math.comb(len(others), k) - 1)
    while k:
        first = others.pop(0)
        with_it = math.comb(len(others), k - 1)
        if at < with_it:
            picked.append(first)
            k -= 1
        else:
            at -= with_it
    return picked


def _which(shares_, v: float) -> tuple:
    """``(k, the rest of v in [0, 1))`` for ``v`` below the sum of the shares."""
    for k, share in shares_:
        if v < share:
            return k, v / share
        v -= share
    return shares_[-1][0], 1.0 - 1e-12


@dataclass(frozen=True)
class Starts:
    """``sets``: ``((index in MCInputs.units, chance per start), ...)`` in the
    order they are called. ``blocked``: per set the share of the time a failed
    start takes it out, () before ``settled`` measured it."""

    sets: tuple = ()
    blocked: tuple = ()
    groups: tuple = ()
    #: Per set the rate its shared causes while running go by, once ``settled``.
    running: tuple = ()
    #: The same sets at the worst values measured (``start_failures``), or None.
    high: object | None = None
    measured: dict = field(default_factory=dict, compare=False, repr=False)


def _with_rate(unit, q: float):
    from services.adequacy.mc import with_certain_outage

    other = replace(unit, q=q)
    # The mark is no field, so ``replace`` leaves it behind.
    return (
        with_certain_outage(other) if getattr(unit, "certain_outage", False) else other
    )


def _shared(model) -> np.ndarray:
    """Per set the share of its failures while running that others share."""
    return np.array(
        [
            sum(x for g in model.groups if k in g.members for _k, x in g.running)
            for k in range(len(model.sets))
        ]
    )


def _lowered(inputs, q, blocked):
    """``inputs`` with the outages of ``q`` for the sets, a part of them shared."""
    units, odds = list(inputs.units), []
    for (i, _p), x, shared in zip(inputs.starts.sets, q, _shared(inputs.starts)):
        odds.append(float(x) / (1.0 - float(x)) / (1.0 - shared))
        units[i] = _with_rate(units[i], float(x))
    model = replace(
        inputs.starts,
        blocked=tuple(float(x) for x in blocked),
        running=tuple(x / (1.0 + x) for x in odds),
        measured={},
    )
    return replace(inputs, units=tuple(units), starts=model)


def settled(inputs, run=None, *, key=(), stop_event=None):
    """``inputs`` with the sets' own outages lowered so that these and the failed
    starts together take each set out for its stated rate; ``inputs`` itself
    without sets. ``run(inputs, draws, seed, seen)`` simulates (default: this
    fleet alone) and adds what ``Run.count`` measures to ``seen``.

    Measured once per fleet (``Starts.measured``) and ``key``: a study that
    takes a unit out or adds a load asks for the same sets."""
    from services.adequacy.run_up import kept

    model = inputs.starts
    if model is None or model.blocked:
        return inputs
    if not any(p > 0.0 for _i, p in model.sets) and not any(
        x for g in model.groups for _k, x in g.running
    ):
        return kept(inputs, ("starts", key), lambda: replace(inputs, starts=None))
    if key not in model.measured:
        model.measured[key] = _measure(inputs, run or _alone(stop_event))
    q, blocked = model.measured[key]
    return kept(inputs, ("starts", key), lambda: _lowered(inputs, q, blocked))


def _alone(stop_event):
    from services.adequacy import mc

    def run(inputs, draws, seed, seen):
        mc._run_blocks(
            inputs, draws=draws, seed=seed, starts_seen=seen, stop_event=stop_event
        )

    return run


def _measure(inputs, run) -> tuple:
    """``(q, blocked)`` per set: the rate of its other outages, and the share of
    the time its own failed starts take it out."""
    # Marked units (``rare_outages``) are measured as they are without the mark.
    # Without the stores: they make a set start less often, not more.
    plain = replace(
        inputs,
        units=tuple(replace(u) for u in inputs.units),
        storage=(),
        pockets=tuple(replace(p, stores=()) for p in inputs.pockets),
    )
    stated = np.array([float(plain.units[i].q) for i, _p in plain.starts.sets])
    years = _in_a_row(plain)
    # The shared part of a set's outages goes up and down with its own part, so
    # each round goes only that much of the way.
    way = 1.0 - _shared(plain.starts)
    q, blocked = stated * way, np.full(stated.size, 1e-12)
    for _ in range(MEASURE_ROUNDS):
        seen: dict = {}
        for share, x in years:
            part: dict = {}
            draws = MEASURE_CELLS // max(x.residual.size, 1)
            run(
                _lowered(x, q, blocked),
                max(50, min(MEASURE_DRAWS, draws)),
                MEASURE_SEED,
                part,
            )
            for k, v in part.items():
                seen[k] = seen.get(k, 0.0) + share * v
        # Of the time its other outages leave it.
        up = np.maximum(seen["up"], 1e-300)
        away, blocked = seen["held"] / up, np.maximum(seen["blocked"] / up, 1e-12)
        goal = np.clip(1.0 - (1.0 - stated) / (1.0 - away), 0.0, None)
        moved = way * (goal - q)
        q = q + moved
        if np.all(np.abs(moved) <= MEASURE_TOL * np.maximum(stated, 1e-9)):
            break
    return tuple(q), tuple(blocked)


def _in_a_row(inputs) -> list:
    """``run_up.copies`` with more of the repeated hours counted: once the sets
    have forgotten the start, each repeat measures as well as the last. Where
    maintenance makes them differ only the last one is what it stands for."""
    from services.adequacy import run_up

    first = without_stores(inputs)
    if not first or inputs.planned_states:
        return run_up.copies(inputs, first)
    more = MEASURE_REPEATS - 1
    x = run_up.extend(inputs, first + more)
    weights, before = np.array(x.weights), []
    for begin, start in x.run_up:
        size = (start - begin) // (first + more)
        hours = weights[start : start + size] / (more + 1)
        weights[begin + size * first : start + size] = np.tile(hours, more + 1)
        before.append((begin, begin + size * first))
    return [(1.0, replace(x, weights=weights, run_up=tuple(before)))]


def without_stores(inputs) -> int:
    """The repeats of a run-up that only the sets need: a repair is over by then."""
    from services.adequacy import run_up

    again = run_up._repeated_stretches(inputs)
    if not again:
        return 0
    shortest = min(run_up._hours(inputs, a, b) for *_, a, b in again)
    repair = max(float(inputs.units[i].mttr_hours) for i, _p in inputs.starts.sets)
    return max(math.ceil(run_up.REPAIRS * repair / shortest), 1)


def key(inputs) -> bytes:
    """What a stored result depends on of the sets; empty without any."""
    model = getattr(inputs, "starts", None)
    if model is None:
        return b""
    names = [str(inputs.units[i].name) for i, _p in model.sets]

    def said(m) -> str:
        sets = [(x, float(p)) for x, (_i, p) in zip(names, m.sets)]
        groups = [
            ([names[k] for k in g.members], g.starts, g.running) for g in m.groups
        ]
        return repr((sets, groups))  # repr-ok: hash key material

    both = [said(m) for m in (model, model.high) if m is not None]
    return ("\x16" + "\x1f".join(both)).encode()


def above_rate(inputs, key=()) -> list[str]:
    """The sets whose failed starts alone are above their stated outage rate."""
    model = inputs.starts
    if model is None or key not in model.measured:
        return []
    _q, blocked = model.measured[key]
    return [
        str(inputs.units[i].name)
        for (i, _p), b in zip(model.sets, blocked)
        if b > float(inputs.units[i].q) * (1 + MEASURE_TOL) and b > 1e-9
    ]


def notes(inputs) -> list[str]:
    """What a simulation of ``inputs`` has to say about its sets."""
    model = inputs.starts
    if model is None or not model.measured:
        return []
    names = above_rate(inputs, next(reversed(model.measured)))
    if not names:
        return []
    from services.adequacy.rare_outages import quoted

    one = len(names) == 1
    return [
        f"Failed starts alone take {quoted(names)} out for longer than the stated "
        f"outage {'rate' if one else 'rates'}. The simulation counts the failed "
        "starts and no other outages, so it is above what was entered."
    ]


def _mw(unit, steps: int) -> np.ndarray:
    """What the set gives when it runs, per step."""
    mw = np.full(steps, float(unit.capacity_mw))
    if getattr(unit, "capacity_series", None) is not None:
        mw = np.asarray(unit.capacity_series, dtype=float)
    if getattr(unit, "profile", None) is not None:
        mw = mw * np.asarray(unit.profile, dtype=float)
    return mw


class Run:
    """The sets' part of one hour loop, shared by ``mc._run_blocks`` and
    ``mc_zonal._run_zonal``. ``up``: unit index -> ``(H, draws)`` bool, the hours
    its own outages leave it. ``pockets``: the ``mc._PocketRun``, or None."""

    def __init__(self, inputs, up, draws, seed, *, exclude=frozenset(), pockets=None):
        from services.adequacy.mc import transition_probs
        from services.adequacy.run_up import counted

        model = inputs.starts
        self.counted = counted(inputs)
        steps = np.asarray(inputs.residual).size
        self.draws = int(draws)
        self.inputs, self.pockets = inputs, pockets
        self.here = np.array([i not in exclude for i, _p in model.sets])
        self.p = np.array([p for _i, p in model.sets], dtype=float)
        self.up = np.stack([up[i] for i, _p in model.sets], axis=1)  # (H, K, draws)
        self.mw = np.stack([_mw(inputs.units[i], steps) for i, _p in model.sets])
        self.at_start = np.array(model.blocked or [0.0] * self.p.size)
        length = (
            np.ones(steps)
            if inputs.step_h is None
            else np.asarray(inputs.step_h, float)
        )
        repair = {
            float(d): np.array(
                [
                    transition_probs(
                        0.0, inputs.units[i].mttr_hours, step_h=float(d)
                    ).p_repair
                    for i, _p in model.sets
                ]
            )[:, None]
            for d in np.unique(length)
        }
        self.repair = [repair[float(d)] for d in length]
        base = (
            seed
            if isinstance(seed, np.random.SeedSequence)
            else np.random.SeedSequence(seed)
        )
        root = np.random.SeedSequence(
            entropy=base.entropy, spawn_key=(*base.spawn_key, _KEY)
        )
        self.groups = []
        for g in model.groups:
            mine = np.array(g.members)
            fail = {}
            for d in repair:
                rate = np.mean(
                    [
                        transition_probs(
                            model.running[k] if model.running else 0.0,
                            inputs.units[model.sets[k][0]].mttr_hours,
                            step_h=d,
                        ).p_fail
                        for k in mine
                    ]
                )
                fail[d] = tuple(
                    (k, mine.size / k * x * rate) for k, x in g.running if x > 0.0
                )
            self.groups.append((mine, g, [fail[float(d)] for d in length]))
        self.of_group = {
            int(k): n for n, (mine, _g, _f) in enumerate(self.groups) for k in mine
        }
        # The run-up on a stream of its own: the counted steps keep their numbers.
        streams = [np.random.default_rng(x) for x in root.spawn(4)]
        self.rng, self.rng_before, self.shared, self.shared_before = streams
        names = [str(inputs.units[i].name) for i, _p in model.sets]
        self.of_pocket = [
            np.flatnonzero([x in p.units for x in names]) for p in inputs.pockets
        ]
        self.running = self.blocked = None

    def start_block(self, first: int) -> None:
        """At the first step of each stretch: nothing carries over to it."""
        run_up = not self.counted[first]
        shape = (self.p.size, self.draws)
        rng = self.rng_before if run_up else self.rng
        self.blocked = rng.random(shape) < self.at_start[:, None]
        # What the first step needs runs already, unless a failed start keeps it away.
        self.running = ~self.blocked
        # What a shared cause took out while running.
        self.struck = np.zeros(shape, dtype=bool)
        if self.groups:
            rng = self.shared_before if run_up else self.shared
            draw = rng.random((len(self.groups), self.draws))
            for n, (mine, _g, fails) in enumerate(self.groups):
                # As many as are under repair at any time.
                lasts = 1.0 / float(self.repair[first][mine].mean())
                self._strike(
                    mine, tuple((k, x * lasts) for k, x in fails[first]), draw[n]
                )

    def _strike(self, mine, chances, draw) -> None:
        for d in np.flatnonzero(draw < sum(x for _k, x in chances)):
            k, v = _which(chances, float(draw[d]))
            self.struck[_partners(mine, k, v), d] = True

    def step(self, h: int, deficit):
        """``deficit`` (load less everything that is up) with the sets taken out
        that a failed start keeps away."""
        rng = self.rng if self.counted[h] else self.rng_before
        call, repaired = rng.random((2, *self.blocked.shape))
        mw = self.mw[:, h, None]
        here = self.up[h] & self.here[:, None] & (mw > 0.0)
        need = deficit + (mw * here).sum(axis=0)
        now = np.zeros_like(here)
        for k, mine in enumerate(self.of_pocket):
            if mine.size:
                lacks = self.pockets.lacks(k, h) + (mw * here)[mine].sum(axis=0)
                self._cover(mine, lacks, h, here, now, call)
        self._cover(range(self.p.size), need, h, here, now, call)
        away = self.struck | self.blocked
        lost = mw * (here & away & ~now)
        if self.pockets is not None:
            for k, mine in enumerate(self.of_pocket):
                if mine.size:
                    self.pockets.own_t[k][h] -= lost[mine].sum(axis=0)
        self.running = now
        out = lost.sum(axis=0)
        self.held = away & ~now & self.up[h]
        self.own = self.blocked & self.up[h]
        self.down = ~self.up[h] | self.held
        self.blocked = self.blocked & (repaired >= self.repair[h])
        if self.groups:
            self._shared_repairs(h)
        return deficit + out

    def _shared_repairs(self, h: int) -> None:
        rng = self.shared if self.counted[h] else self.shared_before
        repaired = rng.random(self.struck.shape)
        self.struck &= repaired >= self.repair[h]
        draw = rng.random((len(self.groups), self.draws))
        for n, (mine, _g, fails) in enumerate(self.groups):
            if fails[h]:
                self._strike(mine, fails[h], draw[n])

    def _cover(self, which, need, h, here, now, call) -> None:
        """Runs sets of ``which`` until they give ``need``: those that run first,
        then the others, each start with its chance to fail."""
        from services.adequacy.mc import SHORTFALL_TOL

        have = sum((self.mw[i, h] * now[i] for i in which), np.zeros(self.draws))
        for starting in (False, True):
            for i in which:
                take = (
                    here[i]
                    & ~now[i]
                    & ~self.struck[i]
                    & (self.running[i] != starting)
                    & (need - have > SHORTFALL_TOL)
                )
                if starting:
                    take &= ~self.blocked[i]
                    fails = take & (call[i] < self.p[i])
                    if i in self.of_group and fails.any():
                        fails = self._shared_starts(i, fails, call[i])
                    self.blocked[i] |= fails
                    take &= ~self.blocked[i]
                now[i] |= take
                have += self.mw[i, h] * take

    def _shared_starts(self, i: int, fails, call):
        """Of the failed starts of set ``i`` those of its own; the others keep
        every set their cause takes from starting. Any of the k sets a cause
        takes can be the one that finds it, so each finds one in k of them: then
        the sets hit add up to the failed starts the sets have."""
        mine, group, _f = self.groups[self.of_group[i]]
        found = tuple((k, x / k) for k, x in group.starts)
        ends = 1.0 - sum(x for _k, x in group.starts)
        at = call / self.p[i]
        for d in np.flatnonzero(fails & (at >= ends)):
            v = float(at[d]) - ends
            fails[d] = False
            if v < sum(x for _k, x in found):
                k, v = _which(found, v)
                others = [int(x) for x in mine if x != i]
                self.blocked[[i, *_partners(others, k - 1, v)], d] = True
        return fails

    def count(self, seen: dict, weight: float) -> None:
        """Add the last step to ``seen``: weight x draws in which each set was
        down; held by a failed start or a shared cause; blocked by a failed
        start of its own; not down for any other reason; and all of them."""
        for key, x in (
            ("down", self.down.sum(axis=1)),
            ("held", self.held.sum(axis=1)),
            ("blocked", self.own.sum(axis=1)),
            ("up", self.draws - (self.down & ~self.held).sum(axis=1)),
            ("hours", self.draws),
        ):
            seen[key] = seen.get(key, 0.0) + weight * x
