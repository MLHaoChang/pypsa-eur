"""
E4-29: whether the Links inside a hub with must-stay-on buses carry what the
reliability simulation takes for granted. It counts the hub as one bus; only
what enters and leaves a must-stay-on bus is limited (``critical_feeders``,
``mc``). So a bus counted as supplied because it had some unit, however small.

Here every connected part of the hub is looked at (its buses in
``critical_feeders``' groups: what stays together with every Link that can
fail out). A part is short in an hour when

* its load, with what its inner Links lose, is above its own units plus what
  the Links into it carry; and
* those Links hold something back: they carry less than the rest of the hub
  has to spare behind them, or cannot charge the stores there. If they hold
  nothing back, the hub as one bus is short in that hour too, and the
  simulation has it.

Every combination of outages of the units and Links involved is gone through,
and each counts once, for the smallest part that is short, so nothing is added
twice. Not counted are the parts the certification has already: a must-stay-on
bus with a row of its own, and what such buses send back (``PocketSpec``).

No supply in a part are batteries, units with a fuel limit (``e_sum_max``) and
units in a shared outage: none is certain to carry an outage of any length.
Not seen: 10 MW outside, a Link of 20 MW that loses 10 % and 10 MW of load
inside pass, though 1 MW is missing. What Links lose on the way in is not taken
from the hub (E4-34).

The hours are an upper bound, since the simulation can have some of them: they come back as bounded ``Pocket``s
(``unmet``), and the study passes only if the goal holds with them added.
"""

from __future__ import annotations

import math

import numpy as np

from services.adequacy.critical_feeders import MAX_FEEDERS, Pocket

#: Groups of buses at most: 4,096 parts.
MAX_GROUPS = 12
#: Snapshots gone through at a time: 4,096 combinations of each are held.
BLOCK = 256


def _unit_bus(n, name: str, hub) -> str | None:
    """The bus of ``hub`` a unit feeds: a Generator's, or an import Link's end
    there, whichever way it is laid."""
    if name in n.generators.index:
        return str(n.generators.at[name, "bus"])
    if name.startswith("link:") and name[5:] in n.links.index:
        ends = (str(n.links.at[name[5:], end]) for end in ("bus1", "bus0"))
        return next((b for b in ends if b in hub), None)
    return None


def _store_bus(n, name: str) -> str | None:
    for df in (n.storage_units, n.stores):
        if name in df.index:
            return str(df.at[name, "bus"])
    return None


def _fuel_limited(n, name: str) -> bool:
    gens = n.generators
    return (
        name in gens.index
        and "e_sum_max" in gens.columns
        and math.isfinite(float(gens.at[name, "e_sum_max"]))
    )


def _supply(n, inputs, hub, firm) -> list[tuple]:
    """``[(name, bus or None, outage rate, MW per snapshot, carries an outage
    of any length)]`` of everything the simulation counts but the stores."""
    from services.adequacy.activity import period_blocks
    from services.adequacy.copt import _availability_mw, must_take_generators
    from services.adequacy.critical_feeders import _sizes

    hours = len(n.snapshots)
    together = {int(m) for ev in inputs.common_cause for m in ev.members}
    out_for = dict(getattr(inputs, "planned_out", ()) or ())
    found = []
    for i, u in enumerate(inputs.units):
        name = str(u.name)
        mw = np.array(_availability_mw(u, hours), dtype=float)
        if i in out_for:
            mw[np.asarray(out_for[i], dtype=bool)] = 0.0
        sure = i not in together and not _fuel_limited(n, name)
        found.append((name, _unit_bus(n, name, hub), float(u.q), mw, sure))
    # Without outage data: netted off the load, at its hourly availability.
    names = [
        str(g) for g in must_take_generators(n) if n.generators.at[g, "bus"] in hub
    ]
    if names:
        blocks = period_blocks(n.snapshots)
        sizes = _sizes(n, "generators", blocks)
        pu = n.get_switchable_as_dense("Generator", "p_max_pu")
        for g in names:
            mw = np.clip(np.nan_to_num(pu[g].to_numpy(float)), 0.0, None)
            for (_, start, stop), size in zip(blocks, sizes[g]):
                mw[start:stop] *= size if math.isfinite(size) else 0.0
            found.append((g, _unit_bus(n, g, hub), 0.0, mw, not _fuel_limited(n, g)))
    # Import Links taken as never failing are netted off as well.
    for lk, mw in firm.items():
        found.append((f"link:{lk}", _unit_bus(n, f"link:{lk}", hub), 0.0, mw, True))
    return found


class _Hub:
    """The hub's groups by number, a part of it as a bit mask of them, and per
    group what it needs, has and can store (MW per snapshot)."""

    def __init__(self, n, net, inputs, loads, firm):
        self.hours = hours = len(n.snapshots)
        self.groups = sorted(set(net.group.values()))
        number = {g: i for i, g in enumerate(self.groups)}
        self.of_bus = {b: number[g] for b, g in net.group.items()}
        size = (len(self.groups), hours)
        self.load, self.sure = np.zeros(size), np.zeros(size)
        for b, mw in loads.items():
            if b in self.of_bus:
                self.load[self.of_bus[b]] += mw
        #: Most a group gives and stores; what stands at no known bus counts
        #: behind every Link.
        self.gives, self.charges = np.zeros(size), np.zeros(size)
        self.units: list[tuple] = []  # (name, group, outage rate, MW)
        taken = {str(u.name) for u in inputs.units}
        self.fleet = np.zeros(hours)
        for name, bus, q, mw, carries in _supply(n, inputs, self.of_bus, firm):
            at = self.of_bus.get(bus)
            self.gives[slice(None) if at is None else at] += mw
            if name in taken:
                self.fleet += mw
            if at is None or not carries or not mw.any():
                continue
            if name in taken:
                self.units.append((name, at, q, mw))
            else:
                self.sure[at] += mw
        for s in inputs.storage:
            mw = s.p_nom_mw if s.capacity_series is None else s.capacity_series
            at = self.of_bus.get(_store_bus(n, str(s.name)))
            self.gives[slice(None) if at is None else at] += mw
            self.charges[slice(None) if at is None else at] += mw
            self.fleet += mw
        #: (name, outage rate, groups at bus0 and bus1, MW into each, MW lost
        #: per MW that arrives)
        self.links = []
        for lk, ends in sorted(net.ends.items()):
            a, b = (self.of_bus[x] for x in ends)
            into = net.into[lk, "bus0"], net.into[lk, "bus1"]
            if a != b and (into[0].any() or into[1].any()):
                self.links.append(
                    (lk, net.rate.get(lk, 1.0), (a, b), into, net.lost(lk))
                )

    def buses(self, part: int) -> list[str]:
        return sorted(b for i, g in enumerate(self.groups) if part >> i & 1 for b in g)

    def pieces(self, part: int) -> list[int]:
        """``part`` split into what its Links hold together."""
        out = []
        while part:
            piece, grown = 0, part & -part
            while grown != piece:
                piece = grown
                for _, _, (a, b), _, _ in self.links:
                    both = 1 << a | 1 << b
                    if piece & both and both & part == both:
                        grown |= both
            out.append(piece)
            part &= ~piece
        return out

    def total(self, series, part: int):
        return series[[i for i in range(len(self.groups)) if part >> i & 1]].sum(axis=0)


class _Part:
    """One part's need and supply; ``into``: ``{Link: MW}`` it receives,
    ``out``: what it sends; ``rest``: per piece of the hub behind them ``({Link:
    MW into the part}, {Link: MW out of it}, MW to spare there at full
    availability, MW its stores charge)``."""

    def __init__(self, hub: _Hub, mask: int):
        self.mask = mask
        load = hub.total(hub.load, mask)
        for _, _, (a, b), into, lost in hub.links:
            if mask >> a & 1 and mask >> b & 1:
                load = load + lost * np.minimum(
                    np.maximum(*into), np.clip(load, 0, None)
                )
        self.need = load - hub.total(hub.sure, mask)
        self.own = {x: mw for x, at, _, mw in hub.units if mask >> at & 1}
        self.elsewhere = hub.fleet - sum(self.own.values(), np.zeros(hub.hours))
        self.into: dict[str, np.ndarray] = {}
        self.out: dict[str, np.ndarray] = {}
        self.rest = []
        everything = (1 << len(hub.groups)) - 1
        for piece in hub.pieces(everything & ~mask):
            come, go = {}, {}
            for lk, _, (a, b), into, _ in hub.links:
                if mask >> a & 1 and piece >> b & 1:
                    come[lk], go[lk] = into
                elif mask >> b & 1 and piece >> a & 1:
                    go[lk], come[lk] = into
            self.into |= come
            self.out |= go
            spare = hub.total(hub.gives, piece) - hub.total(hub.load, piece)
            self.rest.append((come, go, spare, hub.total(hub.charges, piece)))

    def short(self, working, residual, sl):
        """Whether it is short, per combination and snapshot in ``sl``;
        ``working(sizes)``: the MW of ``{name: MW}`` in service."""
        from services.adequacy.mc import SHORTFALL_TOL as tol

        own = working(self.own)
        short = self.need[sl] - own - working(self.into) > tol
        # The whole hub has too little: the simulation has that hour.
        short &= own + self.elsewhere[sl] + tol >= residual[sl]
        held = np.zeros_like(short)
        for come, go, spare, charges in self.rest:
            held |= np.clip(spare[sl], 0.0, None) > working(come) + tol
            held |= charges[sl] > working(go) + tol
        return short & held


def _working(names: list[str], on: np.ndarray, sl):
    """``{name: MW per snapshot}`` -> the MW in service per combination
    (rows of ``on``) and snapshot in ``sl``; a name not in ``names`` never
    fails."""
    at = {x: j for j, x in enumerate(names)}

    def total(sizes: dict) -> np.ndarray:
        out = np.zeros((len(on), sl.stop - sl.start))
        risky = [x for x in sizes if x in at]
        for x in sizes:
            if x not in at:
                out += sizes[x][sl]
        if risky:
            out += on[:, [at[x] for x in risky]] @ np.array(
                [sizes[x][sl] for x in risky]
            )
        return out

    return total


def _can_be_short(part: _Part, fails: list[str], residual) -> bool:
    """Whether any combination of outages leaves the part short: its supply
    with all of ``fails`` out, its Links likewise, its own units all in."""
    from services.adequacy.mc import SHORTFALL_TOL as tol

    every = slice(0, len(residual))
    none = _working(fails, np.zeros((1, len(fails))), every)
    can = part.need - none(part.own | part.into)[0] > tol
    best = sum(part.own.values(), np.zeros(len(residual)))
    can &= best + part.elsewhere + tol >= residual
    held = np.zeros_like(can)
    for come, go, spare, charges in part.rest:
        held |= np.clip(spare, 0.0, None) > none(come)[0] + tol
        held |= charges > none(go)[0] + tol
    return bool((can & held).any())


def _count(hub: _Hub, parts: list[_Part], rows: list[Pocket], fails, rate, residual):
    """Per part and snapshot its probability to be short, over every
    combination of outages of ``fails``; the first part that is counts."""
    from services.adequacy.mc import SHORTFALL_TOL

    risky = [x for x in fails if rate[x] < 1.0]
    n = len(risky)
    # One row per combination; what is certain to be out stays 0.
    on = np.zeros((1 << n, len(fails)))
    chance = np.ones(1 << n)
    for j, x in enumerate(risky):
        in_service = (np.arange(1 << n) >> j & 1) == 0
        on[:, fails.index(x)] = in_service
        chance *= np.where(in_service, 1.0 - rate[x], rate[x])
    prob = np.zeros((len(parts), hub.hours))
    for start in range(0, hub.hours, BLOCK):
        sl = slice(start, min(start + BLOCK, hub.hours))
        working = _working(fails, on, sl)
        seen = np.zeros((len(on), sl.stop - sl.start), dtype=bool)
        for p in rows:
            seen |= (
                np.clip(p.load[sl], 0.0, None) - working(p.feeder_mw) > SHORTFALL_TOL
            )
        for i, part in enumerate(parts):
            short = part.short(working, residual, sl) & ~seen
            prob[i, sl] = chance @ short
            seen |= short
    return prob


def short_parts(n, net, pockets: list[Pocket], inputs, loads, *, firm=None) -> tuple:
    """``(found, why not)``: a bounded ``Pocket`` per part of the hub that can
    be short; or none and the reason why that is not known. ``net``:
    ``critical_feeders``' ``HubNet``; ``loads``: MW per snapshot and bus
    (``demand.load_by_bus``); ``firm``: MW per snapshot of each import Link
    taken as never failing."""
    from services.adequacy.critical_feeders import _quoted

    hub = _Hub(n, net, inputs, loads, firm or {})
    if len(hub.groups) > MAX_GROUPS:
        return [], (
            f"it has more than {MAX_GROUPS} groups of buses with Links between "
            "them that can fail, too many to look at every part"
        )
    residual = np.asarray(inputs.residual, dtype=float)
    number = {g: 1 << i for i, g in enumerate(hub.groups)}
    counted = {number[tuple(sorted(p.pocket_buses))] for p in pockets}
    everything = (1 << len(hub.groups)) - 1
    rate = {x: q for x, _, q, _ in hub.units} | {x[0]: x[1] for x in hub.links}
    parts, names = [], set()
    for mask in sorted(range(1, everything), key=lambda m: (m.bit_count(), m)):
        if mask in counted or hub.pieces(mask) != [mask]:
            continue
        if set(hub.pieces(everything & ~mask)) <= counted:
            continue  # only what must-stay-on buses send back: ``PocketSpec``
        part = _Part(hub, mask)
        fails = sorted(x for x in {*part.own, *part.into, *part.out} if rate[x] > 0.0)
        if _can_be_short(part, fails, residual):
            parts.append(part)
            names |= set(fails)
    if not parts:
        return [], None
    if len(net.together) > 1 and names & set(net.together):
        return [], (
            f"{_quoted(net.together)} can fail together, which is not simulated for "
            "Links inside it"
        )
    if sum(rate[x] < 1.0 for x in names) > MAX_FEEDERS:
        return [], (
            f"more than {MAX_FEEDERS} units and Links that can fail decide it, too "
            "many to go through every combination of outages"
        )
    # The closed form of a must-stay-on bus's own row has the hours in which
    # its feeders leave it short.
    rows = [
        p
        for p in pockets
        if not p.sampled
        and p.feeder_mw
        and all(
            f in names or rate[f] == 0.0 for f, mw in p.feeder_mw.items() if mw.any()
        )
    ]
    prob = _count(hub, parts, rows, sorted(names), rate, residual)
    return [
        Pocket(
            buses=hub.buses(part.mask),
            feeders=sorted(x for x, mw in part.into.items() if mw.any()),
            u=float("nan"),
            load=part.need,
            bound=True,
            pocket_buses=hub.buses(part.mask),
            unmet=prob[i],
        )
        for i, part in enumerate(parts)
        if prob[i].any()
    ], None
