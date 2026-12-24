"""The reserve margin's network for one period, as the equations in ``deliverable`` read it (issue 07)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from services.solver.deliverable import Arc, Group, Supply, firm_capacity

VARIABLE = {
    "lines": "Line-s_nom",
    "transformers": "Transformer-s_nom",
    "links": "Link-p_nom",
}


# The solve holds the flows of all different peak hours at once. Measured with HiGHS on 20 buses, whole solves:
# 60,000 flows 8 s, 150,000 17 s, 450,000 72 s and 1.4 GB, 2,000,000 578 s and 5.8 GB. The limit is set by the memory.
MOST_IN_SOLVE = 2_000_000
_SECONDS_AT_450_000 = 72.0
# 100 meshed buses with 340,000 flows, whole solves: 144 to 167 s, and 78 s without the equations of the rings.
_RINGS_TAKE = 2.0


def longer_solve_text(flows: list[int], groups: int, rings: bool = False) -> str | None:
    """How long the margin makes the solve, with ``flows`` per period. None below a minute."""
    minutes = sum(_SECONDS_AT_450_000 * (f / 450_000) ** 1.4 for f in flows) / 60.0
    minutes *= _RINGS_TAKE if rings else 1.0
    if minutes < 1.0:
        return None
    long = f"{minutes:.0f} min" if minutes < 90 else f"{minutes / 60:.0f} h"
    return (
        f"The reserve margin makes this solve longer, by roughly {long}: its peak hours have {groups:,} different "
        "combinations of loads and connections. A lower number of peak hours shortens the solve, but then fewer "
        "hours count towards the margin."
    )


def too_large_message(flows: int, groups: int) -> str:
    return (
        f"The solve can't choose sizes under the reserve margin on this network: with {groups:,} different peak "
        f"hours it needs {flows:,} flows, and its memory is planned for {MOST_IN_SOLVE:,}. A lower number of peak "
        "hours makes it smaller, and so do fixed sizes for the connections and the supplies behind them. Both "
        "change what is calculated: fewer hours count towards the margin, or the solve no longer chooses those "
        "sizes."
    )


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
    forward: bool = True  # from the branch's bus0 to its bus1, or a link


def ordinary_ways(n, imports) -> list[Way]:
    from services.adequacy.supply_reach import BRANCHES, branch_ways

    out = []
    for comp in BRANCHES:
        for name in getattr(n, comp).index:
            if comp == "links" and str(name) in imports:
                continue
            extendable, ways = branch_ways(n, comp, name)
            bus0 = str(getattr(n, comp).at[name, "bus0"])
            out += [
                Way(
                    (comp, str(name)),
                    a,
                    b,
                    mw,
                    eff,
                    extendable,
                    forward=comp == "links" or a == bus0,
                )
                for (a, b), (mw, eff) in ways.items()
            ]
    return out


@dataclass(frozen=True)
class Line:
    """A line or transformer in a ring. ``x``: the impedance PyPSA's solve takes for it, that of today's size, or
    None where it has none. ``x_per``: the impedance it has at a size of ``per`` MW, for the size it gets."""

    bus0: str
    bus1: str
    x: float | None
    x_per: float
    per: float


def impedances(n, ways: list[Way]) -> dict[tuple[str, str], Line]:
    """Every line and transformer that lies in a ring. Empty for most networks, at the cost of one look."""
    import pypsa

    ringed = ring_branches(ways, None, np.inf)
    if not ringed:
        return {}
    # Working them out writes to the network, and ``n`` is only read here.
    now, sized = pypsa.Network(), pypsa.Network()
    for net in (now, sized):
        for comp in (
            "buses",
            "line_types",
            "transformer_types",
            "lines",
            "transformers",
        ):
            getattr(net.c, comp).static = getattr(n, comp).copy()
        for comp in ("lines", "transformers"):
            df = getattr(net, comp)
            df["s_nom"] = pd.to_numeric(df.s_nom, errors="coerce").fillna(0.0)
    # Without a size there is no impedance to scale from: then that of 1 MVA, or of one line of its type.
    per = {comp: getattr(now, comp).s_nom.copy() for comp in ("lines", "transformers")}
    none = {comp: mw <= 0 for comp, mw in per.items()}
    typed = none["lines"] & n.lines.type.isin(n.line_types.index)
    sized.lines.loc[typed, "num_parallel"] = 1.0
    kv = n.lines.bus0.map(n.buses.v_nom)
    per["lines"][typed] = (np.sqrt(3) * n.lines.type.map(n.line_types.i_nom) * kv)[
        typed
    ]
    per["transformers"][none["transformers"]] = sized.transformers.loc[
        none["transformers"], "s_nom"
    ] = 1.0
    for net in (now, sized):
        try:
            net.calculate_dependent_values()
        except ValueError:  # a type that isn't there: the solve refuses it too
            for comp in ("lines", "transformers"):
                getattr(net, comp)[["x_pu_eff", "r_pu_eff"]] = np.nan
    ac = n.buses.carrier == "AC"

    def of(net, comp: str, name: str, bus0: str) -> float:
        return float(
            getattr(net, comp).at[name, "x_pu_eff" if ac[bus0] else "r_pu_eff"]
        )

    out = {}
    for comp, name in ringed:
        row = getattr(n, comp).loc[name]
        x, x_per = (of(net, comp, name, row.bus0) for net in (now, sized))
        out[comp, name] = Line(
            str(row.bus0),
            str(row.bus1),
            x if np.isfinite(x) else None,
            x_per,
            float(per[comp][name]),
        )
    return out


def dead_in_a_ring(n, period, hours: np.ndarray) -> list[str]:
    """The lines and transformers of rings that can carry nothing in one of ``hours``, though they are there: shut,
    or without a size. For the margin that is an open switch. PyPSA's solve keeps such a line in its ring, and then
    less power goes around it (E1-41)."""
    from services.adequacy.supply_reach import _number, _per_hour
    from services.solver.adequacy import active_mask

    every, dead = [], set()
    for comp in ("lines", "transformers"):
        df = getattr(n, comp)
        there = active_mask(n, comp, period)
        for name in df.index[
            there.reindex(df.index, fill_value=False).to_numpy(dtype=bool)
        ]:
            r = df.loc[name]
            size = _number(
                r, "s_nom"
            )  # one that can't be read counts as none, as in ``branch_ways``
            if size <= 0 and (r.s_nom_extendable or comp == "transformers"):
                continue
            mw = _per_hour(n, comp, name, "s_max_pu", 1.0) * (
                1.0 if r.s_nom_extendable else size
            )
            if (mw[hours] <= 0).any():
                dead.add((comp, str(name)))
            one = np.ones(len(mw))
            every.append(
                Way((comp, str(name)), str(r.bus0), str(r.bus1), one, one, False)
            )
    return (
        sorted(name for _c, name in dead & set(ring_branches(every, hours, np.inf)))
        if dead
        else []
    )


def import_ways(n, caps: dict[str, tuple[float, float, float]]) -> list[Way]:
    """The grid imports: what they can send in the period, their efficiency and their availability
    (``_import_link_caps``)."""
    one = np.ones(len(n.snapshots))
    return [
        Way(
            ("links", lk),
            str(n.links.at[lk, "bus0"]),
            str(n.links.at[lk, "bus1"]),
            one * mw,
            one * eff,
            False,
            a,
        )
        for lk, (mw, eff, a) in caps.items()
        if mw > 0 and eff > 0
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
    """One period: its different peak hours with open sizes, and how a single sum can stand in for them.

    **The rule (MARGIN-HOUR-1): the lowest peak hour decides.** Every hour counts with its own connections and its
    actual loads, and the period's factor is the lowest of theirs, times the peak in MW. ``firm`` says so for known
    sizes. In the solve, one factor for all hours does (``add_to_model``). The credit a supply gets from its weather
    profile is the average over all peak hours, not that of the single hour.

    ``whole``: every counted supply and every load are in one place, nothing on the way can bind.
    ``simple``: the loads and all supplies to be sized are, so only the fixed supplies need the equations."""

    groups: tuple[Group, ...]
    whole: bool
    simple: bool
    peak: float
    # Per group: its hours (positions in the snapshots), the one with the largest load first, and their total load.
    hours: tuple[np.ndarray, ...] = ()
    totals: tuple[np.ndarray, ...] = ()
    # Per group: the ways that are shut there and open at another time.
    shut: tuple[tuple[tuple, ...], ...] = ()
    load_buses: dict[str, tuple[str, ...]] = field(
        default_factory=dict
    )  # by the place they are joined in
    lines: dict[tuple[str, str], Line] = field(default_factory=dict)  # ``impedances``

    @property
    def open(self) -> bool:
        """Whether the solve still has a size to choose."""
        return any(s.mw is None for g in self.groups for s in g.supplies) or any(
            mw is None for g in self.groups for mw in g.sizes.values()
        )

    def resized(self, sizes: dict) -> list[str]:
        """The lines and transformers of rings whose size changed, and so their impedance. A plain line with 0 MW today
        keeps the one it has: there is no size to scale it from."""
        return sorted(
            {
                b[1]
                for g in self.groups
                for b, _b0, _b1, x in g.ringed
                if g.sizes.get(b, 1.0) is None
                and (mw := sizes.get(b) or 0.0) > 0
                and self.lines[b].per > 0
                and (x is None or abs(mw - self.lines[b].per) > 1e-3)
            }
        )

    def built(self, sizes: dict) -> PeriodFlow:
        """With the impedances that lines and transformers of these sizes have. The solve keeps today's."""

        def scaled(g: Group) -> Group:
            lines = []
            for b, b0, b1, x in g.ringed:
                if b in g.sizes and g.sizes[b] is None:
                    mw, line = sizes.get(b) or 0.0, self.lines[b]
                    if mw <= 0:
                        continue
                    x = line.x_per * line.per / mw if line.per > 0 else line.x_per
                    x = x if np.isfinite(x) else None
                lines.append((b, b0, b1, x))
            return replace(g, ringed=tuple(lines))

        return replace(self, groups=tuple(map(scaled, self.groups)))

    def firm(self, sizes: dict, until: float | None = None) -> dict:
        """``firm_mw`` and ``by_supply`` of the hour that decides (``at``, its group) and every group's own result,
        with the open sizes filled in from ``sizes``; one that is missing counts 0."""
        groups = [sized(g, sizes) for g in self.groups]
        each, flows = firm_capacity(groups, until)
        at = min(
            range(len(each)),
            key=lambda g: (round(each[g]["factor"], 9), -self.totals[g][0]),
        )
        return {
            "firm_mw": each[at]["factor"] * self.peak,
            "by_supply": each[at]["by_supply"],
            "at": at,
            "groups": each,
            "sized": groups,
            "flows": flows,
        }


def deciding_hour(flow: PeriodFlow, got: dict, factor: float) -> dict:
    """The hour that decides ``got`` (``PeriodFlow.firm``): the loads that hold it down (none named when they are
    all the loads there are), what reaches them and what they need with the margin (``factor`` times the load), the
    branches that are shut or at their limit on the way to them, those at their limit that hold back their ring
    (``split_by``), and in how many peak hours the loads fall short.
    ``next``: the lowest hour with another cause."""
    each = got["groups"]

    def cause(g: int) -> tuple[list, list]:
        group, one = flow.groups[g], each[g]
        held = set(one["dark"] or one["limiting"])
        full = set(one["at_limit"])
        while more := {
            a.a
            for a in group.arcs
            if a.b in held and a.a not in held and a.branch not in full
        }:
            held |= more
        # Where a supply is, or could send from if every branch were open.
        fed = {
            s.bus for h in flow.groups for s in h.supplies if s.mw != 0 and s.weight > 0
        }
        ways = [(a.a, a.b) for a in group.arcs] + [(a, b) for _w, a, b in flow.shut[g]]
        while more := {b for a, b in ways if a in fed and b not in fed}:
            fed |= more
        shut = {
            w for w, a, b in flow.shut[g] if b in held and a not in held and a in fed
        }
        return sorted(name for _c, name in shut), sorted(
            name
            for a in group.arcs
            if a.branch in full and a.b in held
            for name in [a.branch[1]]
        )

    def firm(g: int) -> float:
        return each[g]["factor"] * flow.peak

    def splits(g: int, full: list) -> list[str]:
        """Those of ``full`` in rings, where the hour would be covered better if power could choose its way."""
        group = got["sized"][g]
        ringed = {b[1] for b, *_r in group.ringed} & set(full)
        if not ringed:
            return []
        (free,), _flows = firm_capacity([replace(group, ringed=())])
        return sorted(ringed) if free["factor"] > each[g]["factor"] * (1 + 1e-6) else []

    at = got["at"]
    group, one = flow.groups[at], each[at]
    held = one["dark"] or one["limiting"]
    shut, full = cause(at)
    if not one["dark"] and set(held) == {b for g in flow.groups for b in g.loads}:
        held = []
    load = sum(group.loads[b] for b in held or group.loads)
    out = {
        "at": int(flow.hours[at][0]),
        "load_mw": float(flow.totals[at][0]),
        "arrives_mw": one["factor"] * float(flow.totals[at][0]),
        "buses": sorted({b for h in held for b in flow.load_buses.get(h, (h,))}),
        "reaches_mw": one["factor"] * load,
        "needs_mw": factor * load,
        "hours_short": sum(
            int((each[g]["factor"] * total[0] < factor * total * (1 - 1e-9)).sum())
            for g, total in enumerate(flow.totals)
        ),
        "shut": shut,
        "at_limit": sorted(set(full)),
        "split_by": splits(at, full),
        "uncounted": [],
        "next": None,
    }
    for g in sorted(range(len(each)), key=lambda g: each[g]["factor"]):
        if g != at and np.isfinite(firm(g)) and (why := cause(g)) != (shut, full):
            out["next"] = {
                "at": int(flow.hours[g][0]),
                "firm_mw": firm(g),
                "shut": why[0],
                "at_limit": sorted(set(why[1])),
                "split_by": splits(g, why[1]),
            }
            break
    return out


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
    lines: dict[tuple[str, str], Line] | None = None,
):
    """``lines``: ``impedances``. ``groups``: ``[(hours, [(key, bus, MW or None, availability)])]``, hours in which every load keeps its part.
    ``load_mw``: MW per bus and hour. ``most``: the most all supplies together can ever have, so that a branch
    which passes it never binds. Of hours that are alike, the one with the largest load stands for all."""
    together = sum(load_mw.values()) if load_mw else np.zeros(1)
    out: dict[tuple, tuple] = {}
    whole = simple = True
    lines = lines or {}
    passive = [w for w in ways if w.branch in lines]
    rings_at: dict[tuple, tuple] = {}
    load_buses: dict[str, set[str]] = {}
    for hours, members in groups:
        if not load_mw or not together[hours].any():
            continue  # nothing to cover
        hours = hours[np.argsort(-together[hours], kind="stable")]
        k = hours[0]
        arcs, sizes, joined, shut = [], {}, _Joined(), []
        both: dict[tuple, set] = {}
        state = tuple((bool(w.mw[k] > 0), bool(w.mw[k] >= most)) for w in passive)
        if state not in rings_at:
            rings_at[state] = tuple(
                (b, lines[b].bus0, lines[b].bus1, lines[b].x)
                for b in ring_branches(passive, hours[:1], most)
            )
        ringed = rings_at[state]
        held = {b for b, *_r in ringed}
        for w in ways:
            mw, eff = float(w.mw[k]), float(w.eff[k])
            if mw <= 0 or eff <= 0:
                if (w.mw > 0).any():
                    shut.append((w.branch, w.a, w.b))
                continue
            arcs.append(Arc(w.branch, w.a, w.b, mw, eff, w.availability, w.forward))
            sizes[w.branch] = None if w.extendable else 1.0
            if (
                not w.extendable
                and mw >= most
                and eff == 1.0
                and w.availability == 1.0
                and w.branch not in held
            ):
                both.setdefault(w.branch, set()).add((w.a, w.b))
        for pairs in both.values():
            for a, b in pairs:
                if (b, a) in pairs:
                    joined.join(a, b)
        loads: dict[str, float] = {}
        for b, mw in load_mw.items():
            if mw[k] > 0:
                loads[joined.of(b)] = loads.get(joined.of(b), 0.0) + float(mw[k])
                load_buses.setdefault(joined.of(b), set()).add(b)
        supplies = [
            Supply(key, joined.of(bus), mw, weight) for key, bus, mw, weight in members
        ]
        if joined.up:
            arcs = [replace(a, a=joined.of(a.a), b=joined.of(a.b)) for a in arcs]
        arcs = [a for a in arcs if a.a != a.b or a.branch in held]
        left = {a.branch for a in arcs}
        group = Group(
            tuple(supplies),
            tuple(arcs),
            loads,
            {b: mw for b, mw in sizes.items() if b in left},
            ringed,
        )
        total = sum(loads.values())
        alike = (
            group.supplies,
            group.arcs,
            group.ringed,
            tuple(sorted((b, round(mw / total, 9)) for b, mw in loads.items())),
        )
        closed = tuple((b, joined.of(x), joined.of(y)) for b, x, y in shut)
        if alike in out:
            _g, before, _c = out[alike]
            hours = np.concatenate([before, hours])
            hours = hours[np.argsort(-together[hours], kind="stable")]
            if hours[0] == before[0]:
                group, closed = _g, _c
        out[alike] = (group, hours, closed)
        place = set(loads)
        counted = [s for s in supplies if s.weight > 0 and s.mw != 0]
        simple &= len(place) == 1 and all(
            s.bus in place for s in counted if s.mw is None
        )
        simple &= not any(mw is None for mw in group.sizes.values())
        whole &= len(place) == 1 and all(s.bus in place for s in counted)
    found = tuple(out.values())
    alone = len(found) == 1 and not any(
        len(h) and not together[h].any() for h, _m in groups
    )
    return PeriodFlow(
        tuple(g for g, _h, _c in found),
        whole and alone,
        simple and alone,
        peak,
        tuple(h for _g, h, _c in found),
        tuple(together[h] for _g, h, _c in found),
        tuple(c for _g, _h, c in found),
        {at: tuple(sorted(b)) for at, b in load_buses.items()},
        lines,
    )


def seen(
    ways: list[Way], load_mw: dict[str, np.ndarray], hours: np.ndarray, most: float
) -> list[np.ndarray]:
    """What tells one peak hour from another (``states``): the branches' limits, up to the most that all supplies
    can have, and each load's part. Buses between which nothing can bind in any of these hours count as one."""
    joined, both = _Joined(), {}
    held = set(ring_branches(ways, hours, most))
    for w in ways:
        if (
            not w.extendable
            and w.availability == 1.0
            and w.branch not in held
            and (w.mw[hours] >= most).all()
            and (w.eff[hours] == 1.0).all()
        ):
            both.setdefault(w.branch, set()).add((w.a, w.b))
    for pairs in both.values():
        for a, b in pairs:
            if (b, a) in pairs:
                joined.join(a, b)
    rows = [
        x
        for w in ways
        if joined.of(w.a) != joined.of(w.b) or w.branch in held
        for x in (w.mw if w.extendable else np.minimum(w.mw, most), w.eff)
    ]
    loads: dict[str, np.ndarray] = {}
    for b, mw in load_mw.items():
        loads[joined.of(b)] = loads.get(joined.of(b), 0.0) + mw
    if len(loads) > 1:
        together = sum(loads.values())
        rows += [
            np.divide(mw, together, out=np.zeros(len(mw)), where=together > 0)
            for mw in loads.values()
        ]
    return rows


def ring_branches(
    ways: list[Way], hours: np.ndarray | None, most: float
) -> list[tuple[str, str]]:
    """The Lines and Transformers in every connected part of rings that can hold power back: one of the whole part
    can reach its limit (it carries less than ``most``, what all supplies have, in one of ``hours``, or its size is
    open). ``hours`` None: all. Read from the network as it is, before any buses are taken as one."""
    import networkx as nx

    g, weak = nx.MultiGraph(), set()
    for w in ways:
        if w.branch[0] not in ("lines", "transformers"):
            continue
        mw = w.mw if hours is None else w.mw[hours]
        if not (mw > 0).any():
            continue
        g.add_edge(w.a, w.b, key=w.branch)
        if w.extendable or (mw < most).any():
            weak.add(w.branch)
    out: set[tuple[str, str]] = set()
    for nodes in nx.biconnected_components(nx.Graph(g)):
        ring = {branch for *_ends, branch in g.subgraph(nodes).edges(keys=True)}
        if len(ring) > 1 and ring & weak:
            out |= ring
    return sorted(out)


def quoted(names: list[str], most: int = 5) -> str:
    """The names in a text: “a”, “b” and “c”, and from the sixth on only how many more."""
    shown = [f"“{name}”" for name in names[:most]]
    if len(names) > most:
        return f"{', '.join(shown)} and {len(names) - most} more"
    return " and ".join(filter(None, [", ".join(shown[:-1]), *shown[-1:]]))


def in_the_hours(some: int, of: int) -> str:
    if some == of:
        return "the peak hour" if of == 1 else f"all {of} peak hours"
    return f"{some} of the {of} peak hours"


def ring_text(dead: list[str], loose: list[str]) -> str | None:
    """Where the margin and the solve's dispatch differ in a ring, wherever the figure goes. ``dead``:
    ``dead_in_a_ring``. ``loose``: the lines and transformers that have no impedance before they have a size."""
    out = []
    if dead:
        one, names = len(dead) == 1, quoted(dead)
        out.append(
            f"{names} can carry nothing in at least one peak hour. The margin treats {'it' if one else 'them'} as "
            f"{'an open switch' if one else 'open switches'} then. The dispatch still counts "
            f"{'it in its ring, where it holds' if one else 'them in their rings, where they hold'} back the other "
            "connections, so it can deliver less than the margin shows. If "
            f"{names} {'is' if one else 'are'} never used, delete {'it' if one else 'them'}, and both agree."
        )
    if loose:
        one = len(loose) == 1
        out.append(
            f"{quoted(loose)} {'has' if one else 'have'} no size today, so the solve can't count how power splits in "
            f"{'its ring' if one else 'their rings'}, and less may arrive than the margin needs. Enter a size to start "
            "from. The results count the margin again with the size that is built."
        )
    return " ".join(out) or None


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
    flow: PeriodFlow,
    largest: dict,
    imports: set[str],
    electrical: set[str],
    until: float | None = None,
) -> bool:
    """Whether the firm capacity, as it stands and at the largest sizes, is the one from before issue 07: the grid
    imports limited by what they deliver but without losses, every other branch between electrical buses endless and
    lossless, and what arrives averaged over the peak hours. No with a branch to be sized."""
    if any(mw is None for g in flow.groups for mw in g.sizes.values()):
        return False

    def free(g: Group) -> Group:
        cap = [a for a in g.arcs if a.branch[0] == "links" and a.branch[1] in imports]
        rest = [a for a in g.arcs if a not in cap and {a.a, a.b} <= electrical]
        kept = [replace(a, share=a.share * a.eff, eff=1.0) for a in cap]
        arcs = [*kept, *(replace(a, share=np.inf, eff=1.0) for a in rest)]
        arcs = [a for a in arcs if a.a != a.b]
        to_load = [Arc(("load", b), b, SITE, np.inf) for b in g.loads]
        sizes = {**g.sizes, **{a.branch: 1.0 for a in to_load}}
        return replace(
            g,
            arcs=(*arcs, *to_load),
            loads={SITE: sum(g.loads.values())},
            sizes=sizes,
            ringed=(),
        )

    before = replace(flow, groups=tuple(free(g) for g in flow.groups))
    hours = [len(h) for h in flow.hours]

    def averaged(at: dict) -> float:
        got = before.firm(at, until)["groups"]
        mw = [one["factor"] * total[0] for one, total in zip(got, flow.totals)]
        return float(np.average(mw, weights=hours))

    return all(
        np.isclose(flow.firm(at, until)["firm_mw"], averaged(at), rtol=0, atol=1e-6)
        for at in ({}, largest)
    )


SIZED = {"lines": "Line", "transformers": "Transformer"}


def under(law, flow: PeriodFlow) -> list[Group]:
    """The hours of ``flow`` with the ring rows of ``law`` (``built_rings.Law``): a branch that it doesn't build, or
    without a size yet, closes no ring. The others already have the impedances of their sizes."""

    def closed(g: Group) -> Group:
        return replace(
            g,
            ringed=tuple(
                one
                for one in g.ringed
                if g.sizes.get(one[0], 1.0) is not None
                or (SIZED[one[0][0]], one[0][1]) in law.sizes
            ),
        )

    return [closed(g) for g in flow.groups]


def add_to_model(n, flow: PeriodFlow, factor: float, name: str, members: dict) -> int:
    """The period's equations as constraints: every load of every peak hour covered ``factor`` times, with the
    sizes the solve chooses as variables. Returns how many flows that takes: 0 when it chooses no size, so
    that there is nothing to constrain."""
    import xarray as xr
    from linopy import LinearExpression

    from services.solver.deliverable import program

    law = getattr(n, "_ring_law", None)
    p = program(list(flow.groups if law is None else under(law, flow)))
    size = {}
    for key in {s for _t, s, _mw in p.limits if s is not None}:
        var, at = (
            (members[key]["var"], members[key]["name"])
            if key in members
            else (VARIABLE[key[0]], key[1])
        )
        if var in n.model.variables and at in n.model.variables[var].indexes["name"]:
            size[key] = int(n.model.variables[var].labels.sel(name=at))
    if not size:
        return 0
    cols = np.arange(len(p.columns))
    upper = xr.DataArray(p.upper, dims="flow", coords={"flow": cols})
    x = n.model.add_variables(
        lower=0.0, upper=upper, name=f"{name}_flow"
    ).labels.to_numpy()

    def add(rows: list[dict[int, float]], sign: str, rhs, what: str, sizes=None, more=None):
        """All ``rows`` as one constraint: adding them one by one takes minutes for a year of hours. ``sizes``: per
        row, a size that bounds it. ``more``: per row, further ``(label, factor)`` terms."""
        if not rows:
            return
        wide = max(map(len, rows))
        width = wide + max([1, *map(len, more or ())])
        labels, coeffs = (
            np.full((len(rows), width), -1),
            np.full((len(rows), width), np.nan),
        )
        for i, terms in enumerate(rows):
            labels[i, : len(terms)] = x[list(terms)]
            coeffs[i, : len(terms)] = list(terms.values())
            if sizes and sizes[i] is not None:
                labels[i, -1], coeffs[i, -1] = sizes[i], -1.0
            for k, (label, times) in enumerate(more[i] if more else ()):
                labels[i, wide + k], coeffs[i, wide + k] = label, times
        dims, at = ("row", "_term"), {"row": np.arange(len(rows))}
        data = xr.Dataset({"coeffs": (dims, coeffs), "vars": (dims, labels)}, coords=at)
        right = xr.DataArray(np.asarray(rhs, dtype=float), dims="row", coords=at)
        n.model.add_constraints(
            LinearExpression(data, n.model), sign, right, name=f"{name}_{what}"
        )

    add(p.balance, "=", np.zeros(len(p.balance)), "balance")
    add(
        [t for t, _s, _mw in p.limits],
        "<=",
        [mw for *_t, mw in p.limits],
        "limits",
        [size.get(key) for _t, key, _mw in p.limits],
    )
    add(p.loads, "=", np.zeros(len(p.loads)), "loads")
    right, more = np.zeros(len(p.rings)), [[] for _ in p.rings]
    if law is not None:
        n._margin_nets[f"{name}_flow"] = p.nets, len(p.columns)
        for i, (g, ring) in enumerate(p.ring_of):
            for branch, z in ring.items():
                at = SIZED.get(branch[0]), branch[1]
                # The tangent in the size, as in ``open_branches.define_voltage_law``.
                if held := z * law.margin.get((f"{name}_flow", g, branch), 0.0):
                    if branch in size and law.flows is not None:
                        more[i].append((size[branch], -held / law.sizes[at]))
                        right[i] -= held
    add(p.rings, "=", right, "rings", more=more)
    add([{p.factor: 1.0}], ">=", [factor], "margin")
    return len(p.columns)
