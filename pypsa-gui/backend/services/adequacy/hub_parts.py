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

Every combination of outages of the units and Links involved is gone through
(a plant of several units with each number of them out, E4-56),
and each counts once, for the smallest part that is short, so nothing is added
twice. Not counted are the parts the certification has already: a must-stay-on
bus with a row of its own, and what such buses send back (``PocketSpec``).

A battery the Links cannot charge as fast as the simulation, which charges it
from anywhere, is not worked out: no figure and no pass (``_slow_to_charge``).
An import Link counts with its grid's own outages (``_grids``).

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
from typing import NamedTuple

import numpy as np

from services.adequacy.critical_feeders import MAX_FEEDERS, Pocket
from services.adequacy.plant_chain import same_units, states_at

#: Groups of buses at most: 4,096 parts.
MAX_GROUPS = 12
#: Snapshots gone through at a time: 4,096 combinations of each are held.
BLOCK = 16
#: Combinations x snapshots x parts at most: about a minute of work.
MAX_CELLS = 2e9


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


def _grids(n, zonal, hours: int) -> tuple[dict, dict]:
    """``({import Link: (what fails with it, share of its MW the grid has)},
    {("grid", number): its outage rate})`` of the simulated grid areas. Such an
    area is out in an hour when its own outages leave less than its Links take,
    or than it has with everything in service; the rate is that of its worst
    hour. Its stores do not count."""
    from services.adequacy.copt import _availability_mw
    from services.adequacy.mc_zonal import _area_common_mode_q, _grid_surfaces

    share, rate = {}, {}
    for k, (area, links, taken) in enumerate(zonal):
        up = 1.0 - _area_common_mode_q(area)
        part = np.ones(hours)
        if area.grid is not None:
            for ev in area.grid.common_cause:
                up *= 1.0 - float(ev.q)
            ratio = np.where(area.delivery_ratio > 0.0, area.delivery_ratio, 1.0)
            need = taken / ratio
            left = np.asarray(area.grid.residual, dtype=float)
            best = sum(
                (_availability_mw(u, hours) for u in area.grid.units), np.zeros(hours)
            )
            # 1 MW less: the table of the grid's outages has steps of 1 MW.
            sent = np.clip(np.minimum(need, best - left - 1.0), 0.0, None)
            [(short, _)] = _grid_surfaces(
                area.grid.units, [left + sent], area.grid.periods
            )
            up *= 1.0 - float(np.max(short, where=sent > 0.0, initial=0.0))
            part = np.where(need > 0.0, sent / np.where(need > 0.0, need, 1.0), 0.0)
        rate["grid", k] = min(max(1.0 - up, 0.0), 1.0)
        share |= {lk: (("grid", k), part) for lk in links}
    return share, rate


class _Unit(NamedTuple):
    """Something the simulation counts as supply, stores left out. ``plant``:
    the unit of the simulation behind it when it stands for several (E4-56)."""

    key: tuple  # ("unit", name)
    bus: str | None
    rate: float
    mw: np.ndarray
    sure: bool  # carries an outage of any length
    drawn: bool  # among the simulation's units; else netted off the load
    plant: object = None


def _supply(n, inputs, hub, firm) -> list[_Unit]:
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
        plant = u if getattr(u, "shares", ()) else None
        bus = _unit_bus(n, name, hub)
        found.append(_Unit(("unit", name), bus, float(u.q), mw, sure, True, plant))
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
            sure = not _fuel_limited(n, g)
            found.append(_Unit(("unit", g), _unit_bus(n, g, hub), 0.0, mw, sure, False))
    # Import Links taken as never failing are netted off as well.
    for lk, mw in firm.items():
        name = f"link:{lk}"
        found.append(
            _Unit(("unit", name), _unit_bus(n, name, hub), 0.0, mw, True, False)
        )
    return found


class _Hub:
    """The hub's groups by number, a part of it as a bit mask of them, and per
    group what it needs, has and can store (MW per snapshot)."""

    def __init__(self, n, net, inputs, loads, firm, zonal):
        self.hours = hours = len(n.snapshots)
        self.groups = sorted(set(net.group.values()))
        number = {g: i for i, g in enumerate(self.groups)}
        self.of_bus = {b: number[g] for b, g in net.group.items()}
        size = (len(self.groups), hours)
        self.load, self.sure = np.zeros(size), np.zeros(size)
        #: Most that the cables inside a group lose (E4-41).
        self.lost = np.zeros(size)
        for b, mw in loads.items():
            if b in self.of_bus:
                self.load[self.of_bus[b]] += mw
        self._cables(n, net, loads)
        #: Most a group gives and stores; what stands at no known bus counts
        #: behind every Link.
        self.gives, self.charges = np.zeros(size), np.zeros(size)
        self.units: list[tuple] = []  # (key, group, MW)
        #: Per key what must be in service for it: itself, and its grid.
        self.needs: dict = {}
        self.plants: dict = {}  # key: the plant of several units
        self.periods = inputs.periods
        self.fleet = np.zeros(hours)
        self.residual = np.asarray(inputs.residual, dtype=float)
        behind, self.rate = _grids(n, zonal, hours)
        for u in _supply(n, inputs, self.of_bus, firm):
            at = self.of_bus.get(u.bus)
            mw, needs = u.mw, (u.key,)
            if grid := behind.get(u.key[1].removeprefix("link:")):
                mw, needs = mw * grid[1], (u.key, grid[0])
            self.gives[slice(None) if at is None else at] += mw
            fails = u.drawn or len(needs) > 1
            if fails:
                self.fleet += mw
            if not u.drawn and len(needs) > 1:
                self.residual = self.residual + u.mw
            if at is None or not u.sure or not mw.any():
                continue
            if fails:
                self.units.append((u.key, at, mw))
                self.rate[u.key] = u.rate
                if u.plant is not None:
                    self.plants[u.key] = u.plant
                self.needs[u.key] = needs
            else:
                self.sure[at] += mw
        self.unstored = self.fleet.copy()
        for s in inputs.storage:
            mw = s.p_nom_mw if s.capacity_series is None else s.capacity_series
            at = self.of_bus.get(_store_bus(n, str(s.name)))
            self.gives[slice(None) if at is None else at] += mw
            self.charges[slice(None) if at is None else at] += mw
            self.fleet += mw
        #: (key, groups at bus0 and bus1, MW into each, MW lost per MW that
        #: arrives)
        self.links = []
        for lk, ends in sorted(net.ends.items()):
            a, b = (self.of_bus[x] for x in ends)
            into = net.into[lk, "bus0"], net.into[lk, "bus1"]
            if a != b and (into[0].any() or into[1].any()):
                key = ("link", lk)
                self.links.append((key, (a, b), into, net.lost(lk)))
                self.rate[key], self.needs[key] = net.rate.get(lk, 1.0), (key,)

    def _cables(self, n, net, loads) -> None:
        from services.adequacy.lossy_run import raised_load

        feeds = {b for ends in net.ends.values() for b in ends}
        for df in (n.generators, n.storage_units, n.stores):
            feeds |= {str(b) for b in df.bus}
        for i, g in enumerate(self.groups):
            peak = float(np.max(self.load[i], initial=0.0))
            need = raised_load(n, g, loads, {b: peak for b in g if b in feeds})
            if need is not None:
                self.lost[i] = need - sum(loads[b] for b in g if b in loads)

    def states(self, key, step: int) -> tuple:
        """``((part in service, chance), ...)`` of what can fail, at ``step``."""
        if key in self.plants:
            return states_at(self.plants[key], step)
        return (1.0, 1.0 - self.rate[key]), (0.0, self.rate[key])

    def bits(self, keys) -> float:
        """Their combinations of outages, as so many things in service or out."""
        return sum(
            math.log2(len(self.plants[x].shares) + 1) if x in self.plants else 1.0
            for x in keys
            if self.rate[x] < 1.0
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
                for _, (a, b), _, _ in self.links:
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
        load = hub.total(hub.load, mask) + hub.total(hub.lost, mask)
        for _, (a, b), into, lost in hub.links:
            if mask >> a & 1 and mask >> b & 1:
                load = load + lost * np.minimum(
                    np.maximum(*into), np.clip(load, 0, None)
                )
        self.need = load - hub.total(hub.sure, mask)
        self.own = {x: mw for x, at, mw in hub.units if mask >> at & 1}
        self.elsewhere = hub.fleet - sum(self.own.values(), np.zeros(hub.hours))
        self.into: dict[tuple, np.ndarray] = {}
        self.out: dict[tuple, np.ndarray] = {}
        self.rest = []
        everything = (1 << len(hub.groups)) - 1
        for piece in hub.pieces(everything & ~mask):
            come, go = {}, {}
            for lk, (a, b), into, _ in hub.links:
                if mask >> a & 1 and piece >> b & 1:
                    come[lk], go[lk] = into
                elif mask >> b & 1 and piece >> a & 1:
                    go[lk], come[lk] = into
            spare = hub.total(hub.gives, piece) - hub.total(hub.load, piece)
            charges = hub.total(hub.charges, piece)
            self.into |= {x: mw for x, mw in come.items() if mw.any()}
            if charges.any():
                self.out |= {x: mw for x, mw in go.items() if mw.any()}
            self.rest.append((come, go, spare, charges))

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


def _slow_to_charge(hub: _Hub, part: _Part) -> tuple[float, float] | None:
    """``(MW the simulation charges a part's stores with from what the whole hub
    has to spare, MW that is left for them with its Links all in service)`` in
    the snapshot they are furthest apart; None where the Links do."""
    from services.adequacy.mc import SHORTFALL_TOL as tol

    charges = hub.total(hub.charges, part.mask)
    if not charges.any():
        return None
    spare = np.clip(hub.unstored - hub.residual, 0.0, None)
    room = (
        sum((*part.into.values(), *part.own.values()), np.zeros(hub.hours)) - part.need
    )
    wanted, room = np.minimum(charges, spare), np.clip(room, 0.0, None)
    worst = int(np.argmax(wanted - room))
    if wanted[worst] <= room[worst] + tol:
        return None
    return float(wanted[worst]), float(room[worst])


def _working(needs: dict, names: list, on: np.ndarray, sl):
    """``{key: MW per snapshot}`` -> the MW in service per combination (rows of
    ``on``) and snapshot in ``sl``; what is not in ``names`` never fails."""
    at = {x: j for j, x in enumerate(names)}

    def total(sizes: dict) -> np.ndarray:
        out = np.zeros((len(on), len(sl)))
        for x, mw in sizes.items():
            cols = [at[y] for y in needs[x] if y in at]
            up = on[:, cols].prod(axis=1) if cols else np.ones(len(on))
            out += np.multiply.outer(up, mw[sl])
        return out

    return total


def _can_be_short(hub: _Hub, part: _Part, fails: list) -> np.ndarray:
    """Per snapshot whether any combination of outages leaves the part short:
    its supply with all of ``fails`` out, its Links likewise, its own units all
    in."""
    from services.adequacy.mc import SHORTFALL_TOL as tol

    none = _working(hub.needs, fails, np.zeros((1, len(fails))), np.arange(hub.hours))
    can = part.need - none(part.own | part.into)[0] > tol
    best = sum(part.own.values(), np.zeros(hub.hours))
    can &= best + part.elsewhere + tol >= hub.residual
    held = np.zeros_like(can)
    for come, go, spare, charges in part.rest:
        held |= np.clip(spare, 0.0, None) > none(come)[0] + tol
        held |= charges > none(go)[0] + tol
    return can & held


def _count(hub: _Hub, parts: list, rows: list[Pocket], fails: list) -> np.ndarray:
    """Per part of ``[(part, snapshots it can be short in)]`` and snapshot its
    probability to be short, over every combination of outages of ``fails``;
    the first part that is counts."""
    prob = np.zeros((len(parts), hub.hours))
    todo = np.flatnonzero(np.any([can for _, can in parts], axis=0))
    for first, end in same_units(hub.plants.values(), hub.periods):
        hours = todo[(todo >= first) & (todo < end)]
        if len(hours):
            _count_between(hub, parts, rows, fails, first, hours, prob)
    return prob


def _count_between(hub, parts, rows, fails, first: int, todo, prob) -> None:
    """``_count`` in the snapshots ``todo``, with the units that stand at ``first``."""
    from services.adequacy.mc import SHORTFALL_TOL

    risky = [(x, hub.states(x, first)) for x in fails if hub.rate[x] < 1.0]
    size = math.prod(len(states) for _, states in risky)
    # One row per combination, the part in service of each; what is certain to
    # be out stays 0.
    on = np.zeros((size, len(fails)))
    chance, each = np.ones(size), 1
    for x, states in risky:
        parts_up, chances = (np.array(v) for v in zip(*states))
        which = np.arange(size) // each % len(states)
        on[:, fails.index(x)] = parts_up[which]
        chance *= chances[which]
        each *= len(states)
    for start in range(0, len(todo), BLOCK):
        sl = todo[start : start + BLOCK]
        working = _working(hub.needs, fails, on, sl)
        seen = np.zeros((len(on), len(sl)), dtype=bool)
        for p in rows:
            carried = working({("link", f): mw for f, mw in p.feeder_mw.items()})
            seen |= np.clip(p.load[sl], 0.0, None) - carried > SHORTFALL_TOL
        for i, (part, can) in enumerate(parts):
            if can[sl].any():
                short = part.short(working, hub.residual, sl) & ~seen
                prob[i, sl] = chance @ short
                seen |= short


def short_parts(
    n, net, pockets: list[Pocket], inputs, loads, *, firm=None, zonal=()
) -> tuple:
    """``(found, why not)``: a bounded ``Pocket`` per part of the hub that can
    be short; or none and the reason why that is not known. ``net``:
    ``critical_feeders``' ``HubNet``; ``loads``: MW per snapshot and bus
    (``demand.load_by_bus``); ``firm``: MW per snapshot of each import Link
    taken as never failing; ``zonal``: ``[(GridArea, its import Links, MW they
    take per snapshot)]``."""
    return parts_of(_Hub(n, net, inputs, loads, firm or {}, zonal), net, pockets)


def parts_of(hub: _Hub, net, pockets: list[Pocket]) -> tuple:
    """``short_parts`` once the network is read: up to about a minute of work,
    which reads it no more and so needs no lock on it."""
    from services.adequacy.critical_feeders import _quoted

    if len(hub.groups) > MAX_GROUPS:
        return [], (
            f"the hub has more than {MAX_GROUPS} groups of buses joined by Links that "
            "can fail, too many to look at every part. Fewer Links that can fail "
            "between its buses would settle it"
        )

    def groups_of(buses) -> int:
        return sum(1 << i for i in {hub.of_bus[b] for b in buses})

    # A must-stay-on bus with a row: the whole of it is counted there, and so
    # is what is short at the must-stay-on bus in it.
    counted = {groups_of(p.pocket_buses): groups_of(p.buses) for p in pockets}
    everything = (1 << len(hub.groups)) - 1
    parts, names, cells = [], set(), 0

    for mask in sorted(range(1, everything), key=lambda m: (m.bit_count(), m)):
        if hub.pieces(mask) != [mask] or any(
            mask & ~whole == 0 and mask & crit for whole, crit in counted.items()
        ):
            continue
        if set(hub.pieces(everything & ~mask)) <= set(counted):
            continue  # only what must-stay-on buses send back: ``PocketSpec``
        part = _Part(hub, mask)
        if slow := _slow_to_charge(hub, part):
            wanted, room = slow
            links = [x for _, x in part.into]
            here = _quoted(hub.buses(mask))
            why = (
                f"over {_quoted(links)} only {room:.3g} MW reach them. Larger Links"
                if links
                else f"no Link leads there. A Link to {here}"
            )
            return [], (
                f"the batteries at {here} can be emptier than the "
                f"simulation takes them to be. It charges them with up to {wanted:.3g} "
                f"MW from the rest of the hub, but {why} would settle it"
            )
        fails = sorted(
            x
            for x in {
                y for z in (*part.own, *part.into, *part.out) for y in hub.needs[z]
            }
            if hub.rate[x] > 0.0
        )
        can = _can_be_short(hub, part, fails)
        if can.any():
            parts.append((part, can))
            names |= set(fails)
            cells += int(can.sum())
            if hub.bits(names) > MAX_FEEDERS:
                return [], (
                    f"more than {MAX_FEEDERS} units and Links inside the hub can fail "
                    "and matter here, too many to go through every combination of "
                    "outages. Fewer of them would settle it"
                )
            if cells * 2.0 ** hub.bits(names) > MAX_CELLS:
                return [], (
                    "too many parts of the hub can be short to go through every "
                    "combination of outages. Fewer Links between its buses would "
                    "settle it"
                )
    if not parts:
        return [], None
    tagged = {("link", x) for x in net.together}
    if len(tagged) > 1 and names & tagged:
        return [], (
            f"{_quoted(net.together)} can fail together, which is not simulated for "
            "Links inside the hub. Links without a shared cause would settle it"
        )

    # The closed form of a must-stay-on bus's own row has the hours in which
    # its feeders leave it short.
    rows = []
    for p in pockets:
        own = {
            ("link", f)
            for f, mw in p.feeder_mw.items()
            if mw.any() and hub.rate["link", f] > 0.0
        }
        if not p.sampled and p.feeder_mw and hub.bits(names | own) <= MAX_FEEDERS:
            rows.append(p)
            names |= own
    prob = _count(hub, parts, rows, sorted(names))
    return [
        Pocket(
            buses=hub.buses(part.mask),
            feeders=sorted(x for _, x in part.into),
            u=float("nan"),
            load=part.need,
            bound=True,
            no_data=sorted(x for _, x in part.into if x in net.unread),
            pocket_buses=hub.buses(part.mask),
            unmet=prob[i],
        )
        for i, (part, _) in enumerate(parts)
        if prob[i].any()
    ], None
