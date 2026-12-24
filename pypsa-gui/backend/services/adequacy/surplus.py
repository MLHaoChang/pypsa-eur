"""
The hours in which adding supply and demand up hides a shortfall (E4-38).

The outage simulation has no network: it adds all supply and all demand up.
That is right as long as no supply has power to spare that only some loads can
use. GK A2 (14): take the loads that some supplies can reach, and every supply
that reaches none but these. If those supplies together can give more than the
loads need, what they have to spare covers, on paper, a shortfall elsewhere.
Otherwise adding up is right, and nothing is said, whatever way the
connections carry.

The supplies count at full size and stores at full power, since an outage only
takes from what there is to spare. A store counts as somewhere the spare power
could go, in the hours in which it can be charged.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable

import numpy as np

from services.adequacy.supply_reach import reach_through

__all__ = ["Hidden", "Spare", "Supply", "charge_hours", "hidden_hours"]

#: Load sets tried for one state of the connections. Beyond it every hour of
#: that state counts as one that may hide something.
MOST_SETS = 4096


@dataclasses.dataclass(frozen=True, eq=False)
class Supply:
    name: str
    bus: str
    mw: np.ndarray  # per hour, at full size
    store: bool = False


@dataclasses.dataclass(frozen=True, eq=False)
class Hidden:
    """``hours`` that may hide a shortfall, the most MW of it, and what does
    not reach what in the most of them, to follow "no open connection"."""

    hours: np.ndarray
    mw: np.ndarray
    phrase: str

    @property
    def note(self) -> str:
        from services.adequacy.connected import time_steps

        return (
            f"No open connection {self.phrase} in {time_steps(self.hours)}. All supply is added up as if there were "
            "one, so the real shortfall can be higher than the one shown. Join the parts, or study each one on its own."
        )


@dataclasses.dataclass(frozen=True, eq=False)
class Spare:
    """What ``hidden_hours`` reads of a study, kept for a run with pockets."""

    hours: int
    ways: tuple
    wants: tuple
    supplies: tuple
    charged: dict[str, np.ndarray]

    def hidden(self, pockets=()) -> Hidden | None:
        return hidden_hours(
            self.hours,
            self.ways,
            self.wants,
            [_held_back(s, pockets, self.supplies) for s in self.supplies],
            self.charged,
        )


def _held_back(supply: Supply, pockets, supplies) -> Supply:
    """``supply`` in a run with ``pockets`` (``mc.PocketSpec``): the units and
    stores of one give together at most its own load and what its Links take
    back to the hub (E4-28), each its share of that."""
    for p in pockets:
        inside = {*p.units, *p.stores}
        if supply.name not in inside or not p.back_mw:
            continue
        own = sum(s.mw for s in supplies if s.name in inside)
        most = np.asarray(p.load, dtype=float) + sum(p.back_mw)
        part = np.divide(most, own, out=np.ones(len(own)), where=own > most)
        return dataclasses.replace(supply, mw=supply.mw * part)
    return supply


def _opened(ways) -> dict[tuple[str, str], np.ndarray]:
    edges: dict[tuple[str, str], np.ndarray] = {}
    for branch in ways:
        for way, when in branch.items():
            edges[way] = edges.get(way, False) | when
    return edges


def charge_hours(n, ways, supplies: Iterable[Supply], counts) -> dict[str, np.ndarray]:
    """``{store: hours in which some supply has an open path to it}``, of the
    hours ``counts(bus)`` in which it counts (None: all); in the others it is
    an ``aside.Aside``. A store that can be charged is itself a supply to the
    next one."""
    supplies = list(supplies)
    stores = [s for s in supplies if s.store]
    paths = {bus: reach_through(n, ways, [bus]) for bus in {s.bus for s in stores}}
    gives = {s.bus for s in supplies if not s.store and (s.mw > 0).any()}
    when_on = {bus: True if (on := counts(bus)) is None else on for bus in gives}
    out = {s.name: np.zeros(len(n.snapshots), dtype=bool) for s in stores}
    changed = True
    while changed:
        changed = False
        for s in stores:
            full = [t.bus for t in stores if t is not s and out[t.name].any()]
            when = np.logical_or.reduce(
                [
                    out[s.name],
                    *(paths[s.bus][bus] & on for bus, on in when_on.items()),
                    *(paths[s.bus][bus] for bus in full),
                ]
            )
            if (when != out[s.name]).any():
                out[s.name], changed = when, True
    return out


def hidden_hours(
    n_hours: int,
    ways,
    wants,
    supplies: Iterable[Supply],
    charged: dict[str, np.ndarray],
) -> Hidden | None:
    """``wants``: ``(load, bus, MW per hour)``. ``supplies``: those the study
    counts, 0 MW in the hours in which they reach no load that needs power.
    ``charged``: the hours in which a store can be charged, also some of those."""
    supplies = [s for s in supplies if (s.mw > 0).any()]
    wants = [w for w in wants if (w[2] > 0).any()]
    if not supplies or not wants:
        return None
    sinks = [
        *((name, bus, mw, mw > 0) for name, bus, mw in wants),
        *(
            (s.name, s.bus, np.zeros(len(s.mw)), charged[s.name])
            for s in supplies
            if s.store
        ),
    ]
    edges = _opened(ways)
    hours = np.zeros(n_hours, dtype=bool)
    most = np.zeros(n_hours)
    found: dict[str, int] = {}
    rows = (
        np.array([*edges.values()]) if edges else np.zeros((1, len(hours)), dtype=bool)
    )
    patterns, of_hour = np.unique(rows, axis=1, return_inverse=True)
    of_hour = np.asarray(of_hour).ravel()
    for k in range(patterns.shape[1]):
        at = np.flatnonzero(of_hour == k)
        opened = [way for way, on in zip(edges, patterns[:, k]) if on]
        for hidden, rest_mw, phrase in _state(opened, sinks, supplies, at):
            hours[at] |= hidden
            most[at] = np.maximum(most[at], np.where(hidden, rest_mw, 0.0))
            found[phrase] = found.get(phrase, 0) + int(hidden.sum())
    if not hours.any():
        return None
    return Hidden(hours, most, max(sorted(found), key=found.__getitem__))


def _state(opened, sinks, supplies, at):
    """``(hours, MW beyond, phrase)`` per set of loads that hides something
    while the connections ``opened`` are open, over the hours ``at``."""
    if _one_piece(opened, {s.bus for s in supplies} | {x[1] for x in sinks}):
        return
    reaches = _reaches(opened, {s.bus for s in supplies}, {x[1] for x in sinks})
    whole = 0
    bits: dict[str, int] = {}
    for _name, bus, _mw, _on in sinks:
        bits.setdefault(bus, 1 << len(bits))
    for bit in bits.values():
        whole |= bit
    of = [sum(bits[b] for b in reaches[s.bus]) for s in supplies]
    masks = {m for m in of if m and m != whole}
    sets, new, every = set(masks), set(masks), False
    while new and not every:
        more = {a | b for a in new for b in masks if a & b} - sets
        new = {m for m in more if m != whole}
        sets |= new
        every = len(sets) > MOST_SETS
    if every:
        sets = masks
    mw = np.array([s.mw[at] for s in supplies])
    need = np.array([x[2][at] for x in sinks])
    on = np.array([x[3][at] for x in sinks])
    place = np.array([bits[x[1]] for x in sinks], dtype=object)
    for m in sorted(sets):
        only = np.array([bool(o) and o | m == m for o in of])
        inside = np.array([bool(p & m) for p in place])
        gives, takes = mw[only].sum(axis=0), need[inside].sum(axis=0)
        rest = need[~inside].sum(axis=0)
        spare = gives > takes + 1e-9 * np.maximum(takes, 1.0)
        hidden = (spare | every) & on[~inside].any(axis=0) & (gives > 0)
        if hidden.any():
            yield hidden, rest, _phrase(opened, sinks, supplies, only, inside, on)


def _one_piece(opened, buses) -> bool:
    """Whether each of ``buses`` reaches every other one."""
    from scipy.sparse import coo_array
    from scipy.sparse.csgraph import connected_components

    at: dict[str, int] = {}
    for b in (*buses, *(b for way in opened for b in way)):
        at.setdefault(b, len(at))
    ends = np.array([(at[a], at[b]) for a, b in opened], dtype=int).reshape(-1, 2)
    graph = coo_array(
        (np.ones(len(ends)), (ends[:, 0], ends[:, 1])), shape=(len(at),) * 2
    )
    _n, of = connected_components(graph.tocsr(), directed=True, connection="strong")
    return len({of[at[b]] for b in buses}) == 1


def _phrase(opened, sinks, supplies, only, inside, on) -> str:
    from services.adequacy.rare_outages import quoted

    def names(where, loads: bool) -> list[str]:
        return [
            x[0]
            for x, here, any_on in zip(sinks, where, on.any(axis=1))
            if here and any_on and bool((x[2] > 0).any()) == loads
        ]

    away = names(~inside, True) or names(~inside, False)
    near = names(inside, True)
    either = [*opened, *((b, a) for a, b in opened)]
    start = {x[1] for x, here in zip(sinks, inside) if here}
    joined = _reaches(
        either, start, {x[1] for x, here in zip(sinks, inside) if not here}
    )
    if near and not any(joined.values()):
        return f"joins {quoted(near)} with {quoted(away)}"
    return f"leads from {quoted(s.name for s, x in zip(supplies, only) if x)} to {quoted(away)}"


def _reaches(opened, starts, ends) -> dict[str, frozenset]:
    """``{bus: the ends it has a path to}`` for each start."""
    out: dict[str, list[str]] = {}
    for a, b in opened:
        out.setdefault(a, []).append(b)
    found = {}
    for start in starts:
        seen, queue = {start}, [start]
        while queue:
            for b in out.get(queue.pop(), ()):
                if b not in seen:
                    seen.add(b)
                    queue.append(b)
        found[start] = frozenset(seen & ends)
    return found
