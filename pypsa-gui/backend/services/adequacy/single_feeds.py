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
* **Another way round** counts only with a size above zero, switched on, and
  open in every hour. Its size is not compared with the load (E4-18).
* A plan over several years is read in each of them.
"""

from __future__ import annotations

import math

import numpy as np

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


def _range(n, frame: str, name: str, attr: str) -> tuple[float, float]:
    """The lowest and highest value of a per-unit bound over the horizon."""
    series = getattr(n, f"{frame}_t")[attr]
    if name in series.columns:
        return float(series[name].min()), float(series[name].max())
    v = float(getattr(n, frame).at[name, attr])
    return v, v


def _reach(start, ways: dict, without: str) -> set[str]:
    """The buses at the end of ``ways`` from ``start``, not through ``without``."""
    seen, todo = {start}, [start]
    while todo:
        for bus, branch in ways.get(todo.pop(), ()):
            if branch != without and bus not in seen:
                seen.add(bus)
                todo.append(bus)
    return seen


class _Plan:
    """The site in one investment period."""

    def __init__(self, n, period, buses, electric, import_links, built) -> None:
        from services.adequacy.activity import active_mask

        on = {
            frame: {str(k) for k, v in active_mask(n, frame, period).items() if bool(v)}
            for frame, _ in (*_BRANCHES, *_SUPPLY, ("loads", ""))
        }
        self.electric = electric
        #: branch key -> (from, to) for each way it can ever carry power
        self.feeds: dict[tuple[str, str], list[tuple[str, str]]] = {}
        # ``into``/``out``: ways that are ever open; ``sure``: always open.
        self.into: dict[str, list] = {}
        self.out: dict[str, list] = {}
        self.sure_into: dict[str, list] = {}
        self.sure_out: dict[str, list] = {}
        self.sources: set[str] = set()
        self.firm: dict[str, float] = {}
        self.fuelled: list[tuple[str, str, float]] = []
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
                    for way in (ends, ends[::-1]):
                        self._way((frame, name), *way, sure=size > 0, buses=buses)
        for frame, col in _SUPPLY:
            df = getattr(n, frame)
            for name in map(str, df.index):
                bus, size = str(df.at[name, "bus"]), _size(df, name, col, built)
                if name not in on[frame] or bus not in buses or size <= 0:
                    continue
                low = high = 1.0
                if frame == "generators":
                    low, high = _range(n, frame, name, "p_max_pu")
                if high <= 0:
                    continue
                self.sources.add(bus)
                if math.isinf(size) or (frame == "generators" and low > 0):
                    self._add_firm(bus, size if math.isinf(size) else size * low)
        demand = n.get_switchable_as_dense("Load", "p_set")
        #: bus -> its demand in each hour
        self.demand: dict[str, np.ndarray] = {}
        for name, bus in n.loads.bus.astype(str).items():
            if str(name) in on["loads"] and bus in electric:
                p = demand[name].to_numpy(dtype=float).clip(min=0.0)
                if p.max(initial=0.0) > 0:
                    self.demand[bus] = self.demand.get(bus, 0.0) + p

    def _add_firm(self, bus: str, mw: float) -> None:
        self.firm[bus] = self.firm.get(bus, 0.0) + mw

    def _way(self, key, a: str, b: str, *, sure: bool, buses) -> None:
        if a not in buses or b not in buses or a == b:
            return
        if a in self.electric and b in self.electric:
            self.feeds.setdefault(key, []).append((a, b))
        self.out.setdefault(a, []).append((b, key))
        self.into.setdefault(b, []).append((a, key))
        if sure:
            self.sure_out.setdefault(a, []).append((b, key))
            self.sure_into.setdefault(b, []).append((a, key))

    def _link(self, n, name: str, size: float, buses, is_import: bool) -> None:
        df = n.links
        a, b = str(df.at[name, "bus0"]), str(df.at[name, "bus1"])
        low, high = _range(n, "links", name, "p_max_pu")
        back_low, back_high = _range(n, "links", name, "p_min_pu")
        if is_import:
            # The grid itself is counted on its own side of the link.
            for bus in {a, b} & self.electric:
                self.sources.add(bus)
                self._add_firm(bus, size * max(low, 0.0) if size else 0.0)
            return
        key, eff = ("links", name), _range(n, "links", name, "efficiency")[0]
        if high > 0 and eff > 0:
            self._way(key, a, b, sure=size > 0 and low > 0, buses=buses)
            if a in buses and a not in self.electric and b in self.electric and low > 0:
                self.fuelled.append((a, b, size * low * eff))
        if back_low < 0:
            self._way(key, b, a, sure=size > 0 and back_high < 0, buses=buses)

    def needed_by(self, key) -> set[str]:
        """The load buses that ``key`` brings supply to and that firm supply
        can't reach for their peak without it."""
        short: set[str] = set()
        for a, b in self.feeds.get(key, ()):
            if b in _reach(a, self.sure_out, key):
                continue
            brings = _reach(a, self.into, key) & self.sources
            if not brings:
                continue
            left = _reach(b, self.out, key) & set(self.demand)
            while left:
                bus = left.pop()
                area = _reach(bus, self.sure_into, key)
                # The buses that see the same supply share its answer.
                same = area & _reach(bus, self.sure_out, key)
                left -= same
                if brings <= area:
                    continue
                supply = sum(self.firm.get(x, 0.0) for x in area & self.electric) + sum(
                    mw
                    for fuel, x, mw in self.fuelled
                    if x in area
                    and any(
                        self.firm.get(y, 0.0) > 0 and y not in self.electric
                        for y in _reach(fuel, self.sure_into, key)
                    )
                )
                need = sum(self.demand[x] for x in area if x in self.demand)
                if supply < float(np.max(need)) * (1 - 1e-9):
                    short |= same & set(self.demand)
        return short


def uncounted_feeds(n, *, hub_buses, import_links, counted) -> list[dict]:
    """``[{name, component, loads, has_rate}]`` in network order: the links, lines
    and transformers of the site that a load can't do without and that no row in
    ``counted`` (link names) stands for. One that never fails is left out.
    ``has_rate`` is False without outage data; a rate without a repair time still
    is one. ``no_way_round`` is added, True, where nothing a sizing loop may
    build replaces the feed."""
    from services.adequacy.activity import period_blocks
    from services.adequacy.metrics import electrical_columns
    from services.adequacy.occurrence import resolve_outage_params

    buses = {str(b) for b in hub_buses}
    electric = {str(b) for b in electrical_columns(n, sorted(buses))}
    imports = {str(x) for x in import_links}
    periods = [label for label, _, _ in period_blocks(n.snapshots)]
    now, later = (
        [_Plan(n, p, buses, electric, imports, built) for p in periods]
        for built in (False, True)
    )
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
            fixed = any(plan.needed_by(key) for plan in later)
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


def buses_to_build_at(n, buses) -> set[str]:
    """The ``buses`` where a sizing loop may build supply of its own."""
    from services.adequacy.metrics import electrical_columns

    buses = {str(b) for b in buses}
    out: set[str] = set()
    for frame, col in _SUPPLY:
        df = getattr(n, frame)
        if not df.empty:
            out |= set(df.bus[df[f"{col}_extendable"].astype(bool)].astype(str))
    links = n.links[n.links["p_nom_extendable"].astype(bool)]
    electric = set(electrical_columns(n, sorted(set(links.bus0.astype(str)))))
    out |= set(links.bus1[~links.bus0.astype(str).isin(electric)].astype(str))
    return out & buses
