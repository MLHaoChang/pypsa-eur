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

__all__ = ["LossyPart", "PartRun"]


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

    def __post_init__(self):
        for x in (self.into, self.back):
            if np.shape(x) != np.shape(self.load) or not np.all((x >= 0) & (x <= 1)):
                raise ValueError(
                    f"part {self.name}: a share per step from 0 to 1 is needed"
                )

    def at(self, index) -> LossyPart:
        """The same on the steps ``index`` (``run_up.extend``)."""
        return dataclasses.replace(
            self, load=self.load[index], into=self.into[index], back=self.back[index]
        )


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
        return net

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

    def lacks_in_part(self, j: int, h: int):
        """MW the units of part ``j`` have to give at least for its own load."""
        return self._net(j, h)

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
