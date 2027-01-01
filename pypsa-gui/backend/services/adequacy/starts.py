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
* A set that failed to start is out for a repair (``Starts.repair``). A set
  that is not needed stops, and has to start again.
* The stated outage rate holds every outage except failed starts, which come on
  top, as NREL counts them (GK A2). A first simulation (``settled``) measures
  how long they keep each set away, which is where a run begins, and lowers the
  set's own outages by those it shares while running.
* Charging a battery is no call: any set that could run may do it, as before.
* Sets of one ``Group`` can fail together, at a start and while running, for a
  cause they share. The chance goes by how many sets a cause takes
  (``Group``), and is part of what each set has by itself, not on top. A cause
  found at a start keeps the sets it takes from starting, called or not; one
  that comes while running takes them out. Each set has a repair of its own.
* A row of the network that stands for several units (``CoptUnit.shares``) is as
  many sets: each unit has to start by itself.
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
#: The most steps of all repeats together that only the sets need: a year of hours.
STEPS = 8_760
#: The share of repairs that last longer than a run looks back for the causes that struck before it begins.
PAST_LEFT = 1e-6


@dataclass(frozen=True)
class Group:
    """Sets that can fail for a cause they share. ``members``: their places in
    ``Starts.sets``. ``starts`` and ``running``: ``((k, share), ...)``, the
    share of one set's failures that take k sets of the group, itself among
    them. Such a cause comes m / k x share x the chance of one set (m: the
    group's size) and takes any k of them alike. ``spared``: the members that never
    fail while running, so ``running`` is of the others."""

    members: tuple
    starts: tuple = ()
    running: tuple = ()
    spared: tuple = ()

    @property
    def failing(self) -> tuple:
        return tuple(k for k in self.members if k not in self.spared)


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
    order they are called, a unit as often as it has sets; ``unit``: per set its
    place among the units of its row, () when each row is one unit. ``blocked``: per set the share of the time a failed
    start takes it out, () before ``settled`` measured it. ``repair``: per set the hours a failed start takes it out,
    () where they are its unit's."""

    sets: tuple = ()
    unit: tuple = ()
    blocked: tuple = ()
    repair: tuple = ()
    groups: tuple = ()
    #: Per set the rate its shared causes while running go by, once ``settled``.
    running: tuple = ()
    #: The same sets at the worst values measured (``start_failures``), or None.
    high: object | None = None
    measured: dict = field(default_factory=dict, compare=False, repr=False)


def repair_hours(inputs) -> np.ndarray:
    """Per set the hours it is out after a failed start."""
    model = inputs.starts
    own = model.repair or [inputs.units[i].mttr_hours for i, _p in model.sets]
    return np.array([float(x) for x in own])


def _with_rate(unit, q: float):
    from services.adequacy.mc import with_certain_outage

    other = replace(unit, q=q)
    # The mark is no field, so ``replace`` leaves it behind.
    mark = getattr(unit, "certain_outage", False)
    return with_certain_outage(other, mark) if mark else other


def _by_row(model, x) -> np.ndarray:
    """``x`` per set, averaged over the sets of its row."""
    _rows, which = np.unique([i for i, _p in model.sets], return_inverse=True)
    x = np.asarray(x, dtype=float)
    return (np.bincount(which, x) / np.bincount(which))[which]


def _shared(model) -> np.ndarray:
    """Per set the share of its failures while running that others share."""
    return np.array(
        [
            sum(x for g in model.groups if k in g.failing for _k, x in g.running)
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
    """``inputs`` with the sets' own outages lowered so that these and the shared
    ones while running take each set out for its stated rate, and with the time
    its failed starts keep it away on top; ``inputs`` itself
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


def unmeasured(inputs):
    """``inputs`` for a fleet whose units fail at another rate than the one it was
    made from: its sets have to be measured again (``settled``)."""
    if inputs.starts is None:
        return inputs
    high = inputs.starts.high
    return replace(
        inputs,
        starts=replace(
            inputs.starts,
            high=None if high is None else replace(high, measured={}),
            measured={},
        ),
    )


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
    from services.adequacy.mc import without_certain_outages

    from services.adequacy.run_up import sets_at_once

    # What ``rare_outages`` brings about in every draw is measured without it.
    # Without the stores: they make a set start less often, not more.
    plain = without_certain_outages(inputs)
    plain = replace(
        plain,
        storage=(),
        pockets=tuple(replace(p, stores=()) for p in plain.pockets),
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
            draws = MEASURE_CELLS // max(x.residual.size * len(years), 1)
            left, seed = max(50, min(MEASURE_DRAWS, draws)), MEASURE_SEED
            at_once = sets_at_once(x, x.residual.size)
            while left > 0:
                run(_lowered(x, q, blocked), min(left, at_once), seed, part)
                left, seed = left - at_once, seed + 1
            for k, v in part.items():
                seen[k] = seen.get(k, 0.0) + share * v
        # Of the time its own outages leave it.
        up = np.maximum(seen["up"], 1e-300)
        away = _by_row(plain.starts, seen["struck"] / up)
        blocked = np.maximum(seen["blocked"] / up, 1e-12)
        goal = np.clip(1.0 - (1.0 - stated) / np.maximum(1.0 - away, 1e-12), 0.0, None)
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
    """The repeats of a run-up that only the sets need: the repair after a failed start is over by then. Everything
    else that takes a set out begins as it is in the long run (``Run._struck_before``). Together at most ``STEPS``: a
    longer repair then also begins at the share of the time that it takes (``Run.at_start``)."""
    from services.adequacy import run_up

    again = run_up._repeated_stretches(inputs)
    if not again:
        return 0
    shortest = min(run_up._hours(inputs, a, b) for *_, a, b in again)
    repair = float(repair_hours(inputs).max())
    most = max(STEPS // sum(b - a for *_, a, b in again), 1)
    return max(math.ceil(min(run_up.REPAIRS * repair / shortest, most)), 1)


def key(inputs) -> bytes:
    """What a stored result depends on of the sets; empty without any."""
    model = getattr(inputs, "starts", None)
    if model is None:
        return b""
    names = [str(inputs.units[i].name) for i, _p in model.sets]

    def said(m) -> str:
        sets = [(x, float(p)) for x, (_i, p) in zip(names, m.sets)]
        groups = [
            (
                [names[k] for k in g.members],
                g.starts,
                g.running,
                *([[names[k] for k in g.spared]] if g.spared else []),
            )
            for g in m.groups
        ]
        hours = [float(x) for x in m.repair]
        return repr((sets, groups, hours))  # repr-ok: hash key material

    both = [said(m) for m in (model, model.high) if m is not None]
    # On top of the stated rate, no longer a part of it.
    return ("\x16on top\x1f" + "\x1f".join(both)).encode()


#: How many generators ``made`` names, those that start most often first.
NAMED = 5


def made(inputs, seen: dict) -> dict | None:
    """How often each generator starts in a year of a simulation that ``count`` was asked in, so that a user can hold
    it against the log of the site; None where nothing was counted."""
    from services.adequacy.rare_outages import quoted

    model = inputs.starts
    if model is None or "called" not in seen:
        return None
    often = _by_row(model, seen["called"]) / np.maximum(
        _by_row(model, seen["there"]), 1e-300
    )
    per_year = {
        str(inputs.units[i].name): 8760.0 * float(x)
        for (i, _p), x in zip(model.sets, often)
    }
    order = sorted(per_year, key=per_year.get, reverse=True)
    said = ", ".join(f"{quoted([x])} {per_year[x]:,.0f}" for x in order[:NAMED])
    if len(order) > NAMED:
        said += f" and {len(order) - NAMED} more, which start less often"
    return {
        "per_year": per_year,
        "text": f"Starts a year in this simulation: {said}. The simulation stops a generator as soon as it isn't needed. Compare "
        "this with the log of your site: one that is kept running starts less often, so it fails to start less often "
        "too. Failed starts come on top of the outage rate of the generator.",
    }


def _mw(unit, steps: int) -> np.ndarray:
    """What the set gives when it runs, per step."""
    mw = np.full(steps, float(unit.capacity_mw))
    if getattr(unit, "capacity_series", None) is not None:
        mw = np.asarray(unit.capacity_series, dtype=float)
    if getattr(unit, "profile", None) is not None:
        mw = mw * np.asarray(unit.profile, dtype=float)
    return mw


def parts(inputs) -> np.ndarray:
    """``(sets, steps)``: the part of its row's MW that each set is, 0 for a unit
    that isn't built yet."""
    from services.adequacy.plant_chain import shares_at

    model, steps = inputs.starts, np.asarray(inputs.residual).size
    out = np.ones((len(model.sets), steps))
    for k, ((i, _p), j) in enumerate(zip(model.sets, model.unit)):
        if not getattr(inputs.units[i], "shares", ()):
            continue
        for _label, start, end in inputs.periods:
            shares = shares_at(inputs.units[i], start) or (1.0,)
            whole = math.fsum(shares)
            out[k, start:end] = shares[j] / whole if j < len(shares) else 0.0
    return out


class Run:
    """The sets' part of one hour loop, shared by ``mc._run_blocks`` and
    ``mc_zonal._run_zonal``. ``up``: unit index -> ``(H, draws)`` bool, the hours
    its own outages leave it, ``(H, units, draws)`` for a row of several units.
    ``pockets``: the ``mc._PocketRun``, or None."""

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
        units = model.unit or (0,) * len(model.sets)
        self.up = np.stack(  # (H, K, draws)
            [
                up[i] if up[i].ndim == 2 else up[i][:, j]
                for (i, _p), j in zip(model.sets, units)
            ],
            axis=1,
        )
        self.part = parts(inputs)
        self.mw = self.part * np.stack(
            [_mw(inputs.units[i], steps) for i, _p in model.sets]
        )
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
        again = {
            d: np.array(
                [
                    transition_probs(0.0, x, step_h=d).p_repair
                    for x in repair_hours(inputs)
                ]
            )[:, None]
            for d in repair
        }
        self.repair_start = [again[float(d)] for d in length]
        self.length = length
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
            mine = np.array(g.failing)
            fail = {}
            for d in repair if g.running else ():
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
            self.groups.append((mine, g, [fail.get(float(d), ()) for d in length]))
        self.of_group = {k: n for n, g in enumerate(model.groups) for k in g.members}
        # The run-up on a stream of its own: the counted steps keep their numbers.
        streams = [np.random.default_rng(x) for x in root.spawn(5)]
        self.rng, self.rng_before, self.shared, self.shared_before, self.past = streams
        names = [str(inputs.units[i].name) for i, _p in model.sets]
        self.of_pocket = [
            np.flatnonzero([x in p.units for x in names]) for p in inputs.pockets
        ]
        self.running = self.blocked = None
        # What all sets give together at most, per step, and that none runs (``_idle``).
        self.most = (np.maximum(self.mw, 0.0) * self.here[:, None]).sum(axis=0)
        self.none = np.zeros((self.p.size, self.draws), dtype=bool)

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
        for mine, _g, fails in self.groups:
            self._struck_before(mine, fails[first], self.repair[first][:, 0])

    def _struck_before(self, mine, chances, repaired) -> None:
        """The sets ``mine`` that causes of the past still keep out: they came at any step before, and each set has
        been repaired since with its own chance. The last one that took a set counts."""
        often = sum(x for _k, x in chances)
        if often <= 0.0:
            return
        slowest = float(repaired[mine].min())
        # A later cause takes a set again, too: what came before it doesn't count. So long repairs need no more causes.
        again = sum(x * k / mine.size for k, x in chances)
        steps = math.ceil(-math.log(PAST_LEFT) / min(max(slowest, again, 1e-12), 0.5))
        came = self.past.binomial(steps, min(often, 1.0), self.draws)
        draws = np.repeat(np.arange(self.draws), came)
        ago, which = (
            self.past.integers(steps, size=draws.size),
            self.past.random(draws.size),
        )
        for at in np.argsort(-ago, kind="stable"):
            k, v = _which(chances, float(which[at]) * often)
            sets = _partners(mine, k, v)
            left = (1.0 - repaired[sets]) ** float(ago[at])
            self.struck[sets, draws[at]] = self.past.random(len(sets)) < left

    def _strike(self, mine, chances, draw) -> None:
        for d in np.flatnonzero(draw < sum(x for _k, x in chances)):
            k, v = _which(chances, float(draw[d]))
            self.struck[_partners(mine, k, v), d] = True

    def step(self, h: int, deficit):
        """``deficit`` (load less everything that is up) with the sets taken out
        that a failed start keeps away."""
        rng = self.rng if self.counted[h] else self.rng_before
        call, repaired = rng.random((2, *self.blocked.shape))
        if self._idle(h, deficit):
            return self._none_called(h, deficit, repaired)
        mw = self.mw[:, h, None]
        here = self.up[h] & self.here[:, None] & (mw > 0.0)
        need = deficit + (mw * here).sum(axis=0)
        now = np.zeros_like(here)
        self.called = np.zeros(self.p.size)
        for k, mine in enumerate(self.of_pocket):
            if mine.size:
                lacks = self.pockets.must_give(k, h) + (mw * here)[mine].sum(axis=0)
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
        self.hit = self.struck & ~now & self.up[h]
        self.own = self.blocked & self.up[h]
        # What charges a battery is short of these too (``aside``).
        self.held = away & ~now & self.up[h]
        self.down = ~self.up[h] | (away & ~now)
        self.blocked = self.blocked & (repaired >= self.repair_start[h])
        if self.groups:
            self._shared_repairs(h)
        return deficit + out

    def _idle(self, h: int, deficit) -> bool:
        """Whether no draw calls a set at ``h``: the load is met without them all."""
        return float(deficit.max()) + self.most[h] <= 0.0 and not any(
            x.size for x in self.of_pocket
        )

    def _none_called(self, h: int, deficit, repaired):
        """``step`` for such an hour, with the same figures: most hours of a site with a grid."""
        self.called = np.zeros(self.p.size)
        self.running = self.none
        self.hit, self.own = self.struck & self.up[h], self.blocked & self.up[h]
        self.held = self.hit | self.own
        self.down = ~self.up[h] | self.held
        which, draw = np.nonzero(self.held)
        lost = (np.maximum(self.mw[:, h], 0.0) * self.here)[which]
        out = np.bincount(draw, lost, minlength=self.draws)
        self.blocked = self.blocked & (repaired >= self.repair_start[h])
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
                    self.called[i] += np.count_nonzero(take)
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
        _mine, group, _f = self.groups[self.of_group[i]]
        found = tuple((k, x / k) for k, x in group.starts)
        ends = 1.0 - sum(x for _k, x in group.starts)
        at = call / self.p[i]
        for d in np.flatnonzero(fails & (at >= ends)):
            v = float(at[d]) - ends
            fails[d] = False
            if v < sum(x for _k, x in found):
                k, v = _which(found, v)
                others = [int(x) for x in group.members if x != i]
                self.blocked[[i, *_partners(others, k - 1, v)], d] = True
        return fails

    def count(self, h: int, seen: dict, weight: float) -> None:
        """Add the last step ``h`` to ``seen``: weight x draws in which each set
        was down; taken out by a cause shared while running; blocked by a failed
        start, alone or with others; kept away by one (a set that runs goes on
        until it stops); not out by itself; and all of them. And how often it was
        started, over the weight x draws in which it is there."""
        for key, x in (
            ("down", self.down.sum(axis=1)),
            ("struck", self.hit.sum(axis=1)),
            ("blocked", self.own.sum(axis=1)),
            ("kept", (self.own & ~self.running).sum(axis=1)),
            ("up", self.up[h].sum(axis=1)),
            ("hours", self.draws),
            ("called", self.called / self.length[h]),
            ("there", self.draws * (self.mw[:, h] > 0.0)),
        ):
            seen[key] = seen.get(key, 0.0) + weight * x
