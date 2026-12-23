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
MEASURE_CELLS = 4_000_000
MEASURE_DRAWS = 4000
MEASURE_SEED = 40
MEASURE_ROUNDS = 6
MEASURE_TOL = 0.01


@dataclass(frozen=True)
class Starts:
    """``sets``: ``((index in MCInputs.units, chance per start), ...)`` in the
    order they are called. ``blocked``: per set the share of the time a failed
    start takes it out, () before ``settled`` measured it."""

    sets: tuple = ()
    blocked: tuple = ()
    measured: dict = field(default_factory=dict, compare=False, repr=False)


def _with_rate(unit, q: float):
    from services.adequacy.mc import with_certain_outage

    other = replace(unit, q=q)
    # The mark is no field, so ``replace`` leaves it behind.
    return (
        with_certain_outage(other) if getattr(unit, "certain_outage", False) else other
    )


def _lowered(inputs, q, blocked):
    units = list(inputs.units)
    for (i, _p), x in zip(inputs.starts.sets, q):
        units[i] = _with_rate(units[i], float(x))
    model = replace(
        inputs.starts, blocked=tuple(float(x) for x in blocked), measured={}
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
    if not any(p > 0.0 for _i, p in model.sets):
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
    from services.adequacy import run_up

    # Marked units (``rare_outages``) are measured as they are without the mark.
    plain = replace(inputs, units=tuple(replace(u) for u in inputs.units), storage=())
    stated = np.array([float(plain.units[i].q) for i, _p in plain.starts.sets])
    repeats = without_stores(plain)
    q, blocked = stated, np.zeros(stated.size)
    for _ in range(MEASURE_ROUNDS):
        seen: dict = {}
        for share, x in run_up.copies(
            _lowered(plain, q, np.maximum(blocked, 1e-12)), repeats
        ):
            part: dict = {}
            draws = max(
                50, min(MEASURE_DRAWS, MEASURE_CELLS // max(x.residual.size, 1))
            )
            run(x, draws, MEASURE_SEED, part)
            for k, v in part.items():
                seen[k] = seen.get(k, 0.0) + share * v
        before = blocked
        # Of the time its other outages leave it.
        blocked = seen["blocked"] / np.maximum(seen["up"], 1e-300)
        q = np.clip(1.0 - (1.0 - stated) / (1.0 - blocked), 0.0, None)
        if np.all(np.abs(blocked - before) <= MEASURE_TOL * np.maximum(stated, 1e-9)):
            break
    return tuple(q), tuple(np.maximum(blocked, 1e-12))


def without_stores(inputs) -> int:
    """The repeats of a run-up that only the sets need: a repair is over by then."""
    from services.adequacy import run_up

    which = run_up.repeated(inputs)
    if not any(which):
        return 0
    shortest = min(
        run_up._hours(inputs, a, b) for (_, a, b), x in zip(inputs.periods, which) if x
    )
    repair = max(float(inputs.units[i].mttr_hours) for i, _p in inputs.starts.sets)
    return max(math.ceil(run_up.REPAIRS * repair / shortest), 1)


def above_rate(inputs, key=()) -> list[str]:
    """The sets whose failed starts alone are above their stated outage rate."""
    settled(inputs, key=key)
    model = inputs.starts
    if model is None or key not in model.measured:
        return []
    _q, blocked = model.measured[key]
    return [
        str(inputs.units[i].name)
        for (i, _p), b in zip(model.sets, blocked)
        if b > float(inputs.units[i].q) * (1 + MEASURE_TOL) and b > 1e-9
    ]


def notes(inputs, key=()) -> list[str]:
    names = above_rate(inputs, key)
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

        model = inputs.starts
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
        # The run-up on a stream of its own: the counted steps keep their numbers.
        self.rng, self.rng_before = (np.random.default_rng(x) for x in root.spawn(2))
        names = [str(inputs.units[i].name) for i, _p in model.sets]
        self.of_pocket = [
            np.flatnonzero([x in p.units for x in names]) for p in inputs.pockets
        ]
        self.running = self.blocked = None

    def start_block(self, first: int, last: int, run_up: int) -> None:
        self.counted = first + run_up
        shape = (self.p.size, self.draws)
        rng = self.rng_before if run_up else self.rng
        self.blocked = rng.random(shape) < self.at_start[:, None]
        # What the first step needs runs already.
        self.running = np.ones(shape, dtype=bool)

    def step(self, h: int, deficit):
        """``deficit`` (load less everything that is up) with the sets taken out
        that a failed start keeps away."""
        rng = self.rng if h >= self.counted else self.rng_before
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
        lost = mw * (here & self.blocked & ~now)
        if self.pockets is not None:
            for k, mine in enumerate(self.of_pocket):
                if mine.size:
                    self.pockets.own_t[k][h] -= lost[mine].sum(axis=0)
        self.running = now
        out = lost.sum(axis=0)
        self.down = ~self.up[h] | self.blocked
        self.held = self.blocked & self.up[h]
        self.blocked = self.blocked & (repaired >= self.repair[h])
        return deficit + out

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
                    & ~self.blocked[i]
                    & (self.running[i] != starting)
                    & (need - have > SHORTFALL_TOL)
                )
                if starting:
                    fails = take & (call[i] < self.p[i])
                    self.blocked[i] |= fails
                    take &= ~fails
                now[i] |= take
                have += self.mw[i, h] * take

    def count(self, seen: dict, weight: float) -> None:
        """Add the last step to ``seen``: weight x draws in which each set was
        down, held by a failed start, up otherwise, and the sum of all."""
        for key, x in (
            ("down", self.down.sum(axis=1)),
            ("blocked", self.held.sum(axis=1)),
            ("up", self.draws - (self.down & ~self.held).sum(axis=1)),
            ("hours", self.draws),
        ):
            seen[key] = seen.get(key, 0.0) + weight * x
