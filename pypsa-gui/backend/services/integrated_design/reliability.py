# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The hours and the energy a year one set of units leaves the site short, from one common set of outage draws.

``fleet_of`` freezes the network with every offered unit in it, each with its own outages. A set of units is then a set
of left-out ones on the same draws, so two sets differ by their units only.

**The feeders of a must-stay-on bus** are drawn like every unit, so what stands behind them is simulated with them.

**A battery** is held: nothing in the project says that it starts by itself when something fails. The figure is that
without any battery, and the one with the full help of all of them stands beside it. What a held battery still does,
such as serving a part of the site that is cut off, lies between the two, so the range goes from the good end of the
one to the bad end of the other, and nothing is decided on a battery that may or may not help.

**The range** of a mean of draws is the gamma interval for weighted sums (Fay and Feuer, Statistics in Medicine 16,
1997), which holds with few events too. Under ten draws with a shortfall, one more event counts as the whole horizon.

**The storage** starts as the hours before leave it, where the modelled hours are repeated over the year
(``services.adequacy.run_up``). What that start can still change is in the range. A full year starts with full stores.
No load flow, one investment period.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from types import SimpleNamespace

import numpy as np
from scipy.stats import chi2

from services.adequacy import critical_feeders as cf
from services.adequacy import mc, run_up
from services.adequacy.link_supply import assemble_fleet, fleet_side, loop_scope
from services.integrated_design import contracts as C
from services.integrated_design import search as S

#: Under this many draws with a shortfall, the next one could be the worst there is.
FEW = 10
#: The chance of error at each end of a range, at a look and at the confirmation.
AT_A_LOOK, AT_THE_END = 0.005, 0.025
#: Names of the project in one sentence.
MOST_NAMED = 5
#: Draws times hours of one batch: 20,000 draws of a week. A longer horizon is drawn in more batches.
CELLS = 20_000 * 168


def named(names: Iterable) -> str:
    """Names from the project in a sentence: in quotes, five at most."""
    names = [f"“{x}”" for x in names]
    more = len(names) - MOST_NAMED
    if more > 0:
        return f"{', '.join(names[:MOST_NAMED])} and {more} more"
    return " and ".join(filter(None, (", ".join(names[:-1]), *names[-1:])))


class NotSupported(ValueError):
    """The network has something this engine cannot judge; each of ``args`` says one such thing. ``of_loads``: those that a load has
    to put right."""

    of_loads: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Sums:
    """One figure over some draws, in sums: two of them add up."""

    draws: int
    total: float
    squares: float
    heaviest: float
    short: int

    def __add__(self, other: Sums) -> Sums:
        return Sums(
            self.draws + other.draws,
            self.total + other.total,
            self.squares + other.squares,
            max(self.heaviest, other.heaviest),
            self.short + other.short,
        )


def sums_of(values: np.ndarray) -> Sums:
    return Sums(
        values.size,
        float(values.sum()),
        float((values**2).sum()),
        float(values.max(initial=0.0)),
        int((values > 0).sum()),
    )


@dataclass(frozen=True)
class Range:
    value: float
    low: float
    high: float


def range_of(sums: Sums, most: float, chance: float) -> Range:
    """The mean and its range, with the chance of error ``chance`` at each end. ``most``: what a draw can hold at the
    most."""
    mean, variance = sums.total / sums.draws, sums.squares / sums.draws**2
    low = 0.0
    if sums.total > 0:
        scale = variance / (2 * mean)
        low = scale * float(chi2.ppf(chance, mean / scale))
    one = (most if sums.short < FEW else sums.heaviest) / sums.draws
    scale = (variance + one**2) / (2 * (mean + one))
    high = scale * float(chi2.ppf(1 - chance, (mean + one) / scale))
    return Range(mean, min(low, mean), max(mean, min(high, most)))


@dataclass(frozen=True)
class Figure:
    """One figure a year: with every battery held, which counts, and with the help of all of them. ``matters``: whether
    the batteries changed it in some draw."""

    held: Range
    helped: Range
    matters: bool

    @property
    def low(self) -> float:
        """The good end: that of the figure with the help."""
        return min(self.helped.low, self.held.low)


@dataclass(frozen=True)
class Yearly:
    """Hours short and MWh not supplied, a year."""

    hours: Figure
    energy: Figure
    draws: C.Draws
    #: The same two figures of the critical load, when every other load is switched off before it.
    critical: tuple[Figure, Figure] | None = None
    #: The run-up where nobody can tell how full the storage starts: the ranges cover empty and full storage.
    start_unknown: run_up.Plan | None = None


def _unknown(plan: run_up.Plan | None) -> bool:
    return plan is not None and (plan.shortened or not plan.refills)


def _first_unknown(plans) -> run_up.Plan | None:
    """The one to name: a level that does not settle before a run-up that was cut."""
    return min(filter(_unknown, plans), key=lambda p: p.refills, default=None)


class Fleet:
    """The frozen inputs, and which unit, store, park or feeder belongs to which candidate."""

    def __init__(
        self,
        inputs: mc.MCInputs,
        members: Mapping[str, tuple[str, ...]],
        *,
        demand_mwh: float,
        seed: int = 0,
        stopped: Callable[[], bool] = lambda: False,
        a_look: int = S.DRAWS_A_LOOK,
        confirming: int = S.CONFIRMING_DRAWS,
        behind: Mapping[str, str] | None = None,
        others: Mapping[str, np.ndarray] | None = None,
        critical_mwh: float = 0.0,
        undrawn: tuple[str, ...] = (),
        full_help: bool = True,
    ):
        """``behind``: the must-stay-on bus (the name of its pocket) that each park behind a feeder stands at.
        ``others``: MW of the loads that are not critical, per hour, in each pocket by its name and in the whole site
        ("") where the critical load (``critical_mwh`` a year) needs figures of its own. ``undrawn``: the loads that
        can stand behind a link whose outages are not drawn. ``full_help``: the figure with the batteries is the best
        case, in which each helps whenever load is short. False where it is the one that counts: a battery that would
        need a control then does not help a grid connection in service."""
        self._help = True if full_help else None
        self.others, self.critical_mwh = others, critical_mwh
        self.undrawn = undrawn
        self.behind = dict(behind or {})
        self.inputs, self.members = inputs, dict(members)
        self.seed, self.stopped = seed, stopped
        self.a_look, self.confirming = a_look, confirming
        self.years = float(inputs.nyears)
        #: What a draw can hold at the most, over the horizon: every hour, and the whole demand.
        self.most = (math.fsum(inputs.weights), demand_mwh * self.years)
        self._unit = {u.name: i for i, u in enumerate(inputs.units)}
        self._stores = frozenset(s.name for s in inputs.storage)
        # The same for every set, or they would not have the same draws: room for the longest run-up of any of them.
        room = run_up.draws_at_once(inputs, None, run_up.most_repeats(inputs))
        self._batch = max(1, min(a_look, CELLS // inputs.residual.size, room))
        self._found: dict[tuple, tuple[Sums, Sums]] = {}
        self._last: tuple = (None, None)

    def look(self, units: C.UnitSet, looks: int) -> Yearly:
        """The figures of a set after ``looks`` looks: the draws of the earlier ones and as many new ones."""
        parts = [(self.seed, k) for k in range(looks)]
        return self._yearly(units, parts, self.a_look, AT_A_LOOK, S.LOOKS)

    def confirm(self, units: C.UnitSet) -> Yearly:
        """The figures of a set on draws no look has used, by a seed of their own."""
        return self._yearly(
            units, [(self.seed + 1, 0)], self.confirming, AT_THE_END, looks=1
        )

    def _yearly(self, units, parts, draws: int, chance: float, looks: int) -> Yearly:
        out = frozenset(
            name
            for cid, names in self.members.items()
            for name in names[units.counts.get(cid, 0) :]
        )

        plans = []

        def figures(critical: bool, all_mwh: float) -> tuple[Figure, Figure]:
            held = self._summed(out | self._stores, parts, draws, critical)
            helped = self._summed(out, parts, draws, critical)
            mosts = self.most[0], all_mwh
            best = [
                self._a_year(x, most, chance)
                for x, most in zip(helped, mosts, strict=True)
            ]
            plan = self._plan(out, critical)
            plans.append(plan)
            if _unknown(plan):
                # Nobody can tell how full the stores start: the range covers empty and full ones.
                full = self._summed(out, parts, draws, critical, full=True)
                ends = [
                    self._a_year(x, most, chance)
                    for x, most in zip(full, mosts, strict=True)
                ]
                best = [
                    Range(x.value, min(x.low, y.low), max(x.high, y.high))
                    for x, y in zip(best, ends, strict=True)
                ]
            elif plan is not None:
                more = [
                    math.fsum(x[k] for x in plan.left.values()) / self.years
                    for k in (0, 1)
                ]
                best = [
                    Range(x.value, x.low, max(x.high, min(x.high + y, m / self.years)))
                    for x, y, m in zip(best, more, mosts, strict=True)
                ]
            return tuple(
                Figure(self._a_year(a, most, chance), x, a != b)
                for a, b, x, most in zip(held, helped, best, mosts, strict=True)
            )

        return Yearly(
            *figures(False, self.most[1]),
            C.Draws(draws * len(parts), parts[0][0], 1 - 2 * chance * looks, looks),
            None
            if self.others is None
            else figures(True, self.critical_mwh * self.years),
            _first_unknown(plans),
        )

    def start_unknown(self) -> run_up.Plan | None:
        """``Yearly.start_unknown`` with every offered unit there."""
        loads = (False,) if self.others is None else (False, True)
        return _first_unknown([self._plan(frozenset(), x) for x in loads])

    def _a_year(self, sums: Sums, most: float, chance: float) -> Range:
        got = range_of(sums, most, chance)
        return Range(*(x / self.years for x in dataclasses.astuple(got)))

    def _summed(
        self, out: frozenset[str], parts, draws: int, critical: bool, full: bool = False
    ) -> tuple[Sums, Sums]:
        found = [self._part(out, part, draws, critical, full) for part in parts]
        hours, energy = found[0]
        for h, e in found[1:]:
            hours, energy = hours + h, energy + e
        return hours, energy

    def _part(
        self,
        out: frozenset[str],
        part,
        draws: int,
        critical: bool = False,
        full: bool = False,
    ) -> tuple[Sums, Sums]:
        """The draws of one look, or of the confirmation, kept: two sets that differ by a battery only have the same
        figures without batteries. ``full``: the storage starts full."""
        key = out, part, critical, full
        if key not in self._found:
            hours = energy = Sums(0, 0.0, 0.0, 0.0, 0)
            for k in range(math.ceil(draws / self._batch)):
                if self.stopped():
                    raise S.Stopped
                size = min(self._batch, draws - k * self._batch)
                h, e = self._draw(out, (*part, k), size, critical, full)
                hours, energy = hours + sums_of(h), energy + sums_of(e)
            self._found[key] = hours, energy
        return self._found[key]

    def _draw(
        self,
        out: frozenset[str],
        stream: tuple[int, int, int],
        size: int,
        critical: bool,
        full: bool = False,
    ) -> tuple:
        """Hours and MWh short of each draw. ``critical``: with the critical load alone, on the same outages."""
        seed, *key = stream
        try:
            return mc.simulate(
                self._site(out, critical),
                draws=size,
                # Made anew for every call: the sampler spawns from it, so a kept one would give other draws.
                seed=np.random.SeedSequence(seed, spawn_key=key),
                initial_soc_frac=1.0 if full else None,
                **self._of(out),
            )
        except mc.BatchStopped as exc:
            raise S.Stopped from exc

    def _of(self, out: frozenset[str]) -> dict:
        """What the simulation leaves out for ``out``, how the batteries help, and the stop."""
        return {
            "exclude": frozenset(self._unit[x] for x in out if x in self._unit),
            "exclude_storage": out & self._stores,
            "battery_help": self._help,
            "stop_event": SimpleNamespace(is_set=self.stopped),
        }

    def _plan(self, out: frozenset[str], critical: bool) -> run_up.Plan | None:
        """The run-up that ``_draw`` has for ``out``."""
        try:
            return mc.run_up_plan(self._site(out, critical), **self._of(out))
        except mc.BatchStopped as exc:
            raise S.Stopped from exc

    def _site(self, out: frozenset[str], critical: bool) -> mc.MCInputs:
        """The inputs without the parks and feeders in ``out``. The last ones are kept, with the run-up worked out on
        them."""
        if self._last[0] != (out, critical):
            inputs = self.inputs
            parks = [inputs.vre_profiles[x] for x in out if x in inputs.vre_profiles]
            made = dataclasses.replace(
                inputs,
                # What a park gives is taken off the load beforehand, so one that is not there gives it back.
                residual=np.sum([inputs.residual, *parks], axis=0)
                - (self.others[""] if critical else 0.0),
                pockets=tuple(self._without(p, out, critical) for p in inputs.pockets),
            )
            self._last = (out, critical), made
        return self._last[1]

    def _without(
        self, p: mc.PocketSpec, out: frozenset[str], critical: bool
    ) -> mc.PocketSpec:
        """The pocket without the feeders in ``out``, and with the load that the parks in ``out`` would have covered.
        ``critical``: with its critical load alone."""
        there = [k for k, f in enumerate(p.feeders) if f[0] not in out]
        parks = [
            self.inputs.vre_profiles[x]
            for x, name in self.behind.items()
            if name == p.name and x in out
        ]
        load = np.sum([p.load, *parks], axis=0)
        if critical:
            load = np.maximum(load - self.others.get(p.name, 0.0), 0.0)
        # Every list with one entry for each feeder.
        lists = {
            x: tuple(found[k] for k in there)
            for x in ("feeders", "feeder_mw", "back_mw", "back_eff")
            if (found := getattr(p, x, ()))
        }
        return dataclasses.replace(p, load=load, **lists)


def fleet_of(
    n,
    cfg,
    members: Mapping[str, tuple[str, ...]],
    *,
    demand_mwh: float,
    batteries_fail: bool,
    loads: Mapping[str, np.ndarray] | None = None,
    critical: frozenset[str] = frozenset(),
    island: Mapping | None = None,
    **options,
) -> Fleet:
    """``n`` with every offered unit in it (``members``: the component names per candidate, in the order they are
    added), frozen. ``demand_mwh``: its electrical demand a year. ``batteries_fail``: the simulation makes a battery
    smaller by the share of the time it is out and never takes it away. That is no best case, so where the help of the
    batteries only stands beside the figure they do not fail. ``loads``: MW per hour of each electrical load of the
    site, whose feeders are drawn like those of a must-stay-on bus. ``critical``: those that need figures of their own,
    none when no goal asks for them. ``island``: the settings for running without the grid, which can
    say how large one machine of a row is. Raises ``NotSupported`` for what this engine cannot
    judge."""
    from services.adequacy.copt import must_take_generators

    if len(getattr(n, "investment_periods", [])):
        raise NotSupported("The design cannot be worked out for a site in stages yet.")
    loads = loads or {}
    n, scope, undrawn = _fed(n, cfg, loads, island)
    side = fleet_side(n, scope)
    offered = {x for names in members.values() for x in names}
    parks = must_take_generators(side)
    inputs = assemble_fleet(
        n, scope, side=side, vre_assets=parks, cfg=cfg, island=island
    )
    if not inputs.nyears > 0:
        raise NotSupported("The modelled hours have no length, so there is no year.")
    if not batteries_fail:
        whole = tuple(dataclasses.replace(s, q=0.0) for s in inputs.storage)
        inputs = dataclasses.replace(inputs, storage=whole)
    pockets, behind, buses = _pockets(n, scope, inputs, cfg)
    inputs = dataclasses.replace(inputs, pockets=pockets)
    others = None
    if critical:
        rest = {x: mw for x, mw in loads.items() if x not in critical}
        others = {"": sum(rest.values(), np.zeros_like(inputs.residual))} | {
            name: sum(
                (mw for x, mw in rest.items() if str(n.loads.at[x, "bus"]) in there),
                np.zeros_like(inputs.residual),
            )
            for name, there in buses.items()
        }
    fleet = Fleet(
        inputs,
        members,
        demand_mwh=demand_mwh,
        behind=behind,
        others=others,
        undrawn=undrawn,
        full_help=not batteries_fail,
        **options,
    )
    feeders = {f[0] for p in inputs.pockets for f in p.feeders}
    known = {*fleet._unit, *fleet._stores, *inputs.vre_profiles, *feeders}
    if lost := offered - known:
        raise NotSupported(
            f"The simulation does not know what {named(sorted(lost))} adds. Take that out of what may be built, and start again."
        )
    return fleet


def _fed(n, cfg, loads: Iterable[str], island=None):
    """``n`` with every bus of a load marked as one that must stay on, so that the outages of its feeders are drawn;
    what the simulation takes in; and the loads whose feeders cannot be drawn, when the project's own marks stand."""
    from services.adequacy.copt import must_take_generators
    from services.adequacy.eh_study import critical_buses

    scope = loop_scope(n)
    marked = set(critical_buses(n))
    rest = tuple(x for x in loads if str(n.loads.at[x, "bus"]) not in marked)
    if not rest:
        return n, scope, ()
    every = n.copy()
    every.buses["eh_critical"] = every.buses.index.isin(
        marked | {str(n.loads.at[x, "bus"]) for x in rest}
    )
    wider = loop_scope(every)
    if set(wider.excluded_buses) == set(scope.excluded_buses):
        side = fleet_side(every, wider)
        drawn = assemble_fleet(
            every,
            wider,
            side=side,
            vre_assets=must_take_generators(side),
            cfg=cfg,
            island=island,
        )
        try:
            _pockets(every, wider, drawn, cfg)
            # The study writes into the rows of a scope, and what it wrote once it leaves out the next time.
            return every, loop_scope(every), ()
        except NotSupported:
            pass
    return n, scope, rest


def _pockets(n, scope, inputs, cfg) -> tuple[tuple[mc.PocketSpec, ...], dict[str, str], dict[str, set[str]]]:  # fmt: skip
    """Every must-stay-on bus behind feeders, with their outages drawn, the pocket of each park at one, and the buses of each. The certificate
    adds those with nothing of their own by a formula; here they are drawn too, so that a set with and one without a battery there compare."""
    from services.adequacy.eh_stages import _critical_pockets

    rows = {str(r["name"]): r for r in scope.critical_feeders}
    chained = sorted(x for x, r in rows.items() if r.get("chained"))
    if chained:
        raise NotSupported(
            f"{named(chained)} feeds a must-stay-on bus through a bus without supply, so its outages cannot be drawn. "
            "Connect the must-stay-on bus directly to a bus that has supply, and start again."
        )
    pockets = _critical_pockets(n, scope, inputs, cfg=cfg)
    specs = {
        s.name: s
        for s in cf.mc_pocket_specs(n, scope.critical_feeders, pockets, inputs)
    }
    out, behind, whys, of_loads = [], {}, [], set()
    names = {u.name for u in inputs.units}, {s.name for s in inputs.storage}
    for p in pockets:
        name = cf.mc_pocket_name(p)
        if name in specs:
            out.append(specs[name])
            continue
        live = [f for f in p.feeders if rows[f]["model"] != cf.NO_CAPACITY]
        unknown = [f for f in live if rows[f].get("q") is None]
        units, stores, missing = cf._carried_supply(n, p, *names)
        load = np.asarray(p.load, dtype=float)
        if (load < 0).any():
            why = f"{named([name])} takes less than 0 MW in some hours. Enter a load of at least 0."
            whys.append(why)
            of_loads.add(why)
            continue
        parks = [x for x in missing if x in inputs.vre_profiles]
        # What a park gives is off the load of the whole site beforehand, so it is off the load of its bus too.
        left = load - np.sum([np.zeros_like(load), *(inputs.vre_profiles[x] for x in parks)], axis=0)  # fmt: skip
        if parks and not unknown and (left < 0).any():
            whys.append(
                f"{named(parks)} can give more than {named([name])} takes. The power it sends out from {named(parks)} "
                f"through {named(p.feeders)} cannot be simulated yet. Connect {'it' if len(parks) == 1 else 'them'} to the main bus of the site, and start again."
            )
            continue
        if unknown or set(missing) - set(parks) or (p.bound and not missing):
            why = (
                f"{named(unknown)} has no failure data. Enter its failure rate and repair time"
                if unknown
                else "the simulation does not know every unit behind it. Connect those units to the main bus of the site"
            )
            whys.append(
                f"The outages of {named(p.feeders)}, in front of {named([name])}, cannot be drawn: {why}."
            )
            continue
        behind |= dict.fromkeys(parks, name)
        out.append(
            mc.PocketSpec(
                name,
                tuple(
                    (f, float(rows[f]["q"]), float(rows[f]["mttr_hours"])) for f in live
                )
                # Without one that carries anything the bus is on its own in every hour.
                or ((p.feeders[0], 0.0, 1.0),),
                left,
                units=tuple(units),
                stores=tuple(stores),
                feeder_mw=tuple(p.feeder_mw[f] for f in live or p.feeders[:1])
                if p.feeder_mw
                else (),
            )
        )
    if whys:
        exc = NotSupported(*whys)
        exc.of_loads = frozenset(of_loads)
        raise exc
    buses = {
        cf.mc_pocket_name(p): {*map(str, p.buses), *map(str, p.pocket_buses)}
        for p in pockets
    }
    return tuple(out), behind, buses
