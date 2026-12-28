"""
Supply that reaches no load in an hour can still charge a store (E4-38).

While a connection is shut, a supply behind it gives the loads nothing
(``connected``). It fills the stores on its own side all the same, and what is
in them counts once the connection opens. ``asides`` finds, per bus, which
supplies reach which stores in the hours in which they reach no load, and
``Run`` charges those stores after each step of a study.

A store charged this way reaches no load in that hour either (else the supply
would), so it gives nothing then and the order within the step does not
matter. Like everywhere in the study, a connection is open or shut and its size
is not read. An import Link charges with what the grid behind it has left in the
step: after its own loads, what it offers the loads of the hub and what its own
stores take. A grid that is not simulated always has enough, as elsewhere.
"""

from __future__ import annotations

import dataclasses

import numpy as np

from services.adequacy.supply_reach import reach_through

__all__ = ["Aside", "Run", "asides"]


@dataclasses.dataclass(frozen=True, eq=False)
class Aside:
    """The supplies on one bus: ``units`` by name (their ``CoptUnit.aside`` is
    the MW), ``netted`` ``(name, MW per hour)`` without outages of their own,
    and ``stores``: the hours in which they reach each store and no load."""

    units: tuple[str, ...]
    netted: tuple[tuple[str, np.ndarray], ...]
    stores: dict[str, np.ndarray]

    @property
    def hours(self) -> np.ndarray:
        return np.logical_or.reduce([*self.stores.values()])

    def without(self, name: str) -> Aside:
        """The same without one of ``netted``."""
        kept = tuple(x for x in self.netted if x[0] != name)
        return dataclasses.replace(self, netted=kept)

    def at(self, index) -> Aside:
        """The same on the steps ``index`` (``run_up.extend``)."""
        return dataclasses.replace(
            self,
            netted=tuple((name, mw[index]) for name, mw in self.netted),
            stores={name: when[index] for name, when in self.stores.items()},
        )

    def key(self) -> bytes:
        """What a study's fingerprint reads of it."""
        said = [name.encode() + b"\x1f" for name in self.units]
        said += [name.encode() + mw.tobytes() for name, mw in self.netted]
        said += [name.encode() + when.tobytes() for name, when in self.stores.items()]
        return b"\x1e".join(said)


def asides(n, seen, units, netted, stores) -> tuple[Aside, ...]:
    """``units``: ``(name, bus)``. ``netted``: ``(name, bus, MW per hour)`` at
    full output. ``stores``: ``(name, bus)``."""
    stores = list(stores)
    if seen is None or not stores:
        return ()
    paths: dict[str, dict] = {}
    found: dict[str, tuple[list, list]] = {}
    for name, bus in units:
        found.setdefault(str(bus), ([], []))[0].append(str(name))
    for name, bus, mw in netted:
        found.setdefault(str(bus), ([], []))[1].append((str(name), mw))
    out = []
    for bus, (names, given) in found.items():
        counted = seen.at(bus)
        if counted is None:
            continue
        reached = {}
        for store, at in stores:
            if str(at) not in paths:
                ways = [{w: mw > 0 for w, mw in b.items()} for _name, b in seen.ways]
                paths[str(at)] = reach_through(n, ways, [str(at)])
            when = paths[str(at)][bus] & ~counted
            if when.any():
                reached[str(store)] = when
        if not reached:
            continue
        given = [
            (name, np.where(counted, 0.0, np.asarray(mw, dtype=float)))
            for name, mw in given
        ]
        kept = tuple(x for x in given if (x[1] > 0).any())
        if names or kept:
            out.append(Aside(tuple(names), kept, reached))
    # Whoever reaches the fewest stores fills them first, so that the others' power is left for the rest.
    return tuple(sorted(out, key=lambda a: len(a.stores)))


class Run:
    """The charging behind shut connections in one batch of draws. ``sinks`` go
    to the samplers (``_sample_capacity``'s ``aside``), which add each unit's MW
    while it is up."""

    def __init__(self, inputs, H: int, draws: int, grids=()):  # noqa: N803
        # An import Link of a grid area is a piece of its own: (area, ratio).
        self.of, self.grid = [], []
        for a in inputs.aside:
            rest = a
            for k, links in enumerate(grids):
                for link, ratio in links:
                    units = tuple(x for x in rest.units if x == f"link:{link}")
                    firm = tuple(x for x in rest.netted if x[0] == link)
                    if units or firm:
                        self.of.append(dataclasses.replace(a, units=units, netted=firm))
                        self.grid.append((k, ratio))
                        rest = dataclasses.replace(
                            rest,
                            units=tuple(x for x in rest.units if x not in units),
                            netted=tuple(x for x in rest.netted if x[0] != link),
                        )
            if rest.units or rest.netted:
                self.of.append(rest)
                self.grid.append(None)
        place = {}
        for i, u in enumerate(inputs.units):
            place.setdefault(u.name, i)
        self.sinks = tuple(
            (
                frozenset(place[x] for x in a.units if x in place),
                np.repeat(
                    sum((mw for _name, mw in a.netted), np.zeros(H))[:, None],
                    draws,
                    axis=1,
                ),
            )
            for a in self.of
        )
        self.when = np.logical_or.reduce(
            [np.zeros(H, bool), *(a.hours for a in self.of)]
        )
        self.sets = [()] * len(self.of)

    def without_failed_starts(self, inputs, calls) -> None:
        """A set that a failed start keeps away charges nothing either.
        ``calls``: the ``starts.Run`` of the same draws, one step ahead."""
        self.calls = calls
        sets = [(k, i, inputs.units[i]) for k, (i, _p) in enumerate(inputs.starts.sets)]
        self.sets = [
            [
                (k, u.aside * calls.part[k])
                for k, i, u in sets
                if i in names and getattr(u, "aside", None) is not None
            ]
            for names, _mw in self.sinks
        ]

    def start_block(self, names, p_nom, e_nom, eff_s, eff_d) -> None:
        """``names``: the block's stores in the order of the arrays."""
        self.arrays = p_nom, e_nom, eff_s, eff_d
        self.reached = [
            [(i, a.stores[x]) for i, x in enumerate(names) if x in a.stores]
            for a in self.of
        ]

    def before(self, h: int, soc):
        """What ``charge`` wants to know of the stores before the step."""
        return soc.copy() if self.when[h] and soc.size else None

    def takes_from_grids(self, h: int) -> bool:
        """Whether an import Link charges a store in step ``h``."""
        return any(g is not None and a.hours[h] for a, g in zip(self.of, self.grid))

    def charge(self, h: int, dt: float, was, soc, spare=()) -> None:
        """Add to ``soc`` what is stored in step ``h``, within the power the
        step has left of each store. ``spare``: per grid area the MWh it still
        has, or None without a limit."""
        from services.adequacy.mc_zonal import _charge_only

        if was is None:
            return
        p_nom, e_nom, eff_s, eff_d = self.arrays
        left = p_nom[:, None] * dt - np.maximum(soc - was, 0.0) / eff_s[:, None]
        left = np.maximum(left, 0.0)
        for (_units, mw), reached, sets, grid in zip(
            self.sinks, self.reached, self.sets, self.grid
        ):
            rows = np.array([i for i, when in reached if when[h]], dtype=int)
            if not rows.size:
                continue
            level, power = soc[rows], left[rows]
            gives = mw[h]
            for j, own in sets:
                gives = gives - own[h] * self.calls.held[j]
            gives = gives * dt
            k, ratio = (None, None) if grid is None else (grid[0], grid[1][h])
            if k is not None and spare and spare[k] is not None:
                # Shut: 0, also of a grid that always has enough.
                has = spare[k] * ratio if ratio > 0.0 else 0.0
                gives = np.minimum(gives, has)
            _charge_only(gives, level, power, e_nom[rows], eff_s[rows], eff_d[rows])
            if k is not None and spare and spare[k] is not None and ratio > 0.0:
                took = (left[rows] - power).sum(axis=0)
                spare[k] = np.maximum(spare[k] - took / ratio, 0.0)
            soc[rows], left[rows] = level, power
