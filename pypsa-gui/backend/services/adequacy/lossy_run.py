"""
The losses inside a site in the hour loop of the outage simulation (E4-41).

``losses`` says what share of a MW arrives at a bus and back at the reference.
Per step and draw a part of the site first uses what it has: its generators, then
its stores. What it still lacks costs the reference ``1 / into``, what it has left
brings ``back``. ``PartRun`` does that beside the must-stay-on pockets
(``mc._PocketRun``), of which it is one kind more, for both hour loops.

**In MW of the reference.** The dispatch itself (``mc._dispatch``,
``mc._fullest_first``) stays as it is: it sees a store of a part with the power
and the efficiency that it has as seen from the reference. A store that gives
10 MW beside a load that lacks 10 MW behind a feeder of 95 % takes 10.53 MW off
the reference; charging it with 10 MW over that feeder needs 10.53 MW there.

**Order.** A part's stores serve it before the stores of the reference do, and
help elsewhere after them: that is where they lose least.
"""

from __future__ import annotations

import dataclasses

import numpy as np

from services.adequacy.mc import (
    _block_store_names,
    _dispatch,
    _fullest_first,
    _PocketRun,
    _store_mw,
    _within_room,
)

__all__ = [
    "LossyPart",
    "PartRun",
    "in_reference",
    "site_parts",
    "with_part_pockets",
    "worst_ways",
]


@dataclasses.dataclass(frozen=True, eq=False)
class LossyPart:
    """A part of the site behind a loss. ``load``: its demand less what its
    must-take supply gives, MW per step (below 0: a surplus). ``units`` and
    ``stores`` by name. ``into`` and ``back``: ``losses.Part``'s. ``pockets``:
    the must-stay-on pockets inside it, by name."""

    name: str
    load: np.ndarray
    units: tuple[str, ...]
    stores: tuple[str, ...]
    into: np.ndarray
    back: np.ndarray
    pockets: tuple[str, ...] = ()
    buses: frozenset = frozenset()
    #: Its must-take supply, already taken off ``load``, by name.
    netted: tuple[str, ...] = ()
    #: ``losses.Part``'s: the shares over the open way that loses most, or None.
    worst: tuple | None = None

    def __post_init__(self):
        for x in (self.into, self.back):
            if np.shape(x) != np.shape(self.load) or not np.all((x >= 0) & (x <= 1)):
                raise ValueError(
                    f"part {self.name}: a share per step from 0 to 1 is needed"
                )

    def key(self) -> bytes:
        """What a study's fingerprint reads of it."""
        names = "\x1f".join((self.name, *self.units, "\x1e", *self.stores)).encode()
        return names + b"".join(x.tobytes() for x in (self.load, self.into, self.back))

    def at(self, index) -> LossyPart:
        """The same on the steps ``index`` (``run_up.extend``)."""
        return dataclasses.replace(
            self,
            load=self.load[index],
            into=self.into[index],
            back=self.back[index],
            worst=self.worst and tuple(x[index] for x in self.worst),
        )


def site_parts(n, inputs, seen, netted_mw, beside, firm=(), cfg=None) -> tuple:
    """``(parts, notes)``: the parts of the site ``n`` behind a loss, for
    ``inputs`` (``MCInputs``), and what the result says about them. ``seen``:
    ``connected``'s; ``netted_mw``: MW per step of the must-take generators; ``beside``: ``(name, bus, MW)`` of the Links that
    supply the site, and which of them never fail (``firm``)."""
    from services.adequacy.losses import site_losses
    from services.adequacy.metrics import electrical_columns
    from services.solver.storage_inventory import list_storages

    if seen is None:
        return (), []
    steps = len(n.snapshots)
    load: dict = {}
    for _name, bus, mw in seen.wants:
        load[bus] = load.get(bus, 0.0) + mw
    peaks = {bus: float(np.max(mw)) for bus, mw in load.items()}
    at = {str(g): str(b) for g, b in n.generators["bus"].items()}
    taken = {}
    for g, mw in netted_mw.items():
        when = seen.at(at[g])
        taken[g] = (at[g], mw if when is None else mw * when)
    for name, bus, mw in beside:
        at[f"link:{name}"] = str(bus)
        if name in firm:
            taken[name] = (str(bus), np.broadcast_to(np.asarray(mw, float), (steps,)))
    supply: dict = {}
    units = [(u.name, at[u.name]) for u in inputs.units if u.name in at]
    size = {
        u.name: float(
            np.max(u.capacity_mw if u.capacity_series is None else u.capacity_series)
        )
        for u in inputs.units
    }
    for name, bus in units:
        supply[bus] = supply.get(bus, 0.0) + size[name]
    for bus, mw in taken.values():
        supply[bus] = supply.get(bus, 0.0) + float(np.max(mw, initial=0.0))
    place = {str(e.name): str(e.bus) for e in list_storages(n)}
    stores: dict = {}
    for s in inputs.storage:
        bus = place[s.name]
        stores[bus] = stores.get(bus, 0.0) + float(s.p_nom_mw)
    electric = electrical_columns(n, list(n.buses.index))
    found = site_losses(n, [str(b) for b in electric], supply, peaks, stores)
    if found is None:
        return (), []
    out = []
    for p in found.parts:
        mine = [name for name, (bus, _mw) in taken.items() if bus in p.buses]
        need = sum((mw for bus, mw in load.items() if bus in p.buses), np.zeros(steps))
        out.append(
            LossyPart(
                name=min(p.buses),
                load=need - sum((taken[x][1] for x in mine), np.zeros(steps)),
                units=tuple(name for name, bus in units if bus in p.buses),
                stores=tuple(
                    s.name for s in inputs.storage if place[s.name] in p.buses
                ),
                into=p.into,
                back=p.back,
                buses=p.buses,
                netted=tuple(mine),
                worst=p.worst,
            )
        )
    return tuple(out), loss_notes(found, cfg)


#: The ``kind`` and name of the line for ways not looked at (``rare_outages``).
WAYS = "losses on the longer ways"
#: Why a pass is withheld when only the way that loses most breaks the goal.
HELD = (
    "The goal holds if power takes the cable or transformer that loses least, but not if it takes the one that loses "
    "most. Plan more supply, or reduce the losses of that way."
)


def worst_ways(inputs):
    """``inputs`` with all power on the open way that loses most, or None where
    that is no other than the one that loses least."""
    if not any(p.worst for p in inputs.parts):
        return None
    parts = tuple(
        dataclasses.replace(p, into=p.worst[0], back=p.worst[1], worst=None)
        if p.worst
        else p
        for p in inputs.parts
    )
    return dataclasses.replace(inputs, parts=parts)


def worst_ways_text(per_year: float) -> str:
    return (
        "Power can reach some loads over more than one cable or transformer, and which one carries it changes with the "
        f"outages. If it always took the one that loses most, {per_year:.3g} h/yr would be expected. The upper end of "
        "the range covers that."
    )


def loss_notes(found, cfg) -> list[str]:
    """What a result says about the losses it counts. ``found``: ``losses.Losses``."""
    out = []
    if found.meshes:
        grids = " and ".join(f"a grid of {k} buses" for k in found.meshes)
        out.append(
            f"The losses inside {grids} are not counted, so the hours short can be higher than shown."
        )
    if found.resistive and not getattr(cfg, "transmission_losses", 0):
        out.append(
            "The study counts what cables and transformers lose, but the plan was sized without these losses. Switch on "
            "“transmission losses” to size for them."
        )
    return out


def in_reference(units, residual, parts) -> tuple:
    """``(units, residual)`` for the table of outage states, which adds up MW and
    knows no parts: all in MW at the reference, at the bad end.

    What the sets of a part save the reference grows more slowly the more of
    them run: 1/into per MW up to the part's own need, then ``back``. Each set
    counts with the average over all of them, which is never above what it saves
    together with fewer. A share that changes with the hour is a profile, and
    where the table has no room for another one, the lowest share of any hour."""
    from services.adequacy.copt import K_EXACT, _availability_mw, rate_is_zero

    units, residual = list(units), np.array(residual, dtype=np.float64)
    steps = residual.size
    room = K_EXACT - sum(u.profile is not None and not rate_is_zero(u) for u in units)

    def cost(net, into, back):
        # No open way in: nothing outside can help, so the need stays.
        return np.where(net > 0.0, net / np.where(into > 0.0, into, 1.0), net * back)

    shares: dict = {}
    for part in parts:
        into, back = part.worst or (part.into, part.back)
        need = cost(part.load, into, back)
        residual += need - part.load
        mine = [i for i, u in enumerate(units) if u.name in part.units]
        if not mine:
            continue
        most = np.sum([_availability_mw(units[i], steps) for i in mine], axis=0)
        saved = need - cost(part.load - most, into, back)
        share = np.divide(saved, most, out=np.zeros(steps), where=most > 0.0)
        shares.update({i: (share, most > 0.0) for i in mine})
    # The largest get the profiles.
    for i in sorted(shares, key=lambda i: (-units[i].capacity_mw, units[i].name)):
        u, (share, on) = units[i], shares[i]
        if not on.any():
            continue
        low = float(share[on].min())
        if float(share[on].max()) - low <= 1e-9:
            least = low
        elif u.profile is not None or rate_is_zero(u) or room > 0:
            room -= u.profile is None and not rate_is_zero(u)
            base = np.ones(steps) if u.profile is None else np.asarray(u.profile, float)
            units[i] = dataclasses.replace(u, profile=base * share)
            continue
        else:
            least = low
        units[i] = dataclasses.replace(
            u,
            capacity_mw=u.capacity_mw * least,
            capacity_series=None
            if u.capacity_series is None
            else np.asarray(u.capacity_series, float) * least,
        )
    return units, residual


SCREENING = (
    "What cables, transformers and converters lose is counted at its high end here, so the outage hours are rather too "
    "high than too low. The simulation counts it hour by hour."
)


def with_losses_in_limits(n, inputs, seen):
    """``inputs`` whose stores may also give what is lost on the way to the loads
    they reach (``connected.store_limits``)."""
    from services.adequacy.connected import _full_mw, store_limits
    from services.solver.storage_inventory import list_storages

    if not inputs.parts or not any(s.limits for s in inputs.storage):
        return inputs
    of = {bus: p for p in inputs.parts for bus in p.buses}

    def costs(at, to):
        a, b, out = of.get(at), of.get(to), 1.0
        if a is b:
            return out
        for share in (a and a.back, b and b.into):
            if share is not None:
                out = out / np.where(share > 0.0, share, 1.0)
        return out

    place = {str(e.name): str(e.bus) for e in list_storages(n)}
    steps = len(n.snapshots)
    mine = [(s.name, place[s.name], np.broadcast_to(np.asarray(_full_mw(s), float), (steps,))) for s in inputs.storage]  # fmt: skip
    limits = store_limits(n, seen, mine, costs)
    storage = tuple(
        dataclasses.replace(s, limits=limits.get(s.name, ())) for s in inputs.storage
    )
    return dataclasses.replace(inputs, storage=storage)


def with_part_pockets(parts, pockets) -> tuple:
    """``(parts, pockets)`` that know of each other. What a pocket in a part sends and draws loses the part's share,
    so its own (``back_eff``) must not be taken as well."""
    held = {}
    for j, part in enumerate(parts):
        for p in pockets:
            if p.buses and set(p.buses) <= part.buses:
                held.setdefault(j, []).append(p.name)
    inside = {name for names in held.values() for name in names}
    return (
        tuple(
            dataclasses.replace(part, pockets=tuple(held.get(j, ())))
            for j, part in enumerate(parts)
        ),
        tuple(
            dataclasses.replace(p, back_eff=()) if p.name in inside else p
            for p in pockets
        ),
    )


def landing(parts, areas, units) -> list:
    """Per grid area the part in which its import Links end, or None."""
    out = []
    for a in areas:
        mine = {units[int(i)].name for i in a.import_idx}
        out.append(next((j for j, p in enumerate(parts) if mine & set(p.units)), None))
    return out


class PartRun(_PocketRun):
    """``pockets`` may lie inside a part; what they draw and send crosses its
    feeder like the rest of it."""

    def __init__(self, parts, pockets, own_t, cuts, paths=None):
        super().__init__(pockets, own_t[: len(pockets)], cuts, paths)
        self.parts = tuple(parts)
        self.part_t = own_t[len(pockets) :]
        self.holds = [
            [k for k, p in enumerate(pockets) if p.name in part.pockets]
            for part in parts
        ]
        #: MW that arrive in a part from a grid simulated beside the site.
        self.arrives: dict = {}

    def start_block(
        self, stores, start: int, end: int, *, any_series: bool, by_time: bool = False
    ):
        super().start_block(stores, start, end, any_series=any_series, by_time=by_time)
        names = _block_store_names(stores, start, end, any_series=any_series)
        self.in_part = np.array(
            [[x in p.stores for x in names] for p in self.parts], dtype=bool
        ).reshape(len(self.parts), len(names))

    def _net(self, j: int, h: int):
        """MW part ``j`` lacks (above 0) or has left, before its stores."""
        net = float(self.parts[j].load[h]) - self.part_t[j][h].astype(np.float64)
        for k in self.holds[j]:
            own = float(self.pockets[k].load[h]) - self.own_t[k][h].astype(np.float64)
            net = net - own + self.net[k]
        return net - self.arrives.get(j, 0.0)

    def split(self, h: int, deficit):
        deficit = super().split(h, deficit)
        self.nets = [self._net(j, h) for j in range(len(self.parts))]
        self.into = [float(p.into[h]) for p in self.parts]
        self.back = [float(p.back[h]) for p in self.parts]
        for net, into, back in zip(self.nets, self.into, self.back):
            # Without a way in nothing is lost on it.
            lost = np.where(net > 0.0, net * (1.0 / (into or 1.0) - 1.0), 0.0)
            deficit = deficit + lost + np.maximum(-net, 0.0) * (1.0 - back)
        return deficit

    def lost_without(self, h: int, mw):
        """MW lost in step ``h`` when the units give ``mw[j]`` less in each part:
        what the generators that still have to start must cover as well."""
        out = 0.0
        for j, (p, less) in enumerate(zip(self.parts, mw)):
            net = float(p.load[h]) - self.part_t[j][h] + less - self.arrives.get(j, 0.0)
            into, back = float(p.into[h]) or 1.0, float(p.back[h])
            out = out + np.where(
                net > 0.0, net * (1.0 / into - 1.0), -net * (1.0 - back)
            )
        return out

    def dispatch(self, h: int, deficit, soc, p_nom, e_nom, eff_s, eff_d, order):
        left = np.repeat(p_nom[:, None], deficit.size, axis=1)
        self._alone_first(h, soc, left, p_nom, e_nom, eff_s, eff_d, order)

        def work(need, power, share, limits):
            before = soc.copy()
            row, mw = limits
            rest = _dispatch(
                need, soc, power * share[:, None], e_nom, eff_s / share, eff_d * share,
                order, (row, mw), (row, mw),
            )  # fmt: skip
            return rest, soc - before

        rest, _slope = self._in_order(h, deficit, soc, left, eff_s, eff_d, work)
        return rest

    def flow(
        self, h: int, deficit, soc, p_nom, e_nom, eff_s, eff_d, busy=None
    ) -> tuple:
        power, own_slope, unserved, short = self._alone_flow(
            h, deficit, soc, p_nom, e_nom, eff_s, eff_d, busy
        )

        def work(need, power, share, limits):
            _row, mw = limits
            args = e_nom, eff_s / share, eff_d * share, busy
            power = power * share[:, None]
            rest, slope = _fullest_first(need, soc, power, *args)
            if self.in_pocket.any():
                rest, slope = _within_room(
                    rest, slope, need, soc, power, *args, self.in_pocket, mw, mw
                )
            return rest, slope

        rest, slope = self._in_order(h, deficit, soc, power, eff_s, eff_d, work)
        return rest, slope + own_slope, unserved, short

    def _in_order(self, h: int, deficit, soc, left, eff_s, eff_d, work) -> tuple:
        """``(rest, change of the stores)``: each part's stores for what it lacks
        and with what it has left, then the reference's stores (or, with a
        surplus, all of them), then the parts' stores for what is still missing.

        ``work(need, power, share, limits)`` runs some stores for ``need`` MW of
        the reference; a MW at a store's bus is ``share`` MW of the reference.
        ``left``: MW each store can still give or take, at its bus."""
        total = np.zeros(soc.shape)
        given = np.zeros(soc.shape)
        free = np.full(deficit.shape, np.inf)
        room = np.array([*self.room, free])
        give = np.array(
            [*(g + r for g, (r, _arrives) in zip(self.give, self.export)), free]
        )
        in_pocket = np.vstack([self.in_pocket, ~self.in_pocket.any(axis=0)[None, :]])
        inside = self.in_part.any(axis=0)

        def run(need, which, share):
            nonlocal left, total, given
            power = self.gate(
                h, np.where(which, np.maximum(left, 0.0), 0.0), need, soc, given
            )
            # A pocket's limit counts at its bus too; all of its stores share it.
            at = np.array([share[x][0] if x.any() else 1.0 for x in in_pocket])
            mw = np.where(need > 0.0, give, room) * at[:, None]
            rest, slope = work(need, power, share, (self.room_of, mw))
            at_bus = _store_mw(slope, eff_s, eff_d)
            left = left - np.abs(at_bus)
            given = given + np.maximum(-at_bus, 0.0)
            for k, mine in enumerate(in_pocket[:-1]):
                room[k] = np.maximum(
                    room[k] - np.maximum(at_bus[mine], 0.0).sum(axis=0), 0.0
                )
                give[k] = np.maximum(
                    give[k] - np.maximum(-at_bus[mine], 0.0).sum(axis=0), 0.0
                )
            total = total + slope
            return rest

        one = np.ones(inside.size)
        for net, into, back, mine in zip(self.nets, self.into, self.back, self.in_part):
            if not mine.any():
                continue
            into = into or 1.0
            need = np.minimum(np.maximum(deficit, 0.0), np.maximum(net, 0.0) / into)
            if (need > 0.0).any():
                rest = run(need, mine[:, None], np.where(mine, 1.0 / into, 1.0))
                deficit = deficit - (need - rest)
            over = np.maximum(-net, 0.0)
            if back > 0.0:
                over = np.minimum(over, np.maximum(-deficit, 0.0) / back)
            if (over > 0.0).any():
                rest = run(-over, mine[:, None], one)
                deficit = deficit + (over + rest) * back
        into, back = one.copy(), one.copy()
        for i, b, mine in zip(self.into, self.back, self.in_part):
            into[mine], back[mine] = i, b
        # A shortfall: the reference's stores. A surplus: every store it reaches.
        which = np.where(deficit > 0.0, ~inside[:, None], into[:, None] > 0.0)
        deficit = run(deficit, which, 1.0 / np.where(into > 0.0, into, 1.0))
        which = inside & (back > 0.0)
        need = np.maximum(deficit, 0.0)
        if which.any() and need.any():
            rest = run(need, which[:, None], np.where(back > 0.0, back, 1.0))
            deficit = np.where(deficit > 0.0, rest, deficit)
        return deficit, total
