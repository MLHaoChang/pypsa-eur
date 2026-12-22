# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The shortfall of one set of units, from one common set of outage draws (P0).

``fleet_of`` builds the network with every offered unit in it, each a unit of its own with its own outage history,
and freezes it into the simulation's inputs once. A set of units is then a set of left-out ones: the same draws, so
two sets differ by their units only.

**The feeders of a must-stay-on bus.** Their outages are drawn with everything else, so what a battery behind them
is worth is simulated. A feeder that is out 0.5 % of the time for 72 h at a stretch makes the mean of the draws
swing by hours a year, though its expected value is known exactly (``critical_feeders.pocket_terms``). So the hours
the draws cut the bus off are taken out of each draw and the exact expectation is put back (a control variate): the
mean stays unbiased, and the range holds only what the simulation has to find out. It also gives a rare joint outage
of two feeders its exact expectation when no draw held one.

Not counted: load flow, common causes, planned outages, more than one investment period.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass

import numpy as np

from services.adequacy import critical_feeders as cf
from services.adequacy import mc
from services.adequacy.link_supply import assemble_fleet, fleet_side, loop_scope
from services.adequacy.lole_verdict import event_hours
from services.integrated_design import contracts as C
from services.integrated_design.search import Stopped

#: Draws times hours in one batch: 20,000 draws of a week, 384 of a year. Keeps a batch's arrays small.
CELLS_PER_BATCH = 20_000 * 168
#: With no shortfall in any draw the upper end takes three more events: the "rule of three" for a 95 % range.
UNSEEN_EVENTS = 3


class NotSupported(ValueError):
    """The network has something this first slice cannot judge; the message says what."""


@dataclass(frozen=True)
class Yearly:
    """Hours and MWh of shortfall a year over the draws, with the parts of the hours by cause."""

    mean: float
    low: float
    high: float
    batches: int
    draws: int
    eens: tuple[float, float, float]
    causes: tuple[C.Cause, ...]
    batch_means: tuple[float, ...]

    def mean_of(self, k: int) -> float:
        return math.fsum(self.batch_means[:k]) / k


@dataclass
class _Draws:
    """Per batch and draw: hours short, MWh short, hours short without the feeders (weighted, on the horizon)."""

    lole: list
    eue: list
    supply: list


class Fleet:
    """The frozen inputs, and which unit, store or feeder belongs to which candidate."""

    def __init__(
        self,
        inputs: mc.MCInputs,
        pockets: tuple[mc.PocketSpec, ...],
        members: Mapping[str, tuple[str, ...]],
        *,
        seed: int = 0,
        stop: Callable[[], bool] = lambda: False,
        notes: tuple[str, ...] = (),
    ):
        self.inputs = inputs
        self.pockets = pockets
        self.members = dict(members)
        self.seed, self.stop, self.notes = seed, stop, notes
        self.years = float(inputs.nyears)
        self.draws = max(1, CELLS_PER_BATCH // inputs.residual.size)
        self._index = {u.name: i for i, u in enumerate(inputs.units)}
        self._sampled: dict[C.UnitSet, _Draws] = {}
        self._cuts: dict[tuple, list] = {}

    def __call__(self, units: C.UnitSet, batches: int) -> Yearly:
        got = self._sampled.setdefault(units, _Draws([], [], []))
        out = {
            name
            for cid, names in self.members.items()
            for name in names[units.counts.get(cid, 0) :]
        }
        pockets = tuple(
            dataclasses.replace(
                p, feeders=tuple(f for f in p.feeders if f[0] not in out)
            )
            for p in self.pockets
        )
        for k in range(len(got.lole), batches):
            if self.stop():
                raise Stopped
            lole, eue = self._run(pockets, k, out)
            supply = self._run((), k, out)[0] if pockets else lole
            got.lole.append(lole)
            got.eue.append(eue)
            got.supply.append(supply)
        return self._yearly(got, pockets, batches)

    def _run(self, pockets, batch: int, out: set[str], inputs=None) -> tuple:
        return mc.simulate(
            dataclasses.replace(inputs or self.inputs, pockets=pockets),
            draws=self.draws,
            # Made anew for every call: the sampler spawns from it, so a kept one would give other draws.
            seed=np.random.SeedSequence(self.seed, spawn_key=(batch,)),
            exclude=frozenset(self._index[x] for x in out if x in self._index),
            exclude_storage=frozenset(out - set(self._index)),
        )

    def _cut(self, pockets, batch: int) -> tuple:
        """Per draw, the hours and MWh of the pockets cut off, their own supply left out: the same feeder paths on
        a site that has no other shortfall."""
        key = (tuple(p.feeders for p in pockets), batch)
        if key not in self._cuts:
            bare = dataclasses.replace(
                self.inputs,
                units=(),
                storage=(),
                residual=np.zeros_like(self.inputs.residual),
                pockets=(),
                planned_out=(),
                common_cause=(),
            )
            alone = tuple(dataclasses.replace(p, units=(), stores=()) for p in pockets)
            self._cuts[key] = self._run(alone, batch, set(), bare)
        return self._cuts[key]

    def _yearly(self, got: _Draws, pockets, batches: int) -> Yearly:
        zero = np.zeros(self.draws)
        cuts = [
            self._cut(pockets, k) if pockets else (zero, zero) for k in range(batches)
        ]
        cut_h = np.concatenate([c[0] for c in cuts])
        cut_e = np.concatenate([c[1] for c in cuts])
        exact_h, exact_e = cf.pocket_terms(
            [
                cf.Pocket([p.name], [], math.prod(f[1] for f in p.feeders), load=p.load)
                for p in pockets
            ],
            self.inputs.weights,
        )
        lole = np.concatenate(got.lole[:batches])
        supply = np.concatenate(got.supply[:batches])
        hours = self._range(lole - cut_h, exact_h, float(lole.max()))
        eue = np.concatenate(got.eue[:batches])
        # Hours with both: short without the feeders, and cut off. The union rule, draw by draw.
        both = np.clip(supply + cut_h - lole, 0.0, None)
        parts = {
            ("feeder",): self._range(lole - supply - cut_h, exact_h, None),
            ("supply",): self._range(supply - both, 0.0, None),
            ("feeder", "supply"): self._range(both, 0.0, None),
        }
        years = self.years
        return Yearly(
            *hours,
            batches=batches,
            draws=lole.size,
            eens=self._range(eue - cut_e, exact_e, None),
            causes=tuple(C.Cause(t, *v) for t, v in parts.items() if v[0] > 0),
            batch_means=tuple(
                (float(np.mean(a - c[0])) + exact_h) / years
                for a, c in zip(got.lole, cuts)
            ),
        )

    def _range(self, per_draw, exact: float, heaviest: float | None) -> tuple:
        """(mean, low, high) a year of ``exact`` plus the mean of ``per_draw``. ``heaviest``: the heaviest draw's
        hours; the upper end then holds at least one more such event, three when no draw had a shortfall."""
        mean, _, sem = mc._mean_ci(per_draw)
        value = max(0.0, exact + mean)
        low, high = max(0.0, value - 1.96 * sem), value + 1.96 * sem
        if heaviest is not None:
            event = event_hours(self.inputs.weights, per_draw.size, [heaviest]) or 0.0
            high = max(high, value + event * (1 if heaviest > 0 else UNSEEN_EVENTS))
        return value / self.years, low / self.years, high / self.years


def fleet_of(
    n, cfg, members: Mapping[str, tuple[str, ...]], *, seed: int = 0, stop=lambda: False
) -> Fleet:
    """``n`` with every offered unit in it (``members``: the component names per candidate, in the order they are
    added), frozen. Raises ``NotSupported`` for what this slice cannot judge."""
    from services.adequacy.eh_stages import _critical_pockets

    if len(getattr(n, "investment_periods", [])):
        raise NotSupported(
            "the project has several investment periods; this version judges one"
        )
    scope = loop_scope(n)
    inputs = assemble_fleet(n, scope, side=fleet_side(n, scope), cfg=cfg)
    if not inputs.nyears > 0:
        raise NotSupported("the modelled hours have no length")
    rows = scope.critical_feeders
    pockets = _critical_pockets(n, scope, inputs, cfg=cfg)
    specs = {s.name: s for s in cf.mc_pocket_specs(n, rows, pockets, inputs)}
    by_name = {str(r["name"]): r for r in rows}
    if any(r.get("chained") for r in rows):
        names = ", ".join(sorted(str(r["name"]) for r in rows if r.get("chained")))
        raise NotSupported(
            f"{names} feeds a must-stay-on bus through a bus without supply"
        )
    out = []
    for p in pockets:
        name = cf.mc_pocket_name(p)
        if name not in specs and p.bound:
            why = cf._why_bound(p)
            raise NotSupported(f"the outages in front of {name} cannot be drawn: {why}")
        out.append(
            specs.get(name)
            or mc.PocketSpec(
                name,
                tuple(
                    (f, float(by_name[f]["q"]), float(by_name[f]["mttr_hours"]))
                    for f in p.feeders
                ),
                np.asarray(p.load, dtype=float),
            )
        )
    # The scope's own note says that this view does not draw the feeders. This one does.
    notes = tuple(x for x in inputs.fleet_notes if x != scope.loop_note)
    return Fleet(inputs, tuple(out), members, seed=seed, stop=stop, notes=notes)
