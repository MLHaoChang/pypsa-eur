# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
How often the feeders of a bus without supply of its own interrupt it, worked
out exactly (integrated design, issue 04).

Such a bus is not simulated: its hours are a closed form
(``critical_feeders.compose``), since a rare outage would mostly never be drawn.
So is its count here. The feeders run the chains the simulation runs
(``mc.transition_probs``), independent of each other. An interruption begins in
a step when the bus is short there and was not in the step before:

    P(short now) - P(short now and in the step before)

over every combination of feeders out. That holds with a load or feeder sizes
that change by the hour, when all feeders must be out and when, say, two of
three are needed. The step before the first one of a modelled week is the week's
last, as in the simulation.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from services.adequacy import run_up
from services.adequacy.outage_frequency import ALL_LOAD, CUT_FIRST, CUT_LAST

#: As ``critical_feeders``: more feeders than this are not gone through.
MAX_FEEDERS = 12
#: Combinations x steps worked out at a time, 8 bytes each and three arrays of them.
MAX_CELLS = 1 << 22


@dataclass(frozen=True)
class Feeders:
    """``links``: per feeder ``(name, q, mttr_hours, MW per step or None)``, None
    where its size is not known and any one of them carries the load. ``critical``:
    MW per step of ``load`` that is critical."""

    name: str
    links: tuple
    load: np.ndarray
    critical: np.ndarray | None = None

    def __post_init__(self):
        if not self.links or len(self.links) > MAX_FEEDERS:
            raise ValueError(
                f"{self.name}: {len(self.links)} feeders; 1 to {MAX_FEEDERS} can be "
                "worked out"
            )


def closed_form(pockets, rows, critical=None) -> tuple[list, list]:
    """``(Feeders, names of the buses that have none)`` of the
    ``critical_feeders.Pocket``s that are not simulated. None for a bus whose hours
    are only an upper bound: a unit or battery of its own could split one
    interruption into several. ``critical``: ``{pocket name: MW per step}``."""
    from services.adequacy.critical_feeders import mc_pocket_name

    mttr = {str(r["name"]): r.get("mttr_hours") for r in rows}
    out, left = [], []
    for p in pockets:
        if p.sampled:
            continue
        name = mc_pocket_name(p)
        # A feeder that carries nothing, or without a rate, counts as out.
        live = [
            f
            for f in p.feeders
            if f in p.q and (not p.feeder_mw or p.feeder_mw[f].any())
        ]
        if (
            p.bound
            or p.unmet is not None
            or p.only_out is not None
            or not live
            or len(live) > MAX_FEEDERS
            or any(p.q[f] > 0 and mttr.get(f) is None for f in live)
        ):
            left.append(name)
            continue
        out.append(
            Feeders(
                name,
                tuple(
                    (
                        f,
                        float(p.q[f]),
                        float(mttr.get(f) or 1.0),
                        p.feeder_mw[f] if p.feeder_mw else None,
                    )
                    for f in live
                ),
                np.clip(np.asarray(p.load, dtype=float), 0.0, None),
                None if critical is None else critical.get(name),
            )
        )
    return out, left


def _missing(x: Feeders, steps: slice) -> tuple[np.ndarray, np.ndarray]:
    """``(probability, MW missing in each of steps)`` of each combination of feeders
    out, feeder ``j`` out where bit ``j`` is set."""
    n, load = len(x.links), np.asarray(x.load, dtype=float)[steps]
    which = np.arange(1 << n)
    prob = np.ones(1 << n)
    carried = np.zeros((1 << n, load.size))
    for j, (_, q, _, mw) in enumerate(x.links):
        out = (which >> j & 1).astype(bool)
        prob *= np.where(out, q, 1.0 - q)
        carried[~out] += np.inf if mw is None else np.asarray(mw, dtype=float)[steps]
    return prob, np.maximum(load - carried, 0.0)


def _short(x: Feeders, steps: slice, missing) -> dict:
    """Per subject ``(combinations, steps)``: short or not (``outage_frequency``)."""
    from services.adequacy.mc import SHORTFALL_TOL

    out = {ALL_LOAD: missing > SHORTFALL_TOL}
    if x.critical is not None:
        crit = np.asarray(x.critical, dtype=float)[steps]
        other = np.maximum(np.asarray(x.load, dtype=float)[steps] - crit, 0.0)
        out[CUT_LAST] = (crit > 0) & (missing > other + SHORTFALL_TOL)
        out[CUT_FIRST] = (crit > 0) & out[ALL_LOAD]
    return out


def _kinds(x: Feeders, hours: int) -> tuple[np.ndarray, dict]:
    """The probability of each combination and per subject ``(kinds, which)``: every
    different column of ``_short`` and the one each step has. 12 feeders are 4,096
    combinations, too many to keep for three years of steps in MW."""
    size = max(MAX_CELLS >> len(x.links), 1)
    packed: dict = {}
    for a in range(0, hours, size):
        steps = slice(a, a + size)
        prob, missing = _missing(x, steps)
        for subject, short in _short(x, steps, missing).items():
            packed.setdefault(subject, []).append(np.packbits(short, axis=0))
    out = {}
    for subject, parts in packed.items():
        kinds, which = np.unique(
            np.concatenate(parts, axis=1), axis=1, return_inverse=True
        )
        kinds = np.unpackbits(kinds, axis=0, count=prob.size).astype(bool)
        out[subject] = kinds, which.ravel()
    return prob, out


def _step_on(x: Feeders, weight: np.ndarray, dt: float | None) -> np.ndarray:
    """The chance ``weight`` of each combination, one step of ``dt`` hours later."""
    from services.adequacy.mc import transition_probs

    kw = {} if dt is None else {"step_h": dt}
    for j, (name, q, mttr, _) in enumerate(x.links):
        if q <= 0.0:
            continue
        t = transition_probs(q, mttr, name=str(name), **kw)
        a = weight.reshape(-1, 2, 1 << j)  # axis 1: feeder j in, out
        weight = np.stack(
            [
                a[:, 0] * (1.0 - t.p_fail) + a[:, 1] * t.p_repair,
                a[:, 0] * t.p_fail + a[:, 1] * (1.0 - t.p_repair),
            ],
            axis=1,
        ).ravel()
    return weight


def before_each(inputs) -> np.ndarray:
    """The step before each step of ``mc.MCInputs``: that of the run-up a count
    has (``run_up.behind``)."""
    behind = run_up.behind(inputs, 1, run_up.SPAN)
    counted = run_up.extend(inputs, 1, alone=run_up.SPAN)
    at = np.flatnonzero(run_up.counted(counted))
    return behind[at - 1]


def per_period(inputs, feeders) -> dict:
    """``{period: {subject: (interruptions, hours)}}`` in the period's weights.
    Interruptions of several buses add up, which counts one that they share
    more than once: never too few. The hours are those with any bus short."""
    w = np.asarray(inputs.weights, dtype=float)
    length = np.ones(w.size) if inputs.step_h is None else np.asarray(inputs.step_h)
    before = before_each(inputs)
    starts: dict = {}
    supplied: dict = {}
    for x in feeders:
        prob, kinds_of = _kinds(x, w.size)
        for subject, (kinds, which) in kinds_of.items():
            chance = prob @ kinds
            pairs = np.stack([which[before], which, length[before]])
            different, back = np.unique(pairs, axis=1, return_inverse=True)
            both = np.array(
                [
                    _step_on(
                        x,
                        prob * kinds[:, int(a)],
                        None if inputs.step_h is None else float(dt),
                    )
                    @ kinds[:, int(b)]
                    for a, b, dt in different.T
                ]
            )[back.ravel()]
            new = np.maximum(chance[which] - both, 0.0)
            starts[subject] = starts.get(subject, 0.0) + new
            supplied[subject] = supplied.get(subject, 1.0) * (1.0 - chance[which])
    return {
        label: {
            s: (
                float(np.sum((w / length * starts[s])[a:b])),
                float(np.sum((w * (1.0 - supplied[s]))[a:b])),
            )
            for s in starts
        }
        for label, a, b in inputs.periods
    }
