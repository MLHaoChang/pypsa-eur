"""The reserve margin's network for one period, as the equations in ``deliverable`` read it (issue 07)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np

from services.solver.deliverable import Arc, Group, Supply, firm_capacity

VARIABLE = {
    "lines": "Line-s_nom",
    "transformers": "Transformer-s_nom",
    "links": "Link-p_nom",
}


@dataclass(frozen=True)
class Way:
    """One way of a branch over all hours: MW that can leave ``a``, or MW per MW of size when ``extendable``."""

    branch: tuple[str, str]
    a: str
    b: str
    mw: np.ndarray
    eff: np.ndarray
    extendable: bool
    availability: float = 1.0


def ordinary_ways(n, imports) -> list[Way]:
    from services.adequacy.supply_reach import BRANCHES, branch_ways

    out = []
    for comp in BRANCHES:
        for name in getattr(n, comp).index:
            if comp == "links" and str(name) in imports:
                continue
            extendable, ways = branch_ways(n, comp, name)
            out += [
                Way((comp, str(name)), a, b, mw, eff, extendable)
                for (a, b), (mw, eff) in ways.items()
            ]
    return out


def import_ways(n, caps: dict[str, tuple[float, float]]) -> list[Way]:
    """The grid imports with what they deliver in the period and their availability (``_import_link_caps``)."""
    one = np.ones(len(n.snapshots))
    return [
        Way(
            ("links", lk),
            str(n.links.at[lk, "bus0"]),
            str(n.links.at[lk, "bus1"]),
            one * mw,
            one,
            False,
            a,
        )
        for lk, (mw, a) in caps.items()
        if mw > 0
    ]


SITE = "the site"  # stands for all its buses where there is no load to measure at


def site_ways(site: set[str], hours: int) -> list[Way]:
    one = np.ones(hours)
    return [Way(("site", b), b, SITE, one * np.inf, one, False) for b in sorted(site)]


def states(rows, hours: np.ndarray) -> list[np.ndarray]:
    """``hours`` split into groups in which every row keeps its value, in order of first appearance."""
    varying = [
        v for r in rows if ((v := np.asarray(r, dtype=float)[hours]) != v[:1]).any()
    ]
    if not varying:
        return [hours]
    _u, first, state = np.unique(
        np.round(np.vstack(varying), 9), axis=1, return_index=True, return_inverse=True
    )
    state = np.ravel(state)
    return [hours[state == k] for k in np.argsort(first)]


@dataclass(frozen=True)
class PeriodFlow:
    """One period: its groups of peak hours with open sizes, and how today's single sum can stand in for them.

    ``whole``: every counted supply and every load are in one place, nothing on the way can bind.
    ``simple``: the loads and all supplies to be sized are, so only the fixed supplies need the equations."""

    groups: tuple[Group, ...]
    whole: bool
    simple: bool
    load_buses: dict[str, tuple[str, ...]] = field(default_factory=dict)  # by the place they are joined in

    def firm(self, sizes: dict) -> dict:
        """``firm_capacity`` with the open sizes filled in from ``sizes``; one that is missing counts 0."""
        return firm_capacity([sized(g, sizes) for g in self.groups])


def limiting_loads(flow: PeriodFlow, got: dict, factor: float) -> dict | None:
    """The loads that hold the firm capacity ``got`` (``PeriodFlow.firm``) down: what reaches them and what they
    need with the margin (``factor`` times their part of the peak). None when that is every load."""
    need: dict[str, float] = {}
    for g in flow.groups:
        for at, mw in g.loads.items():
            need[at] = need.get(at, 0.0) + g.hours * mw
    held = [at for at in got["limiting"] if need.get(at)]
    if not held or len(held) == len(need):
        return None
    mw = sum(need[at] for at in held)
    buses = sorted({b for at in held for b in flow.load_buses.get(at, (at,))})
    return {"buses": buses, "reaches_mw": got["factor"] * mw, "needs_mw": factor * mw}


def sized(group: Group, sizes: dict) -> Group:
    return replace(
        group,
        supplies=tuple(
            s if s.mw is not None else replace(s, mw=float(sizes.get(s.name) or 0.0))
            for s in group.supplies
        ),
        sizes={
            b: float(sizes.get(b) or 0.0) if mw is None else mw
            for b, mw in group.sizes.items()
        },
    )


def period_flow(
    groups: list[tuple],
    ways: list[Way],
    load_mw: dict[str, np.ndarray],
    peak: float,
    most: float,
):
    """``groups``: ``[(hours, [(key, bus, MW or None, availability)])]``. ``load_mw``: MW per bus and hour. The
    loads of every hour are scaled so that together they give the peak. ``most``: the most all supplies together
    can ever have, so that a branch which passes it never binds."""
    total = sum(len(h) for h, _s in groups)
    out, whole, simple = [], True, True
    load_buses: dict[str, set[str]] = {}
    for hours, members in groups:
        k = hours[0]
        arcs, sizes, joined = [], {}, _Joined()
        both: dict[tuple, set] = {}
        for w in ways:
            mw, eff = float(w.mw[k]), float(w.eff[k])
            if mw <= 0 or eff <= 0:
                continue
            arcs.append(Arc(w.branch, w.a, w.b, mw, eff, w.availability))
            sizes[w.branch] = None if w.extendable else 1.0
            if not w.extendable and mw >= most and eff == 1.0 and w.availability == 1.0:
                both.setdefault(w.branch, set()).add((w.a, w.b))
        for pairs in both.values():
            for a, b in pairs:
                if (b, a) in pairs:
                    joined.join(a, b)
        now = {b: float(mw[k]) for b, mw in load_mw.items() if mw[k] > 0}
        scale = peak / sum(now.values()) if now else 0.0
        loads: dict[str, float] = {}
        for b, mw in now.items():
            loads[joined.of(b)] = loads.get(joined.of(b), 0.0) + mw * scale
            load_buses.setdefault(joined.of(b), set()).add(b)
        supplies = [
            Supply(key, joined.of(bus), mw, weight) for key, bus, mw, weight in members
        ]
        arcs = [replace(a, a=joined.of(a.a), b=joined.of(a.b)) for a in arcs]
        arcs = [a for a in arcs if a.a != a.b]
        out.append(
            Group(
                len(hours) / total,
                tuple(supplies),
                tuple(arcs),
                loads,
                {b: mw for b, mw in sizes.items() if any(a.branch == b for a in arcs)},
            )
        )
        place = set(loads)
        counted = [s for s in supplies if s.weight > 0 and s.mw != 0]
        simple &= len(place) == 1 and all(
            s.bus in place for s in counted if s.mw is None
        )
        simple &= not any(mw is None for mw in out[-1].sizes.values())
        whole &= len(place) == 1 and all(s.bus in place for s in counted)
    return PeriodFlow(tuple(out), whole, simple, {at: tuple(sorted(b)) for at, b in load_buses.items()})


class _Joined:
    """Buses between which nothing can bind, as one."""

    def __init__(self):
        self.up: dict[str, str] = {}

    def of(self, b: str) -> str:
        while b in self.up:
            b = self.up[b]
        return b

    def join(self, a: str, b: str) -> None:
        a, b = self.of(a), self.of(b)
        if a != b:
            self.up[max(a, b)] = min(a, b)


def only_imports_bind(
    flow: PeriodFlow, largest: dict, imports: set[str], electrical: set[str]
) -> bool:
    """Whether the firm capacity, as it stands and at the largest sizes, is the one with every other branch
    between electrical buses taken as endless and lossless, as before issue 07. No with a branch to be sized."""
    if any(mw is None for g in flow.groups for mw in g.sizes.values()):
        return False

    def free(g: Group) -> Group:
        kept = [a for a in g.arcs if a.branch[0] == "links" and a.branch[1] in imports]
        rest = [a for a in g.arcs if a not in kept and {a.a, a.b} <= electrical]
        arcs = [*kept, *(replace(a, share=np.inf, eff=1.0) for a in rest)]
        to_load = [Arc(("load", b), b, SITE, np.inf) for b in g.loads]
        sizes = {**g.sizes, **{a.branch: 1.0 for a in to_load}}
        return replace(
            g, arcs=(*arcs, *to_load), loads={SITE: sum(g.loads.values())}, sizes=sizes
        )

    before = replace(flow, groups=tuple(free(g) for g in flow.groups))
    return all(
        np.isclose(flow.firm(at)["firm_mw"], before.firm(at)["firm_mw"], rtol=0, atol=1e-6)
        for at in ({}, largest)
    )


def add_to_model(n, flow: PeriodFlow, factor: float, name: str, members: dict) -> bool:
    """The period's equations as constraints: every load covered ``factor`` times, with the sizes the solve chooses
    as variables. False when it chooses none, so that there is nothing to constrain."""
    import xarray as xr

    from services.solver.deliverable import program

    p = program(list(flow.groups))
    size = {}
    for key in {s for _t, s, _mw in p.limits if s is not None}:
        var, at = (
            (members[key]["var"], members[key]["name"])
            if key in members
            else (VARIABLE[key[0]], key[1])
        )
        if var in n.model.variables and at in n.model.variables[var].indexes["name"]:
            size[key] = n.model.variables[var].sel(name=at)
    if not size:
        return False
    cols = np.arange(len(p.columns))
    x = n.model.add_variables(
        lower=0.0,
        upper=xr.DataArray(p.upper, dims="flow", coords={"flow": cols}),
        name=f"{name}_flow",
    )

    def total(terms: dict[int, float]):
        at = np.fromiter(terms, int)
        return (
            x.sel(flow=at)
            * xr.DataArray(list(terms.values()), dims="flow", coords={"flow": at})
        ).sum()

    for i, terms in enumerate(p.balance):
        n.model.add_constraints(total(terms) == 0, name=f"{name}_balance_{i}")
    for i, (terms, key, mw) in enumerate(p.limits):
        row = total(terms) if key not in size else total(terms) - size[key]
        n.model.add_constraints(row <= mw, name=f"{name}_limit_{i}")
    for bus, mw in p.loads.items():
        if not p.arrive.get(bus):
            raise ValueError(
                f"The reserve margin can't hold: no supply reaches the load at bus “{bus}”."
            )
        n.model.add_constraints(
            total(p.arrive[bus]) >= factor * mw, name=f"{name}_{bus}"
        )
    return True
