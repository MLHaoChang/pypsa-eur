# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The feeds inside a site that a load can't do without, and whose outages no
figure counts (E4-13).

The adequacy engines merge the buses of a site, so an outage of a link, line or
transformer inside it is never drawn; ``critical_feeders`` adds back the links to
loads that must stay on. For every other feed this module answers: with it out,
can firm supply still reach the load for its peak? If not, a goal can't be called
met without that feed's outages.

Every doubt counts against the feed's absence being harmless:

* **Firm supply** is a generator at its lowest availability, a link that turns a
  fuel into power where such a generator reaches the fuel, and the site's marked
  grid links. A battery or a tank runs out, and a solar panel has nights: they
  are supply, but not firm.
* **Another way round** counts with what it can carry in its worst hour, so not
  at all when it is switched off, not built, or closed at times. The most that
  firm supply can send over all such ways together (a maximum flow) must cover
  every hour's demand.
* A plan over several years is read in each of them.

A second question needs no outage at all: with everything in service, can the ways
between the buses carry what the merged site takes for granted (``too_small``)?

Limits of both answers: power goes the way that serves the most load, so voltage
laws are not modelled; a line or transformer counts at ``s_nom × s_max_pu``; and
nothing is lost between two electric buses except at a link's own end.
"""

from __future__ import annotations

import math

import numpy as np
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import (
    breadth_first_order,
    connected_components,
    maximum_flow,
)

_BRANCHES = (("links", "p_nom"), ("lines", "s_nom"), ("transformers", "s_nom"))
_SUPPLY = (("generators", "p_nom"), ("storage_units", "p_nom"), ("stores", "e_nom"))


def _size(df, name, col: str, built: bool) -> float:
    """The size a plan gives ``name``: the solve's where it chooses, else the
    typed one. ``built``: what a further search may still build has no limit."""
    row = df.loc[name]
    if bool(row.get(f"{col}_extendable", False)):
        if built:
            return math.inf
        size = row.get(f"{col}_opt", 0.0)
    else:
        size = row.get(col, 0.0)
    size = float(size)
    return size if math.isfinite(size) and size > 0 else 0.0


def _range(n, frame: str, name: str, attr: str, hours) -> tuple[float, float]:
    """The lowest and highest value of a per-unit bound over ``hours``."""
    series = getattr(n, f"{frame}_t")[attr]
    if name in series.columns:
        v = series[name].to_numpy(dtype=float)[hours]
        return float(v.min()), float(v.max())
    v = float(getattr(n, frame).at[name, attr])
    return v, v


def _hourly(n, frame: str, name: str, attr: str, hours) -> np.ndarray:
    series = getattr(n, f"{frame}_t")[attr]
    if name in series.columns:
        return series[name].to_numpy(dtype=float)[hours]
    v = float(getattr(n, frame).at[name, attr])
    return np.full(len(n.snapshots[hours]), v)


def _add(by_bus: dict, bus: str, mw) -> None:
    by_bus[bus] = by_bus.get(bus, 0.0) + mw


def _reach(start, ways: dict, without, around: str | None = None) -> set[str]:
    """The buses at the end of ``ways`` from ``start``, not through the branch
    ``without`` or the bus ``around``."""
    seen, todo = {start, around} - {None}, [start]
    while todo:
        for bus, branch in ways.get(todo.pop(), ()):
            if branch != without and bus not in seen:
                seen.add(bus)
                todo.append(bus)
    return seen - {around}


#: The whole demand in the integer units ``maximum_flow`` counts in, and what is
#: rounding in them (one part in a million).
_UNITS, _ROUNDING = 10**8, 100
_TIGHT = _ROUNDING / _UNITS
#: Up to this many buses (those without a limit between them count as one) every set
#: of buses is tried, which is exact. A larger site is read in this many of its hours,
#: evenly from the highest total demand to the lowest: all ways once, and each feed.
_CUT_BUSES, _CUT_HOURS, _FEED_HOURS = 9, 200, 12


class _Plan:
    """The site in one investment period, ``hours`` its rows of the horizon."""

    def __init__(self, n, period, hours, buses, electric, import_links, built) -> None:
        from services.adequacy.activity import active_mask

        on = {
            frame: {str(k) for k, v in active_mask(n, frame, period).items() if bool(v)}
            for frame, _ in (*_BRANCHES, *_SUPPLY, ("loads", ""))
        }
        self.electric = electric
        self.hours = hours
        #: branch key -> [(from, to, MW)] for each way it can ever carry power
        self.feeds: dict[tuple[str, str], list[tuple[str, str, float]]] = {}
        # The ways between electric buses: (from, to, key, MW in its worst hour,
        # MW in its best hour).
        self.ways: list[tuple[str, str, tuple[str, str], float, float]] = []
        # ``into``/``out``: ways that are ever open; ``sure_into``: always open.
        self.into: dict[str, list] = {}
        self.out: dict[str, list] = {}
        self.sure_into: dict[str, list] = {}
        self.sources: set[str] = set()
        self.firm: dict[str, float] = {}
        #: the most any supply can give, storage in it, and the storage alone
        self.most: dict[str, float] = {}
        self.stored: dict[str, float] = {}
        #: what each hour's supply can give, storage left out
        self.hourly: dict[str, np.ndarray] = {}
        self.fuelled: list[tuple[str, str, str, float, float]] = []
        for frame, col in _BRANCHES:
            df = getattr(n, frame)
            for name in map(str, df.index):
                size = _size(df, name, col, built)
                chosen = bool(df.at[name, f"{col}_extendable"])
                if name not in on[frame] or not (size > 0 or chosen):
                    continue
                if frame == "links":
                    self._link(n, name, size, buses, name in import_links)
                else:
                    ends = str(df.at[name, "bus0"]), str(df.at[name, "bus1"])
                    low, high = _range(n, frame, name, "s_max_pu", hours)
                    for way in (ends, ends[::-1]):
                        self._way((frame, name), *way, size, low, high, buses)
        for frame, col in _SUPPLY:
            df = getattr(n, frame)
            for name in map(str, df.index):
                bus, size = str(df.at[name, "bus"]), _size(df, name, col, built)
                if name not in on[frame] or bus not in buses or size <= 0:
                    continue
                low = high = 1.0
                if frame == "generators":
                    low, high = _range(n, frame, name, "p_max_pu", hours)
                if high <= 0:
                    continue
                self.sources.add(bus)
                if math.isinf(size) or (frame == "generators" and low > 0):
                    _add(self.firm, bus, size if math.isinf(size) else size * low)
                _add(self.most, bus, size * high)
                if frame == "generators":
                    _add(
                        self.hourly,
                        bus,
                        size * _hourly(n, frame, name, "p_max_pu", hours),
                    )
                else:
                    _add(self.stored, bus, size)
        # A fuel unit is firm where a firm source of its fuel reaches it.
        wells = {b for b, mw in self.firm.items() if mw > 0 and b not in electric}
        for name, fuel, bus, low, high in self.fuelled:
            if low > 0 and _reach(fuel, self.sure_into, None) & wells:
                _add(self.firm, bus, low)
            if found := _reach(fuel, self.into, None) & self.sources:
                _add(self.most, bus, high)
                # Fuel from a well gives power in every hour, from a tank it may not.
                if found & set(self.hourly):
                    share = _hourly(n, "links", name, "p_max_pu", hours)
                    _add(
                        self.hourly, bus, high * share / max(float(share.max()), 1e-12)
                    )
                else:
                    _add(self.stored, bus, high)
        self._demand(n, on["loads"])

    def _demand(self, n, on: set[str]) -> None:
        p_set = n.get_switchable_as_dense("Load", "p_set")
        self.at = {b: i for i, b in enumerate(sorted(self.electric))}
        #: bus x hour, the hours with the most demand first
        self.demand = np.zeros((len(self.at), len(p_set.index[self.hours])))
        for name, bus in n.loads.bus.astype(str).items():
            if str(name) in on and bus in self.at:
                p = p_set[name].to_numpy(dtype=float)[self.hours]
                self.demand[self.at[bus]] += p.clip(min=0.0)
        order = np.argsort(-self.demand.sum(axis=0))
        self.demand = self.demand[:, order]
        self.served_by = np.zeros_like(self.demand)
        for bus, mw in self.hourly.items():
            if bus in self.at:
                self.served_by[self.at[bus]] = np.asarray(mw)[order]
        self.peak = self.demand.max(axis=1, initial=0.0)
        #: the highest demand per bus in rows lo to hi, as ``_short`` asks for it
        self.peaks: dict[tuple[int, int], np.ndarray] = {}
        self.loads = {b for b, i in self.at.items() if self.peak[i] > 0}
        self.supply = self._by_bus(self.firm)
        self.tail = np.array([self.at[w[0]] for w in self.ways], dtype=int)
        self.head = np.array([self.at[w[1]] for w in self.ways], dtype=int)
        self.worst = np.array([w[3] for w in self.ways], dtype=float)
        self.best = np.array([w[4] for w in self.ways], dtype=float)
        #: the branches that carry something when firm supply covers every load at
        #: its peak; None when it can't. Any other branch can be done without.
        unserved, _, flow = self._flow(self.worst, self.supply, self.peak)
        self.carrying = None
        if not unserved.any():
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
        if a not in buses or b not in buses or a == b or high <= 0:
            return
        low = max(low, 0.0)
        worst = size * low if size > 0 and low > 0 else 0.0
        if a in self.electric and b in self.electric:
            # A size the solve has yet to choose is no limit.
            best = size * high if size > 0 else math.inf
            self.feeds.setdefault(key, []).append((a, b, best))
            self.ways.append((a, b, key, worst, best))
        self.out.setdefault(a, []).append((b, key))
        self.into.setdefault(b, []).append((a, key))
        if worst > 0:
            self.sure_into.setdefault(b, []).append((a, key))

    def _link(self, n, name: str, size: float, buses, is_import) -> None:
        df = n.links
        a, b = str(df.at[name, "bus0"]), str(df.at[name, "bus1"])
        low, high = _range(n, "links", name, "p_max_pu", self.hours)
        back_low, back_high = _range(n, "links", name, "p_min_pu", self.hours)
        eff = _range(n, "links", name, "efficiency", self.hours)[0]
        if is_import:
            # The grid itself is counted on its own side of the link.
            for bus in {a, b} & self.electric:
                self.sources.add(bus)
                share = max(low, 0.0) * (min(eff, 1.0) if bus == b else 1.0)
                _add(self.firm, bus, size * share if size and share else 0.0)
                give = _hourly(n, "links", name, "p_max_pu", self.hours).clip(min=0.0)
                give = give * (min(eff, 1.0) if bus == b else 1.0)
                # A size the solve has yet to choose is no limit.
                most = np.where(
                    give > 0, (size or math.inf) * np.where(give > 0, give, 1.0), 0.0
                )
                _add(self.hourly, bus, most)
                _add(self.most, bus, float(most.max(initial=0.0)))
            return
        key = ("links", name)
        if eff > 0:
            self._way(key, a, b, size, low * eff, high * eff, buses)
            fuel = a in buses and a not in self.electric and b in self.electric
            if fuel and high > 0 and size > 0:
                self.fuelled.append(
                    (name, a, b, size * max(low, 0.0) * eff, size * high * eff)
                )
        self._way(key, b, a, size, -back_high, -back_low, buses)

    def _flow(self, ways, supply, demand) -> tuple[np.ndarray, int, csr_matrix]:
        """Send the most from ``supply`` (MW per bus) over ``ways`` (MW per way) to
        ``demand``. Returns the buses that stay short, or could in place of one
        that does, what is served (in ``_UNITS``), and what goes from bus to bus."""
        n, total = len(self.at), float(demand.sum())
        if total <= 0:
            return np.zeros(n, dtype=bool), 0, csr_matrix((n, n), dtype=np.int32)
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
        flow = best.flow
        left = (cap - flow).tocsr()
        # Rounding is no shortfall and no spare way.
        left.data[left.data <= _ROUNDING] = 0
        left.eliminate_zeros()
        found = breadth_first_order(
            left.T.tocsr(), sink, directed=True, return_predecessors=False
        )
        short = np.zeros(n + 2, dtype=bool)
        short[found] = True
        return short[:n], int(best.flow_value), flow[:n, :n]

    def _short(self, ways, among: np.ndarray) -> np.ndarray:
        """The buses of ``among`` that firm supply leaves short in some hour. If it
        covers the highest demand of a set of hours it covers each of them."""
        todo = [(0, self.demand.shape[1])]
        while todo:
            lo, hi = todo.pop()
            if (peak := self.peaks.get((lo, hi))) is None:
                peak = self.peaks[lo, hi] = self.demand[:, lo:hi].max(axis=1)
            short = self._flow(ways, self.supply, peak)[0] & among
            if not short.any():
                continue
            if hi - lo == 1:
                return short
            mid = (lo + hi) // 2
            todo += [(mid, hi), (lo, mid)]
        return np.zeros_like(among)

    def needed_by(self, key) -> set[str]:
        """The load buses that ``key`` brings supply to and that firm supply
        can't cover in every hour without it."""
        if self.carrying is not None and key not in self.carrying:
            return set()
        short: set[str] = set()
        others = np.array([w[2] != key for w in self.ways], dtype=bool)
        for a, b, mw in self.feeds.get(key, ()):
            behind = _reach(b, self.out, key)
            loads = behind & self.loads
            if not loads:
                continue
            among = np.array([bus in loads for bus in self.at])
            found = self._short(np.where(others, self.worst, 0.0), among)
            if not found.any() or self._replaced(a, b, mw, key, others, behind):
                continue
            short |= {bus for bus, i in self.at.items() if found[i]}
        return short

    def _replaced(self, a: str, b: str, mw: float, key, others, behind) -> bool:
        """Whether taking the feed away changes nothing that the loads get from
        ``a``: with firm supply alone, or with all supply before the feed at its
        most. Then its outage is no cause, however little supply there is."""
        before = _reach(a, self.into, key, around=b)
        most = [bus in before for bus in self.at]
        supplies = (self.supply, np.where(most, self._by_bus(self.most), self.supply))
        this = np.array([w[:3] == (a, b, key) for w in self.ways], dtype=bool)
        # A way that may be closed or not built is no replacement. One that lies
        # behind the feed only counts as open: closed, it fails with or without.
        only = behind - _reach(a, self.out, key, around=b)
        beyond = np.array([w[0] in only for w in self.ways], dtype=bool)
        for supply in supplies:
            for is_open in (beyond, np.ones_like(beyond)):
                ways = np.where(others, np.where(is_open, self.best, self.worst), 0.0)
                if self._flow(ways, supply, self.peak)[1] >= _UNITS - _ROUNDING:
                    continue
                alone = self._served(ways, supply, _FEED_HOURS)
                with_it = self._served(np.where(this, mw, ways), supply, _FEED_HOURS)
                if (with_it - alone).max() > _TIGHT * self.peak.sum():
                    return False
        return True

    def _sets(self, ways) -> tuple[np.ndarray, np.ndarray]:
        """The bus group of each bus, joined by ways that never limit, and every
        set of those groups; no set past ``_CUT_BUSES`` groups."""
        wide, n = ways >= self.peak.sum(), len(self.at)
        joined = coo_matrix(
            (np.ones(wide.sum()), (self.tail[wide], self.head[wide])), shape=(n, n)
        )
        k, group = connected_components(joined, directed=True, connection="strong")
        if k > _CUT_BUSES:
            return group, np.zeros((0, k), dtype=bool)
        return group, (np.arange(2**k)[:, None] >> np.arange(k) & 1).astype(bool)

    def _served(self, ways, supply, hours: int) -> np.ndarray:
        """MW served in each hour, exactly; in ``hours`` of them on a site too large
        to try every set of buses."""
        total = float(self.peak.sum())
        group, sets = self._sets(ways)
        if not len(sets):
            some = np.unique(
                np.linspace(0, self.demand.shape[1] - 1, hours).astype(int)
            )
            each = [self._flow(ways, supply, d) for d in self.demand[:, some].T]
            return np.array([f[1] / _UNITS for f in each]) * self.demand[:, some].sum(
                axis=0
            )
        merge = (group == np.arange(sets.shape[1])[:, None]).astype(float)
        a, b = group[self.tail], group[self.head]
        into = (sets[:, b] & ~sets[:, a]) @ np.minimum(ways, total)
        give = sets @ (merge @ np.minimum(supply, total))
        need = merge @ self.demand
        return (into[:, None] + give[:, None] + ~sets @ need).min(axis=0)

    def too_small(self) -> tuple[bool, set, set[str]] | None:
        """Whether the ways, with everything in service and at their best, carry
        less in some hour than the merged site takes for granted. ``(certain,
        branch keys, load buses)`` of the worst hour, or None. ``certain``: even
        with every battery at full power; else storage may cover it."""
        if not self.loads:
            return None
        stored = self._by_bus(self.stored)[:, None]
        for certain, supply in (
            (True, self.served_by + stored),
            (False, self.served_by),
        ):
            if (cut := self._tight(supply)) is not None:
                inside = {bus for bus, i in self.at.items() if cut[i]}
                keys = {
                    w[2] for w in self.ways if w[1] in inside and w[0] not in inside
                }
                return certain, keys, inside & self.loads
        return None

    def _tight(self, supply: np.ndarray) -> np.ndarray | None:
        """The buses that the ways into them leave shortest, or None. By the
        max-flow min-cut theorem, trying every set of buses gives the exact answer.
        Buses joined by ways that never limit count as one; past ``_CUT_BUSES`` of
        them, only the sets that a flow finds in ``_CUT_HOURS`` hours are tried."""
        total = float(self.peak.sum())
        group, sets = self._sets(self.best)
        merge = (group == np.arange(group.max() + 1)[:, None]).astype(float)
        if not len(sets):
            some = np.unique(
                np.linspace(0, self.demand.shape[1] - 1, _CUT_HOURS).astype(int)
            )
            found = [
                self._flow(self.best, supply[:, h], self.demand[:, h])[0] for h in some
            ]
            sets = np.unique(np.array(found) @ merge.T > 0, axis=0)
        give, need = merge @ np.minimum(supply, total), merge @ self.demand
        plain = np.minimum(give.sum(axis=0), need.sum(axis=0))
        into = (sets[:, group[self.head]] & ~sets[:, group[self.tail]]) @ np.minimum(
            self.best, total
        )
        lost = plain - (into[:, None] + sets @ give + ~sets @ need)
        worst = lost.max(axis=1)
        return sets[worst.argmax()][group] if worst.max() > _TIGHT * total else None


def uncounted_feeds(n, *, hub_buses, import_links, counted) -> list[dict]:
    """``[{name, component, loads, has_rate}]`` in network order: the links, lines
    and transformers of the site that a load can't do without and whose own outage
    no figure counts (``counted``: the links whose outage one does). One that never fails is left out.
    ``has_rate`` is False without outage data; a rate without a repair time still
    is one. ``no_way_round`` is added, True, where nothing a sizing loop may
    build replaces the feed.

    ``too_small`` is added, True, to a branch that can't carry its load with
    everything in service. ``has_rate`` then says whether the shortfall is
    certain: False where storage behind the branch may cover it. Without a branch
    that could bring more, ``component`` is "buses" and ``name`` a load's bus."""
    from services.adequacy.activity import period_blocks
    from services.adequacy.metrics import electrical_columns
    from services.adequacy.occurrence import resolve_outage_params

    buses = {str(b) for b in hub_buses}
    electric = {str(b) for b in electrical_columns(n, sorted(buses))}
    imports = {str(x) for x in import_links}

    def plans(built: bool) -> list[_Plan]:
        return [
            _Plan(n, period, slice(start, end), buses, electric, imports, built)
            for period, start, end in period_blocks(n.snapshots)
        ]

    now = plans(built=False)
    can_build = any(
        getattr(n, frame)[f"{col}_extendable"].astype(bool).any()
        for frame, col in (*_BRANCHES, *_SUPPLY)
    )
    later = plans(built=True) if can_build else now
    out: list[dict] = []
    # A shortfall with everything in service is no outage's doing.
    certain: set[str] = set()
    tight = [plan.too_small() for plan in now]
    still = tight if later is now else [plan.too_small() for plan in later]
    fixed_later = {key for t in filter(None, still) for key in t[1]}
    for sure, keys, loads in filter(None, tight):
        for key in sorted(keys) or [("buses", min(loads))]:
            row = {
                "name": key[1],
                "component": key[0],
                "loads": sorted(loads),
                "has_rate": sure,
                "too_small": True,
                **({"no_way_round": True} if key in fixed_later else {}),
            }
            if row not in out:
                out.append(row)
        certain |= loads if sure else set()
    for frame, _ in _BRANCHES:
        if getattr(n, frame).empty:
            continue
        params = resolve_outage_params(n, frame)
        for name in map(str, getattr(n, frame).index):
            if frame == "links" and (name in counted or name in imports):
                continue
            occ = params.loc[name]
            rate = float(occ["rate"]) if occ["source"] != "missing" else math.nan
            if rate == 0.0:
                continue
            key = (frame, name)
            loads = set().union(*(plan.needed_by(key) for plan in now))
            if loads <= certain:
                continue
            fixed = later is now or any(plan.needed_by(key) for plan in later)
            out.append(
                {
                    "name": name,
                    "component": frame,
                    "loads": sorted(loads),
                    "has_rate": math.isfinite(rate),
                    **({"no_way_round": True} if fixed else {}),
                }
            )
    return out


def supply_to_build(n, buses) -> dict[str, list[str]]:
    """``{bus: [names]}`` for the ``buses`` where a sizing loop may build supply:
    generators and storage there, and links that bring power from a fuel or from
    a store behind them, or the store itself."""
    from services.adequacy.metrics import electrical_columns

    buses = {str(b) for b in buses}
    built: dict[str, list[str]] = {}
    for frame, col in _SUPPLY:
        df = getattr(n, frame)
        for name, bus in df.bus[df[f"{col}_extendable"].astype(bool)].items():
            built.setdefault(str(bus), []).append(str(name))
    stores = set(n.stores.index.astype(str)) | set(n.storage_units.index.astype(str))
    out = {bus: list(names) for bus, names in built.items()}
    links = n.links
    electric = set(electrical_columns(n, sorted(set(links.bus0.astype(str)))))
    for name, a, b in zip(links.index, links.bus0.astype(str), links.bus1.astype(str)):
        if a in electric:
            continue
        found = [str(name)] if bool(links.at[name, "p_nom_extendable"]) else []
        found += [x for x in built.get(a, ()) if x in stores]
        if found:
            out.setdefault(b, []).extend(found)
    return {
        bus: list(dict.fromkeys(names)) for bus, names in out.items() if bus in buses
    }
