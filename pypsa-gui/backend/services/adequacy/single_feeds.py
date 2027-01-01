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

* **Firm supply** is a generator at its lowest availability without a limit on its fuel, and the site's import Links. A
  battery or a tank runs out: supply, but not firm. A Link that turns a fuel into power brings what reaches it.
* **Another way round** counts with what it carries in its worst hour, so not at all when it is switched off, not built
  or closed at times. All of them together must bring every load's highest demand, with their losses and, for lines and
  transformers in a ring, the flows their reactances give.
* A plan over several periods is read in each of them.

A branch that brings the loads nothing they lack without it is left out: the shortfall is then not its doing. Not asked
here: whether a branch in service is large enough (E4-23), and two failures at once, such as a branch and the engine
behind it. Fuel that other uses take is not subtracted."""

from __future__ import annotations

import dataclasses
import functools
import itertools
import math
import time
from typing import NamedTuple

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import breadth_first_order, connected_components, maximum_flow

from services.adequacy.critical_feeders import Pocket

_BRANCHES = (("links", "p_nom"), ("lines", "s_nom"), ("transformers", "s_nom"))
_SUPPLY = (("generators", "p_nom"), ("storage_units", "p_nom"), ("stores", "e_nom"))

#: The whole demand in the integer units ``maximum_flow`` counts in, and the share of it that is rounding.
_UNITS, _ROUNDING = 10**8, 1e-6

#: Seconds for the whole search, all periods together, before a branch still in doubt is named without more.
_MOST_SECONDS = 600.0

#: Buses behind a branch that a stored result names.
_BUSES_NAMED = 5


class _InDoubt(Exception):
    """A flow problem that was not solved: the time is over, or the solver gave no answer."""


@dataclasses.dataclass
class _Watch:
    """When a search ends early."""

    stop_event: object | None = None
    until: float = math.inf
    is_over: bool = False

    def check(self) -> None:
        from services.adequacy.mc import _check_stop

        _check_stop(self.stop_event)
        if time.monotonic() >= self.until:
            self.is_over = True
            raise _InDoubt


class _Way(NamedTuple):
    """One direction of a branch."""

    start: str
    end: str
    key: tuple[str, str]
    #: what arrives at ``end``, MW in each hour; inf for a size still to be chosen
    mw: np.ndarray
    #: the share that arrives of what enters
    gain: float
    #: reactance of a line or transformer; None for a Link, whose flow is controlled
    x: float | None


def _branches(n) -> dict:
    """The tables of ``_BRANCHES``, with a type's size and reactance as a solve takes them: it writes them to the
    network only when it starts."""
    import pypsa
    from pypsa.network.power_flow import apply_line_types, apply_transformer_types

    tables = {frame: getattr(n, frame) for frame, _ in _BRANCHES}
    for frame, types, apply in (
        ("lines", n.line_types, apply_line_types),
        ("transformers", n.transformer_types, apply_transformer_types),
    ):
        typed = tables[frame]["type"].isin(types.index)
        if not typed.any():
            continue
        alone = pypsa.Network()
        getattr(alone.c, frame).static = tables[frame][typed].copy()
        getattr(alone.c, f"{frame[:-1]}_types").static = types
        apply(alone)
        tables[frame] = tables[frame].copy()
        tables[frame].loc[typed] = getattr(alone, frame)
    return tables


def _sizes(n, tables, blocks) -> list[dict[str, dict[str, float]]]:
    """Per period each asset in service with its size there, what is built in a later stage left out; inf where no solve
    has chosen it yet."""
    from services.adequacy import critical_feeders as cf
    from services.adequacy.activity import active_mask

    out: list[dict[str, dict[str, float]]] = [{} for _ in blocks]
    for frame, col in (*_BRANCHES, *_SUPPLY):
        if col != "s_nom":
            sizes = cf._sizes(n, frame, blocks)
            for k, by_name in enumerate(out):
                by_name[frame] = {x: float(v[k]) for x, v in sizes.items() if v[k] > 0}
            continue
        typed = {str(x): _size(row, col) for x, row in tables[frame].iterrows()}
        for by_name, (period, *_rows) in zip(out, blocks):
            on = active_mask(n, frame, period)
            by_name[frame] = {x: typed[x] for x, v in on.items() if v and typed[x] > 0}
    return out


def _size(row, col: str) -> float:
    """The size of a line or transformer: the solve's where it chooses, inf before it has, else the typed one."""
    chosen = bool(row[f"{col}_extendable"])
    size = float(row[f"{col}_opt" if chosen else col])
    if math.isfinite(size) and size > 0:
        return size
    return math.inf if chosen else 0.0


def _hourly(n, frame: str, name: str, attr: str, hours) -> np.ndarray:
    """A per-unit bound in each of ``hours``; 0 where it has no value."""
    series = getattr(n, f"{frame}_t")[attr]
    if name in series.columns:
        v = series[name].to_numpy(dtype=float)[hours]
    else:
        v = np.full(hours.stop - hours.start, float(getattr(n, frame).at[name, attr]))
    return np.where(np.isfinite(v), v, 0.0)


def _reactance(n, frame: str, row) -> float:
    """In one unit for lines and transformers, as the solve takes it."""
    if frame == "lines":
        v = float(n.buses.at[row["bus0"], "v_nom"])
        x = float(row["x"]) / (v * v if v > 0 else 1.0)
    else:
        size = float(row["s_nom"])
        x = float(row["x"]) * float(row["tap_ratio"]) / (size if size > 0 else 1.0)
    return max(x, 1e-12)


def _sure(size: float, low: float) -> float:
    """What an asset gives in its worst hour; a size still to be chosen is sure of nothing."""
    return size * low if low > 0 and math.isfinite(size) else 0.0


def _product(size: float, pu: np.ndarray) -> np.ndarray:
    """``size`` x ``pu`` in each hour, 0 where ``pu`` is, whatever the size."""
    return np.multiply(size, pu, out=np.zeros(len(pu)), where=pu > 0)


def _much(total: float) -> float:
    """Supply without a limit, in a problem that serves ``total``."""
    return 1e4 * total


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

    def __init__(self, n, tables, sizes, hours, buses, electric, import_links, load) -> None:  # fmt: skip
        from services.adequacy.hub_parts import _fuel_limited
        from services.adequacy.slack import slack_generator_mask

        self.hours = hours
        self.ways: list[_Way] = []
        # From and to each bus: (bus, branch) for every way that is ever open.
        self.into: dict[str, list] = {}
        self.out: dict[str, list] = {}
        firm: dict[str, float] = {}
        #: the most that generators and the import can give, and what storage can add
        running: dict[str, float] = {}
        stored: dict[str, float] = {}
        for frame, df in tables.items():
            for name, size in sizes[frame].items():
                row, key = df.loc[name], (frame, name)
                a, b = str(row["bus0"]), str(row["bus1"])
                if frame != "links":
                    pu, x = _hourly(n, frame, name, "s_max_pu", hours), _reactance(n, frame, row)  # fmt: skip
                    self._way(key, a, b, size, pu, 1.0, x, buses)
                    self._way(key, b, a, size, pu, 1.0, x, buses)
                    continue
                pu = _hourly(n, frame, name, "p_max_pu", hours)
                eff = float(_hourly(n, frame, name, "efficiency", hours).min())
                if name in import_links:
                    # Its outages and the grid's are drawn: here it is supply at the site's end.
                    for bus in {a, b} & electric:
                        share = max(min(eff, 1.0), 0.0) if bus == b else 1.0
                        _add(firm, bus, _sure(size, float(pu.min())) * share)
                        _add(running, bus, _product(size, pu * share).max())
                    continue
                if (
                    a not in electric or b in electric
                ):  # what an electrolyser makes is not firm
                    self._way(key, a, b, size, pu, eff, None, buses)
                back = -_hourly(n, frame, name, "p_min_pu", hours)
                if b not in electric or a in electric:
                    self._way(key, b, a, size, back, 1.0, None, buses)
        slack = slack_generator_mask(n.generators)
        for frame, _ in _SUPPLY:
            for name, size in sizes[frame].items():
                bus = str(getattr(n, frame).at[name, "bus"])
                if bus not in buses:
                    continue
                if frame != "generators":
                    # How long it lasts is not asked, so neither is how much it gives.
                    stored[bus] = math.inf
                elif not slack[name]:
                    pu = _hourly(n, frame, name, "p_max_pu", hours)
                    _add(running, bus, _product(size, pu).max())
                    if not _fuel_limited(n, name):
                        _add(firm, bus, _sure(size, float(pu.min())))
        self.at = {b: i for i, b in enumerate(sorted(buses))}
        self.firm, self.running, self.stored = (
            np.array([mw.get(b, 0.0) for b in self.at], dtype=float)
            for mw in (firm, running, stored)
        )
        #: every load at its highest hour in the period
        self.peak = np.zeros(len(self.at))
        for bus, mw in load.items():
            if bus in electric:
                self.peak[self.at[bus]] = np.max(mw[hours], initial=0.0)
        self.loads = {b for b, i in self.at.items() if self.peak[i] > 0}
        self.tail = np.array([self.at[w.start] for w in self.ways], dtype=int)
        self.head = np.array([self.at[w.end] for w in self.ways], dtype=int)
        self.gain = np.array([w.gain for w in self.ways], dtype=float)
        self.passive = np.array([w.x is not None for w in self.ways], dtype=bool)
        self.chosen = np.array([not math.isinf(w.mw.max()) for w in self.ways], dtype=bool)  # fmt: skip
        self.worst = np.array([_sure(1.0, w.mw.min()) if c else 0.0
                               for w, c in zip(self.ways, self.chosen)], dtype=float)  # fmt: skip
        self.watch = _Watch()

    @functools.cached_property
    def carrying(self) -> set | None:
        """The branches that carry something when firm supply covers every load; None when it can't, or that is in
        doubt. Any other branch can be done without."""
        try:
            short, _, used = self._flow(self.worst, self.firm, self.peak)
        except _InDoubt:
            return None
        return None if short.any() else {self.ways[i].key for i in used}

    def _way(self, key, a: str, b: str, size, pu, gain, x, buses) -> None:
        mw = _product(size, np.maximum(pu, 0.0) * max(gain, 0.0))
        if a in buses and b in buses and a != b and mw.any():
            self.ways.append(_Way(a, b, key, mw, gain, x))
            self.out.setdefault(a, []).append((b, key))
            self.into.setdefault(b, []).append((a, key))

    @functools.cached_property
    def states(self) -> np.ndarray:
        """What the ways carry (MW), one row for each different hour."""
        if not self.ways:
            return np.zeros((1, 0))
        return np.unique(np.array([w.mw for w in self.ways]), axis=1).T

    def _short(self, mw, buses) -> set[str]:
        """The loads that firm supply over the ways (``mw`` each) can leave short at the highest demand: those of
        ``buses`` where any is among them, all of ``buses`` where losses or a ring leave open which, else the others."""
        short = self._flow(mw, self.firm, self.peak)[0]
        found = {bus for bus in buses if short[self.at[bus]]}
        if found and self._is_linear(mw):
            last = np.zeros(len(self.at), dtype=bool)
            last[[self.at[bus] for bus in buses]] = True
            short = self._flow(mw, self.firm, self.peak, last)[0]
            if not short[last].any():
                found = set()
        return found or {bus for bus in self.loads if short[self.at[bus]]}

    def _is_linear(self, mw) -> bool:
        """Whether losses or a ring of lines need more than a maximum flow."""
        is_open = mw > 0
        return bool(np.any(self.gain[is_open] != 1.0)) or self._ring(
            is_open & self.passive
        )

    def _flow(
        self, mw, supply, demand, last=None
    ) -> tuple[np.ndarray, float, np.ndarray]:
        """Send the most from ``supply`` (MW per bus) over the ways (``mw`` each) to ``demand``. Returns the buses that
        can stay short, the share of the demand that is served, and the ways that carry something. ``last``: the loads
        that are served after all others, where the problem is linear."""
        total = float(demand.sum())
        if total <= 0:
            return np.zeros(len(self.at), dtype=bool), 1.0, np.zeros(0, dtype=int)
        self.watch.check()
        if self._is_linear(mw):
            return self._linear(np.minimum(mw, total), np.minimum(supply, _much(total)), demand, total, last)  # fmt: skip
        return self._maximum(mw, supply, demand, total)

    def _ring(self, lines: np.ndarray) -> bool:
        """Whether lines and transformers form a ring, two side by side included."""
        lines = np.flatnonzero(lines)
        if not lines.size:
            return False
        n = len(self.at)
        graph = coo_matrix((np.ones(lines.size), (self.tail[lines], self.head[lines])), shape=(n, n))  # fmt: skip
        parts = connected_components(graph, directed=False)[0]
        return len({self.ways[i].key for i in lines}) > n - parts

    def _maximum(self, mw, supply, demand, total) -> tuple[np.ndarray, float, np.ndarray]:  # fmt: skip
        n = len(self.at)
        source, sink, each = n, n + 1, np.arange(n)
        cap = coo_matrix(
            (
                np.minimum(np.concatenate([mw, supply, demand]), total),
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
        left.data[left.data <= _ROUNDING * _UNITS] = 0
        left.eliminate_zeros()
        found = breadth_first_order(
            left.T.tocsr(), sink, directed=True, return_predecessors=False
        )
        short = np.zeros(n + 2, dtype=bool)
        short[found] = True
        carried = np.asarray(best.flow[self.tail, self.head]).ravel() if self.ways else np.zeros(0)  # fmt: skip
        return (
            short[:n],
            best.flow_value / _UNITS,
            np.flatnonzero((carried > 0) & (mw > 0)),
        )

    def _linear(self, mw, supply, demand, total, last) -> tuple[np.ndarray, float, np.ndarray]:  # fmt: skip
        """The same with losses and, between lines and transformers, Kirchhoff's voltage law."""
        n, ways = len(self.at), np.flatnonzero(mw > 0)
        k = ways.size
        # One balance per bus: what arrives, less what leaves, plus supply, less what is served.
        rows = [self.head[ways], self.tail[ways], np.arange(n), np.arange(n)]
        cols = [np.arange(k), np.arange(k), k + np.arange(n), k + n + np.arange(n)]
        data = [self.gain[ways], -np.ones(k), np.ones(n), -np.ones(n)]
        # An angle per bus; a line's flow is the difference over its reactance.
        pairs: dict[tuple[str, str], list[int]] = {}
        for i in np.flatnonzero(self.passive[ways]):
            pairs.setdefault(self.ways[ways[i]].key, []).append(int(i))
        usual = float(np.median([self.ways[ways[i[0]]].x for i in pairs.values()] or [1.0]))  # fmt: skip
        for row, (i, *back) in enumerate(pairs.values(), n):
            way = ways[i]
            slope = usual / self.ways[way].x
            rows.append(np.full(3 + len(back), row))
            cols.append([i, *back, k + 2 * n + self.tail[way], k + 2 * n + self.head[way]])  # fmt: skip
            data.append([1.0, *(-1.0 for _ in back), -slope, slope])
        cost = np.zeros(k + 3 * n)
        cost[k + n : k + 2 * n] = -1.0
        if last is not None:
            cost[k + n : k + 2 * n][last] = -0.999
        most = np.concatenate([mw[ways] / self.gain[ways], supply, demand]) / total
        found = linprog(
            cost,
            A_eq=csr_matrix((np.concatenate(data), (np.concatenate(rows), np.concatenate(cols))),
                            shape=(n + len(pairs), k + 3 * n)),
            b_eq=np.zeros(n + len(pairs)),
            bounds=np.column_stack([np.concatenate([np.zeros(k + 2 * n), np.full(n, -np.inf)]),
                                    np.concatenate([most, np.full(n, np.inf)])]),
            method="highs",
        )  # fmt: skip
        if found.x is None:
            raise _InDoubt
        each = found.x[k + n : k + 2 * n]
        served = float(each.sum())
        # Which load goes short is a choice: it can be any, or with ``last`` those of this answer.
        short = (demand > 0) & (served < 1.0 - _ROUNDING)
        if last is not None:
            short = each < demand / total - _ROUNDING
        return short, served, ways[found.x[:k] > _ROUNDING / 100]

    def needed_by(self, key) -> set[str]:
        """The load buses that ``key`` brings supply to and that firm supply can't cover without it."""
        if self.carrying is not None and key not in self.carrying:
            return set()
        ends = [(w.start, w.end) for w in self.ways if w.key == key]
        others = np.array([w.key != key for w in self.ways], dtype=bool)
        needed: set[str] = set()
        mw = np.where(others, self.worst, 0.0)
        for a, b in ends:
            behind = _reach(b, self.out, key)
            found = behind & self.loads
            if not found:
                continue
            try:
                found = self._short(mw, found)
                # With it, firm supply covers every load, without it not: then it is the cause.
                if found and self.carrying is None and self._replaced(a, b, others, behind, key):  # fmt: skip
                    continue
            except _InDoubt:
                pass
            needed |= found
        return needed

    def _replaced(self, a: str, b: str, others, behind, key) -> bool:
        """Whether the loads get as much without the feed from ``a`` to ``b`` in every hour: from firm supply alone,
        and with more before the feed. Then its outage is no cause, however little supply there is."""
        before = _reach(a, self.into, key, around=b)
        far = np.array([bus in before for bus in self.at], dtype=bool)
        supplies = [self.firm]
        for more in (self.running, self.running + self.stored):
            supply = np.where(far, more, self.firm)
            if not any(np.array_equal(supply, x) for x in supplies):
                supplies.append(supply)
        # A way still to be built is no replacement. One that lies behind the feed only counts as built: without it, the
        # load is short with the feed or not.
        only = behind - _reach(a, self.out, key, around=b)
        beyond = np.array([w.start in only for w in self.ways], dtype=bool)
        built = [self.chosen | beyond | ~others]
        if not built[0].all():
            built.append(np.ones_like(beyond))
        # All together, those behind the feed, and each alone: another load may take what the site has to give whether
        # the feed is in or not.
        mine = sorted(self.at[bus] for bus in behind & self.loads)
        sets = list(dict.fromkeys([tuple(sorted(self.at[x] for x in self.loads)), tuple(mine),
                                   *((i,) for i in mine)]))  # fmt: skip
        for members, supply, state, there in itertools.product(sets, supplies, self.states, built):  # fmt: skip
            demand = np.zeros_like(self.peak)
            demand[list(members)] = self.peak[list(members)]
            mw = np.where(there, state, 0.0)
            alone = self._flow(np.where(others, mw, 0.0), supply, demand)[1]
            if alone >= 1.0 - _ROUNDING:
                continue
            if self._flow(mw, supply, demand)[1] - alone > _ROUNDING:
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
        self._watch = _Watch()

    def _needed(self, key) -> list[set[str]]:
        """Per period, the load buses that can't do without ``key``."""
        if key not in self._loads:
            self._loads[key] = [plan.needed_by(key) for plan in self.plans]
        return self._loads[key]

    def pockets(self, stop_event=None) -> list[Pocket]:
        """Each branch with outage data as a bound: out for its whole share of the periods that need it. Call without
        the lock: it can take ``_MOST_SECONDS``, ``no_data`` after it included. ``stop_event``: set, it raises
        ``mc.BatchStopped``."""
        self._watch = _Watch(stop_event, time.monotonic() + _MOST_SECONDS)
        for plan in self.plans:
            plan.watch = self._watch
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

    @property
    def unfinished(self) -> bool:
        """Whether the time was over before each branch was settled, so one may be named that has a second way."""
        return self._watch.is_over

    def no_data(self) -> list[dict]:
        """Those without outage data: in no figure, so the verdict names them beside itself."""
        return [
            {"name": key[1], "component": key[0], **buses_said(set().union(*loads))}
            for key, q in self.rates.items()
            if q is None and any(loads := self._needed(key))
        ]


def buses_said(buses) -> dict:
    """The buses behind a branch as a result stores them: the first few, shortened, and how many there are."""
    from services.adequacy.scope_statements import shown_name

    first = sorted(buses)[:_BUSES_NAMED]
    return {"buses": [shown_name(b) for b in first], "n_buses": len(buses)}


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
    blocks = period_blocks(n.snapshots)
    tables = _branches(n)
    plans = [
        _Plan(n, tables, sizes, slice(start, end), *site, load)
        for sizes, (_period, start, end) in zip(_sizes(n, tables, blocks), blocks)
    ] if found else []  # fmt: skip
    return Feeds(plans, found, len(n.snapshots))
