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

Taken as in the merged site: power goes the way that serves the most load, and
nothing is lost between two electric buses except at a link's own end.
"""

from __future__ import annotations

import math

import numpy as np
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import breadth_first_order, maximum_flow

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
        fuelled: list[tuple[str, str, float]] = []
        for frame, col in _BRANCHES:
            df = getattr(n, frame)
            for name in map(str, df.index):
                size = _size(df, name, col, built)
                chosen = bool(df.at[name, f"{col}_extendable"])
                if name not in on[frame] or not (size > 0 or chosen):
                    continue
                if frame == "links":
                    self._link(n, name, size, buses, name in import_links, fuelled)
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
                    self._add_firm(bus, size if math.isinf(size) else size * low)
        # A fuel unit is firm where a firm source of its fuel reaches it.
        wells = {b for b, mw in self.firm.items() if mw > 0 and b not in electric}
        for fuel, bus, mw in fuelled:
            if _reach(fuel, self.sure_into, None) & wells:
                self._add_firm(bus, mw)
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
        self.demand = self.demand[:, np.argsort(-self.demand.sum(axis=0))]
        self.peak = self.demand.max(axis=1, initial=0.0)
        #: the highest demand per bus in rows lo to hi, as ``_short`` asks for it
        self.peaks: dict[tuple[int, int], np.ndarray] = {}
        self.loads = {b for b, i in self.at.items() if self.peak[i] > 0}
        self.supply = np.array([self.firm.get(b, 0.0) for b in self.at])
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

    def _add_firm(self, bus: str, mw: float) -> None:
        self.firm[bus] = self.firm.get(bus, 0.0) + mw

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

    def _link(self, n, name: str, size: float, buses, is_import, fuelled) -> None:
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
                self._add_firm(bus, size * share if size and share else 0.0)
            return
        key = ("links", name)
        if eff > 0:
            self._way(key, a, b, size, low * eff, high * eff, buses)
            fuel = a in buses and a not in self.electric and b in self.electric
            if fuel and low > 0 and size > 0:
                fuelled.append((a, b, size * low * eff))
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
            if not _reach(a, self.into, key, around=b) & self.sources:
                continue
            behind = _reach(b, self.out, key)
            loads = behind & self.loads
            if not loads or self._replaced(a, b, mw, key, others, behind):
                continue
            among = np.array([bus in loads for bus in self.at])
            found = self._short(np.where(others, self.worst, 0.0), among)
            short |= {bus for bus, i in self.at.items() if found[i]}
        return short

    def _replaced(self, a: str, b: str, mw: float, key, others, behind) -> bool:
        """Whether the other ways bring all that the feed can bring from ``a``: then
        its outage changes nothing, however little supply there is."""
        this = np.array([w[:3] == (a, b, key) for w in self.ways], dtype=bool)
        supply = np.zeros(len(self.at))
        supply[self.at[a]] = math.inf
        # A way that may be closed or not built is no replacement. One that lies
        # behind the feed only counts as open: closed, it fails with or without.
        only = behind - _reach(a, self.out, key, around=b)
        beyond = np.array([w[0] in only for w in self.ways], dtype=bool)
        for is_open in (beyond, np.ones_like(beyond)):
            ways = np.where(others, np.where(is_open, self.best, self.worst), 0.0)
            alone = self._flow(ways, supply, self.peak)[1]
            with_it = self._flow(np.where(this, mw, ways), supply, self.peak)[1]
            if with_it - alone > _ROUNDING:
                return False
        return True


def uncounted_feeds(n, *, hub_buses, import_links, counted) -> list[dict]:
    """``[{name, component, loads, has_rate}]`` in network order: the links, lines
    and transformers of the site that a load can't do without and whose own outage
    no figure counts (``counted``: the links whose outage one does). One that never fails is left out.
    ``has_rate`` is False without outage data; a rate without a repair time still
    is one. ``no_way_round`` is added, True, where nothing a sizing loop may
    build replaces the feed."""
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
    out = []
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
            if not loads:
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
    """``{bus: [names]}`` for the ``buses`` where a sizing loop may build supply."""
    from services.adequacy.metrics import electrical_columns

    buses = {str(b) for b in buses}
    out: dict[str, list[str]] = {}
    for frame, col in _SUPPLY:
        df = getattr(n, frame)
        for name, bus in df.bus[df[f"{col}_extendable"].astype(bool)].items():
            out.setdefault(str(bus), []).append(str(name))
    links = n.links[n.links["p_nom_extendable"].astype(bool)]
    electric = set(electrical_columns(n, sorted(set(links.bus0.astype(str)))))
    for name, bus in links.bus1[~links.bus0.astype(str).isin(electric)].items():
        out.setdefault(str(bus), []).append(str(name))
    return {bus: names for bus, names in out.items() if bus in buses}
