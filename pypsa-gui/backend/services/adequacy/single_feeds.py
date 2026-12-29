# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The links, lines and transformers inside a site that a load can't do without, and whose outages no other figure
counts (E4-13).

The simulation merges the buses of a site, so an outage of a branch inside it is never drawn. ``critical_feeders`` and
``hub_parts`` add back the Links of a site with loads that must stay on. For every other branch this module asks: with
it out, can firm supply still carry each load at its highest hour in the period? If not, the whole time it is out goes
on the upper end of the range (rule of GK A2 (14)), as a bounded ``Pocket``: "met" stands where the goal holds even so.

Every doubt counts against the branch's absence being harmless:

* **Firm supply** is a generator at its lowest availability, a Link that turns a fuel into power where such a generator
  reaches the fuel, and the site's import Links. A battery or a tank runs out: supply, but not firm.
* **Another way round** counts with what it carries in its worst hour, so not at all when it is switched off, not built
  or closed at times. All ways together (a maximum flow) must bring every load's highest demand.
* A plan over several periods is read in each of them.

A branch that brings the loads nothing they lack without it is left out: the shortfall is then not its doing. Voltage
laws are not modelled, and a line or transformer carries ``s_nom`` x ``s_max_pu``. Whether a branch in service is large
enough is not asked here (E4-23)."""

from __future__ import annotations

import dataclasses
import math

import numpy as np
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import breadth_first_order, maximum_flow

from services.adequacy.critical_feeders import Pocket

_BRANCHES = (("links", "p_nom"), ("lines", "s_nom"), ("transformers", "s_nom"))
_SUPPLY = (("generators", "p_nom"), ("storage_units", "p_nom"), ("stores", "e_nom"))

#: The whole demand in the integer units ``maximum_flow`` counts in, and what is rounding in them.
_UNITS, _ROUNDING = 10**8, 100


def _size(row, col: str) -> float:
    """The size a plan gives an asset: the solve's where it chooses, else the typed one."""
    chosen = bool(row.get(f"{col}_extendable", False))
    size = float(row.get(f"{col}_opt" if chosen else col, 0.0))
    return size if math.isfinite(size) and size > 0 else 0.0


def _range(n, frame: str, name: str, attr: str, hours) -> tuple[float, float]:
    """The lowest and highest value of a per-unit bound over ``hours``."""
    series = getattr(n, f"{frame}_t")[attr]
    if name in series.columns:
        v = series[name].to_numpy(dtype=float)[hours]
        return float(v.min()), float(v.max())
    v = float(getattr(n, frame).at[name, attr])
    return v, v


def _add(by_bus: dict, bus: str, mw) -> None:
    by_bus[bus] = by_bus.get(bus, 0.0) + mw


def _reach(start, ways: dict, without, around: str | None = None) -> set[str]:
    """The buses at the end of ``ways`` from ``start``, not through the branch ``without`` or the bus ``around``."""
    seen, todo = {start, around} - {None}, [start]
    while todo:
        for bus, branch in ways.get(todo.pop(), ()):
            if branch != without and bus not in seen:
                seen.add(bus)
                todo.append(bus)
    return seen - {around}


class _Plan:
    """The site in one investment period, ``hours`` its rows of the horizon."""

    def __init__(self, n, period, hours, buses, electric, import_links, load) -> None:
        from services.adequacy.activity import active_mask

        on = {
            frame: {str(k) for k, v in active_mask(n, frame, period).items() if bool(v)}
            for frame, _ in (*_BRANCHES, *_SUPPLY)
        }
        self.electric, self.hours = electric, hours
        #: branch -> [(from, to, MW)] for each way it can ever carry power
        self.feeds: dict[tuple[str, str], list[tuple[str, str, float]]] = {}
        #: between electric buses: (from, to, branch, MW in its worst hour, MW in its best)
        self.ways: list[tuple[str, str, tuple[str, str], float, float]] = []
        # ``into``/``out``: ways that are ever open; ``sure_into``: always open.
        self.into: dict[str, list] = {}
        self.out: dict[str, list] = {}
        self.sure_into: dict[str, list] = {}
        self.sources: set[str] = set()
        self.firm: dict[str, float] = {}
        #: the most any supply can give, storage in it
        self.most: dict[str, float] = {}
        self.fuelled: list[tuple[str, str, float, float]] = []
        for frame, col in _BRANCHES:
            for name, row in getattr(n, frame).iterrows():
                size, name = _size(row, col), str(name)
                if name not in on[frame] or not (size > 0 or row[f"{col}_extendable"]):
                    continue
                if frame == "links":
                    self._link(n, name, row, size, buses, name in import_links)
                    continue
                ends = str(row["bus0"]), str(row["bus1"])
                low, high = _range(n, frame, name, "s_max_pu", hours)
                for way in (ends, ends[::-1]):
                    self._way((frame, name), *way, size, low, high, buses)
        for frame, col in _SUPPLY:
            for name, row in getattr(n, frame).iterrows():
                bus, size, name = str(row["bus"]), _size(row, col), str(name)
                if name not in on[frame] or bus not in buses or size <= 0:
                    continue
                low = high = 1.0
                if frame == "generators":
                    low, high = _range(n, frame, name, "p_max_pu", hours)
                if high <= 0:
                    continue
                self.sources.add(bus)
                if frame == "generators" and low > 0:
                    _add(self.firm, bus, size * low)
                _add(self.most, bus, size * high)
        # A fuel unit is firm where a firm source of its fuel reaches it.
        wells = {b for b in self.firm if b not in electric}
        for fuel, bus, low, high in self.fuelled:
            if low > 0 and _reach(fuel, self.sure_into, None) & wells:
                _add(self.firm, bus, low)
            if _reach(fuel, self.into, None) & self.sources:
                _add(self.most, bus, high)
        self._demand(load)

    def _demand(self, load) -> None:
        self.at = {b: i for i, b in enumerate(sorted(self.electric))}
        #: every load at its highest hour in the period
        self.peak = np.zeros(len(self.at))
        for bus, mw in load.items():
            if bus in self.at:
                self.peak[self.at[bus]] = np.max(mw[self.hours], initial=0.0)
        self.loads = {b for b, i in self.at.items() if self.peak[i] > 0}
        self.supply = self._by_bus(self.firm)
        self.tail = np.array([self.at[w[0]] for w in self.ways], dtype=int)
        self.head = np.array([self.at[w[1]] for w in self.ways], dtype=int)
        self.worst = np.array([w[3] for w in self.ways], dtype=float)
        self.best = np.array([w[4] for w in self.ways], dtype=float)
        #: the branches that carry something when firm supply covers every load; None when it can't. Any other
        #: branch can be done without.
        short, _, flow = self._flow(self.worst, self.supply, self.peak)
        self.carrying = None
        if not short.any():
            used = {(int(a), int(b)) for a, b in zip(*(flow > 0).nonzero())}
            self.carrying = {
                w[2]
                for w, a, b in zip(self.ways, self.tail, self.head)
                if (int(a), int(b)) in used
            }

    def _by_bus(self, mw: dict[str, float]) -> np.ndarray:
        return np.array([mw.get(b, 0.0) for b in self.at], dtype=float)

    def _way(self, key, a: str, b: str, size, low, high, buses) -> None:
        """A way from ``a`` to ``b`` that carries ``low`` to ``high`` of ``size``."""
        if a not in buses or b not in buses or a == b or not high > 0:
            return
        worst = size * low if low > 0 else 0.0
        if a in self.electric and b in self.electric:
            # A size the solve has yet to choose is no limit.
            best = size * high if size > 0 else math.inf
            self.feeds.setdefault(key, []).append((a, b, best))
            self.ways.append((a, b, key, worst, best))
        self.out.setdefault(a, []).append((b, key))
        self.into.setdefault(b, []).append((a, key))
        if worst > 0:
            self.sure_into.setdefault(b, []).append((a, key))

    def _link(self, n, name: str, row, size: float, buses, is_import) -> None:
        a, b = str(row["bus0"]), str(row["bus1"])
        low, high = _range(n, "links", name, "p_max_pu", self.hours)
        back_low, back_high = _range(n, "links", name, "p_min_pu", self.hours)
        eff = _range(n, "links", name, "efficiency", self.hours)[0]
        if is_import:
            # Its outages and the grid's are drawn: here it is supply at the site's end.
            for bus in {a, b} & self.electric:
                share = min(eff, 1.0) if bus == b else 1.0
                if low > 0 and size > 0:
                    _add(self.firm, bus, size * low * share)
                if high > 0:
                    _add(self.most, bus, (size or math.inf) * high * share)
            return
        key = ("links", name)
        if eff > 0:
            self._way(key, a, b, size, low * eff, high * eff, buses)
            fuel = a in buses and a not in self.electric and b in self.electric
            if fuel and high > 0 and size > 0:
                self.fuelled.append((a, b, size * max(low, 0.0) * eff, size * high * eff))  # fmt: skip
        self._way(key, b, a, size, -back_high, -back_low, buses)

    def _flow(self, ways, supply, demand) -> tuple[np.ndarray, int, csr_matrix]:
        """Send the most from ``supply`` (MW per bus) over ``ways`` (MW per way) to ``demand``. Returns the buses that
        stay short, or could in place of one that does, what is served (in ``_UNITS``), and the flow between buses."""
        n, total = len(self.at), float(demand.sum())
        if total <= 0:
            return np.zeros(n, dtype=bool), _UNITS, csr_matrix((n, n), dtype=np.int32)
        source, sink, each = n, n + 1, np.arange(n)
        cap = coo_matrix(
            (
                np.minimum(np.concatenate([ways, supply, demand]), total),
                (
                    np.concatenate([self.tail, np.full(n, source), each]),
                    np.concatenate([self.head, each, np.full(n, sink)]),
                ),
            ),
            shape=(n + 2, n + 2),
        ).tocsr()
        cap.data = np.rint(np.minimum(cap.data / total, 1.0) * _UNITS).astype(np.int32)
        cap.eliminate_zeros()
        best = maximum_flow(cap, source, sink)
        left = (cap - best.flow).tocsr()
        # Rounding is no shortfall and no spare way.
        left.data[left.data <= _ROUNDING] = 0
        left.eliminate_zeros()
        found = breadth_first_order(
            left.T.tocsr(), sink, directed=True, return_predecessors=False
        )
        short = np.zeros(n + 2, dtype=bool)
        short[found] = True
        return short[:n], int(best.flow_value), best.flow[:n, :n]

    def needed_by(self, key) -> set[str]:
        """The load buses that ``key`` brings supply to and that firm supply can't cover without it."""
        if self.carrying is not None and key not in self.carrying:
            return set()
        short: set[str] = set()
        others = np.array([w[2] != key for w in self.ways], dtype=bool)
        left = None
        for a, b, mw in self.feeds.get(key, ()):
            behind = _reach(b, self.out, key)
            loads = behind & self.loads
            if not loads:
                continue
            if left is None:
                ways = np.where(others, self.worst, 0.0)
                left = self._flow(ways, self.supply, self.peak)[0]
            found = {bus for bus in loads if left[self.at[bus]]}
            if found and not self._replaced(a, b, mw, key, others, behind):
                short |= found
        return short

    def _replaced(self, a: str, b: str, mw: float, key, others, behind) -> bool:
        """Whether the loads behind the feed get as much without it: with firm supply alone, and with all supply
        before the feed at its most. Then its outage is no cause, however little supply there is."""
        before = _reach(a, self.into, key, around=b)
        most = [bus in before for bus in self.at]
        supplies = (self.supply, np.where(most, self._by_bus(self.most), self.supply))
        this = np.array([w[:3] == (a, b, key) for w in self.ways], dtype=bool)
        # A way that may be closed or not built is no replacement. One that lies behind the feed only counts as
        # open: closed, it fails with or without.
        only = behind - _reach(a, self.out, key, around=b)
        beyond = np.array([w[0] in only for w in self.ways], dtype=bool)
        # Together, and each alone: another load may take what the site has to give whether the feed is in or not.
        loads = [self.at[bus] for bus in sorted(behind & self.loads)]
        sets = [loads, *([i] for i in loads if len(loads) > 1)]
        for members in sets:
            demand = np.zeros_like(self.peak)
            demand[members] = self.peak[members]
            for supply in supplies:
                for is_open in (beyond, np.ones_like(beyond)):
                    ways = np.where(others, np.where(is_open, self.best, self.worst), 0.0)  # fmt: skip
                    alone = self._flow(ways, supply, demand)[1]
                    if alone >= _UNITS - _ROUNDING:
                        continue
                    with_it = self._flow(np.where(this, mw, ways), supply, demand)[1]
                    if with_it - alone > _ROUNDING:
                        return False
        return True


@dataclasses.dataclass
class Feeds:
    """What ``read`` took from the network; ``pockets`` and ``no_data`` need it no more."""

    plans: list[_Plan]
    #: (table, name) -> its share of time out, None without outage data
    rates: dict[tuple[str, str], float | None]
    snapshots: int

    def __post_init__(self):
        self._loads = {}

    def _needed(self, key) -> list[set[str]]:
        """Per period, the load buses that can't do without ``key``."""
        if key not in self._loads:
            self._loads[key] = [plan.needed_by(key) for plan in self.plans]
        return self._loads[key]

    def pockets(self) -> list[Pocket]:
        """Each branch with outage data as a bound: out for its whole share of the periods that need it."""
        out = []
        for key, q in self.rates.items():
            if q is None or not any(needed := self._needed(key)):
                continue
            unmet = np.zeros(self.snapshots)
            for plan, loads in zip(self.plans, needed):
                if loads:
                    unmet[plan.hours] = q
            buses = sorted(set().union(*needed))
            out.append(Pocket(buses, [key[1]], q, np.zeros(self.snapshots), bound=True,
                              unmet=unmet, pocket_buses=buses, branch=key[0]))  # fmt: skip
        return out

    def no_data(self) -> list[dict]:
        """Those without outage data: in no figure, so the verdict names them beside itself."""
        return [
            {"name": key[1], "component": key[0], "buses": sorted(set().union(*loads))}
            for key, q in self.rates.items()
            if q is None and any(loads := self._needed(key))
        ]


def _site(n, scope) -> tuple[set[str], set[str], set[str]]:
    """The site's buses, the electric ones among them, and the import Links that something draws: only a site with a
    side of its own has any, elsewhere a grid Link is a branch as any other."""
    from services.adequacy.metrics import electrical_columns

    out = {str(b) for b in scope.excluded_buses}
    buses = {str(b) for b in n.buses.index} - out
    electric = {str(b) for b in electrical_columns(n, sorted(buses))}
    links = scope.import_links if scope.mode == "hub_side" else ()
    return buses, electric, {str(x) for x in links}


def rates(n, scope) -> dict[tuple[str, str], float | None]:
    """Per branch of the site of ``scope`` (``eh_stages.FleetScope``) whose outages nothing else counts, its share of
    time out; None without outage data. With loads that must stay on that is no Link: ``hub_parts`` goes through all.
    An assumed range counts with its bad end; a branch that never fails is left out."""
    from services.adequacy.occurrence import (
        basis_refusal,
        rate_is_usable,
        resolve_outage_params,
    )

    _buses, electric, imports = _site(n, scope)
    out: dict[tuple[str, str], float | None] = {}
    for frame, _ in _BRANCHES:
        df = getattr(n, frame)
        if df.empty or (frame == "links" and scope.critical_net is not None):
            continue
        params = resolve_outage_params(n, frame)
        for name in df.index:
            key = (frame, str(name))
            row = params.loc[name]
            ends = {str(df.at[name, "bus0"]), str(df.at[name, "bus1"])}
            if (frame == "links" and key[1] in imports) or not ends <= electric:  # fmt: skip
                continue
            # An assumed range without a bad end says nothing of how long it may be out.
            usable = (row["source"] != "missing" and basis_refusal(row) is None and rate_is_usable(row["rate"])
                      and (row["range"] is None or row["range"].bad is not None))  # fmt: skip
            if not usable or float(row["rate"]) > 0.0:
                out[key] = float(row["rate"]) if usable else None
    return out


def read(n, scope, load) -> Feeds:
    """``rates`` and what tells which of them a load can't do without, for a run without the lock. ``load``: MW per
    bus and snapshot."""
    from services.adequacy.activity import period_blocks

    found = rates(n, scope)
    site = _site(n, scope)
    plans = [
        _Plan(n, period, slice(start, end), *site, load)
        for period, start, end in period_blocks(n.snapshots)
    ] if found else []  # fmt: skip
    return Feeds(plans, found, len(n.snapshots))
