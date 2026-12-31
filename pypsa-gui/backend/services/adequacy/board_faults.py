# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Hours a year lost to faults of the switchboards a site shares, for a board in one piece or in two sections with a
coupler (integrated design, issue 37; the rule is GK A2's of 23 December 2026).

It is worked out from the layout alone: which breaker (``Connection``) is on which section. No name and no template is
looked at. The hours belong on the upper end of a figure, never on its mean, and are assumed values throughout:

* **A section** fails once per ``bus_years`` for each breaker on it, plus a short circuit in a breaker. It takes out
  everything on it. When that cuts a load off, every hour of the repair counts. When every load still has a path to a
  source, only the share of the hours counts in which the rest cannot carry the load (``short_share``). That share
  needs a simulation, so without one it is 1.
* **The coupler** is one more connection, and its fault takes out both sections. It always counts.
* **A breaker that alone feeds a load** counts by itself. A load with a feeder from each section has none.
* **Protection that trips without a fault** counts for each section with a source on it, by the same share.

A board fault that meets a grid outage needs the rest of the site's figures, so ``board_faults`` does not give it;
``coincidence`` does.

It holds only if a fault in one section cannot damage the other, and for repair around the clock.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, NamedTuple

from services.adequacy.bop import BOP_LIBRARY

#: One bus fault per connected breaker in this many years: the published value and its bad end (O'Donnell 1979, as
#: reported in Bollen, TU Eindhoven report 93-E-276, p. 121; insulated bus above 600 V). A goal is judged at the bad end.
BUS_YEARS, BUS_YEARS_BAD = 890.0, 650.0
#: Repair of a bus fault around the clock, same source. In normal working hours it is 430 h.
BUS_REPAIR_H = 87.0
#: A short circuit in a breaker: one in this many years (p. 43, bad end), with a spare breaker at hand (p. 23).
BREAKER_YEARS, BREAKER_REPAIR_H = 1000.0, 5.2

SECTION, COUPLER, LOAD_BREAKER, TRIP = "section", "coupler", "load_breaker", "trip"
COINCIDENCE = "coincidence"
HOURS_A_YEAR = 8760.0


#: Rounding, in MW.
_MW = 1e-6
#: The two ends of a graph of the site: the sources come after one, the loads before the other.
_IN, _OUT = ("source",), ("sink",)


class LayoutError(ValueError):
    """A layout that does not describe a site, in words."""


@dataclass(frozen=True)
class Connection:
    """One breaker: the element it connects, and the board section it is on."""

    element: str
    section: str


@dataclass(frozen=True)
class Layout:
    """The boards of a site. ``boards``: the sections of each, one or two; two have a coupler between them.
    ``connections``: every breaker, in the direction of the supply for an element between two boards. ``sources``: the
    elements that can feed the site; a battery is none, since it runs empty. ``loads``: those the goal counts. ``both_ways``: the
    elements between two boards that carry power in either direction. ``power``: MW that a source gives in its worst hour
    or that another element can carry; ``needs``: the most MW each load takes. Without ``needs`` a path is enough. ``back``: MW the other way, for one of ``both_ways``
    that carries less there. ``off``: elements that are switched
    off. Their breakers can fail, and they carry nothing."""

    boards: Mapping[str, tuple[str, ...]]
    connections: tuple[Connection, ...]
    sources: frozenset[str]
    loads: frozenset[str]
    both_ways: frozenset[str] = frozenset()
    power: Mapping[str, float] = field(default_factory=dict)
    needs: Mapping[str, float] = field(default_factory=dict)
    back: Mapping[str, float] = field(default_factory=dict)
    off: frozenset[str] = frozenset()

    def __post_init__(self):
        sections = [s for found in self.boards.values() for s in found]
        if any(len(found) not in (1, 2) for found in self.boards.values()):
            raise LayoutError("a board has one section or two")
        if len(set(sections)) != len(sections):
            raise LayoutError("each section belongs to one board")
        if len(set(self.connections)) != len(self.connections):
            raise LayoutError("an element is connected to a section once")
        if unknown := {c.section for c in self.connections} - set(sections):
            raise LayoutError(f"{', '.join(sorted(unknown))} is on no board")
        on = {c.element for c in self.connections}
        if missing := (self.sources | self.loads) - on:
            raise LayoutError(f"{', '.join(sorted(missing))} is on no board")
        if self.sources & self.loads:
            raise LayoutError("a source is no load")
        if not self.loads:
            raise LayoutError("a goal counts at least one load")
        if cut := self.loads - self.served():
            raise LayoutError(f"{', '.join(sorted(cut))} has no path to a source")

    def on(self, section: str) -> tuple[str, ...]:
        return tuple(c.element for c in self.connections if c.section == section)

    def served(
        self,
        lost: Collection[str] = (),
        opened: Connection | None = None,
    ) -> frozenset[str]:
        """The loads with a path to a source while the sections ``lost`` are dead and the breaker ``opened`` is out."""
        here = self.reached(self.sources, lost, opened)
        return frozenset(
            c.element
            for c in self.connections
            if c.element in self.loads and c.section in here and c != opened
        )

    def kept(
        self, lost: Collection[str] = (), opened: Connection | None = None
    ) -> frozenset[str]:
        """The loads that this state costs nothing, each looked at alone: it has a path to a source, and what still
        reaches it carries it in every hour, or is all that reached it before."""
        there = self.served(lost, opened)
        if not self.needs:
            return there
        return frozenset(
            x
            for x in there
            if self.carries((x,), lost, opened)
            or (
                self._feeding(x, lost, opened) == self._feeding(x)
                and self._flow((x,), lost, opened) >= self._flow((x,)) - _MW
            )
        )

    def harmless(
        self, lost: Collection[str] = (), opened: Connection | None = None
    ) -> bool:
        """Whether this state costs the loads together nothing: what is left carries them all at once in every hour, or
        what it takes away lies on no path from a source to a load. As much as before in the worst hour is not enough:
        a site that is short then may need it in a better one."""
        if self.served(lost, opened) != self.loads:
            return False
        return self.carries(self.loads, lost, opened) or not self._on_a_path(lost, opened)  # fmt: skip

    def _on_a_path(self, lost: Collection[str], opened: Connection | None) -> bool:
        """Whether power can come from a source to a load through what this state takes away. A ring of lines beside
        that way counts as on it, so this errs on the high side only."""
        import networkx as nx

        #: Element, from, to. The sources stand between _IN and their section, the loads between theirs and _OUT.
        ways: list[tuple[Any, Any, Any]] = []
        ends: dict[str, list[str]] = {}
        for c in self.connections:
            ends.setdefault(c.element, []).append(c.section)
        for x, on in ends.items():
            if x in self.off:
                continue
            if x in self.sources:
                ways += [(x, _IN, s) for s in on]
            elif x in self.loads:
                ways += [(x, s, _OUT) for s in on]
            elif len(on) == 2:
                ways.append((x, on[0], on[1]))
                if x in self.both_ways:
                    ways.append((x, on[1], on[0]))
        for board, pair in self.boards.items():
            if len(pair) == 2:
                ways += [(("coupler", board), *pair), (("coupler", board), *pair[::-1])]

        def ends_of(left) -> tuple[set, set]:
            """Where power from a source can be, and from where it can go on to a load, over ``left``."""
            g = nx.DiGraph([(a, b) for _, a, b in left])
            g.add_nodes_from((_IN, _OUT))
            return nx.descendants(g, _IN) | {_IN}, nx.ancestors(g, _OUT) | {_OUT}

        if opened is not None:
            # Nothing goes twice over one element.
            supplied, useful = ends_of([w for w in ways if w[0] != opened.element])
            if any(
                x == opened.element and opened.section in (a, b)
                and a in supplied and b in useful
                for x, a, b in ways
            ):  # fmt: skip
                return True
        if not lost:
            return False
        dead = set(lost)
        supplied, useful = ends_of([w for w in ways if not dead & {w[1], w[2]}])
        into = {x for x, a, b in ways if b in dead and a in supplied}
        onward = {x for x, a, b in ways if a in dead and b in useful}
        return any(x != y for x in into for y in onward)

    def carries(
        self,
        loads: Collection[str],
        lost: Collection[str] = (),
        opened: Connection | None = None,
    ) -> bool:
        """Whether the sources carry ``loads`` together, at the most each takes, in their own worst hour."""
        if not self.needs:
            return True
        needed = math.fsum(self.needs[x] for x in loads)
        return self._flow(loads, lost, opened) >= needed - _MW

    def _feeding(self, load, lost=(), opened=None) -> frozenset[str]:
        at = {c.section for c in self.connections if c.element == load and c != opened}
        return frozenset(
            x for x in self.sources if at & self.reached((x,), lost, opened)
        )

    def _flow(self, loads: Collection[str], lost=(), opened=None) -> float:
        """The most MW that the sources bring to ``loads`` in that state."""
        import networkx as nx

        g = nx.DiGraph()
        g.add_nodes_from((_IN, _OUT))

        def add(a, b, mw: float) -> None:
            mw += g[a][b]["capacity"] if g.has_edge(a, b) else 0.0
            g.add_edge(a, b, capacity=mw)

        ends: dict[str, list[str | None]] = {}
        for c in self.connections:
            alive = c.section not in lost and c != opened
            ends.setdefault(c.element, []).append(c.section if alive else None)
        for x, found in ends.items():
            if x in self.off:
                continue
            live = [s for s in found if s is not None]
            if x in self.sources:
                for s in live:
                    add(_IN, s, self.power[x])
            elif x in loads:
                for s in live:
                    add(s, ("load", x), self.needs[x])
                add(("load", x), _OUT, self.needs[x])
            elif x not in self.loads and len(live) == 2:
                add(*live, self.power[x])
                if x in self.both_ways:
                    add(*live[::-1], self.back.get(x, self.power[x]))
        for pair in self.boards.values():
            if len(pair) == 2 and not set(pair) & set(lost):
                for a, b in (pair, pair[::-1]):
                    add(a, b, math.inf)
        return float(nx.maximum_flow_value(g, _IN, _OUT))

    def reached(
        self,
        start: Collection[str],
        lost: Collection[str] = (),
        opened: Connection | None = None,
    ) -> set[str]:
        """The sections that get power from the elements ``start`` in that state."""
        ends: dict[str, list[str]] = {}
        live: list[Connection] = []
        for c in self.connections:
            ends.setdefault(c.element, []).append(c.section)
            if c.section not in lost and c != opened:
                live.append(c)
        here = {c.section for c in live if c.element in start}
        steps: dict[str, set[str]] = {}
        for pair in self.boards.values():
            # A dead section has no live breaker, so passing it changes nothing.
            if len(pair) == 2:
                for a, b in (pair, pair[::-1]):
                    steps.setdefault(a, set()).add(b)
        for element, found in ends.items():
            if element in self.loads or element in self.sources or len(found) != 2:
                continue
            if element in self.off:
                continue
            if any(Connection(element, s) not in live for s in found):
                continue
            a, b = found
            steps.setdefault(a, set()).add(b)
            if element in self.both_ways:
                steps.setdefault(b, set()).add(a)
        todo = list(here)
        while todo:
            for s in steps.get(todo.pop(), ()):
                if s not in here:
                    here.add(s)
                    todo.append(s)
        return here - set(lost)


@dataclass(frozen=True)
class Rates:
    """The assumed values behind the hours."""

    bus_years: float
    trip_hours: float = (
        BOP_LIBRARY["protection_spurious_trip"].failure_rate_per_year
        * BOP_LIBRARY["protection_spurious_trip"].mttr_hours
    )
    load_breaker_hours: float = (
        BOP_LIBRARY["mv_switchgear"].failure_rate_per_year
        * BOP_LIBRARY["mv_switchgear"].mttr_hours
    )

    def __post_init__(self):
        if not (math.isfinite(self.bus_years) and self.bus_years > 0):
            raise LayoutError("the years between two bus faults are above 0")

    @property
    def faults(self) -> float:
        """Faults a year for each connection."""
        return 1 / self.bus_years + 1 / BREAKER_YEARS

    @property
    def hours(self) -> float:
        """Hours a year for each connection."""
        return BUS_REPAIR_H / self.bus_years + BREAKER_REPAIR_H / BREAKER_YEARS


PUBLISHED, BAD_END = Rates(BUS_YEARS), Rates(BUS_YEARS_BAD)


@dataclass(frozen=True)
class Part:
    """One line of the hours. ``where``: the board, section or load. ``connections``: the breakers it counts.
    ``share``: of its hours, those in which the site is short. ``hours`` and ``faults`` are a year, the share applied
    to the hours only: each fault with a short hour is an interruption."""

    kind: str
    where: str
    connections: int
    share: float
    hours: float
    faults: float


def board_faults(
    layout: Layout,
    rates: Rates = BAD_END,
    short_share: Mapping[str, float] | None = None,
) -> tuple[Part, ...]:
    """Every part of the hours, in the order of the boards. ``short_share``: for a section whose fault cuts no load
    off, the share of the fault's hours in which the rest cannot carry the load."""
    given = dict(short_share or {})
    known = {s for found in layout.boards.values() for s in found}
    if unknown := set(given) - known:
        raise LayoutError(f"{', '.join(sorted(unknown))} is no section")
    if any(not (0 <= x <= 1) for x in given.values()):
        raise LayoutError("a share lies between 0 and 1")
    out = []
    for board, sections in layout.boards.items():
        feeds = {s: bool(set(layout.on(s)) & layout.sources) for s in sections}
        if layout.harmless(sections) and not any(feeds.values()):
            continue
        for s in sections:
            cut = not layout.harmless((s,))
            share = 1.0 if cut else given.get(s, 1.0)
            k = len(layout.on(s))
            out.append(Part(SECTION, s, k, share, *_of(rates, k, share)))
            if feeds[s]:
                trip = BOP_LIBRARY["protection_spurious_trip"].failure_rate_per_year
                hours = rates.trip_hours * share
                out.append(Part(TRIP, s, 0, share, hours, trip if share else 0.0))
        if len(sections) == 2:
            out.append(Part(COUPLER, board, 1, 1.0, *_of(rates, 1, 1.0)))
    for c in layout.connections:
        if not layout.harmless(opened=c):
            rate = BOP_LIBRARY["mv_switchgear"].failure_rate_per_year
            where = f"{c.element} at {c.section}"
            out.append(
                Part(LOAD_BREAKER, where, 1, 1.0, rates.load_breaker_hours, rate)
            )
    return tuple(out)


def connections_of(parts: Iterable[Part]) -> int:
    """The connections of the site's boards in ``board_faults``'s parts: every section's and every coupler."""
    return sum(p.connections for p in parts if p.kind in (SECTION, COUPLER))


def coincidence(
    connections: int,
    *,
    grid_hours: float | None,
    grid_outages: float | None,
    rates: Rates = BAD_END,
) -> Part:
    """A board fault and a grid outage at the same time, on a site with a grid: counted as a loss of the whole site,
    in both orders, with nothing subtracted. ``connections``: those of the site's boards. ``grid_hours``: the whole
    bad end of the grid in the same result (supply, transformers, cables and breakers), h/yr; ``grid_outages``: the
    times a year. Neither may be left out: without them the line is not known."""
    if (
        isinstance(connections, bool)
        or not isinstance(connections, int)
        or connections < 0
    ):
        raise LayoutError(
            "the connections of the boards are a whole number, not below 0"
        )
    for x, most in ((grid_hours, HOURS_A_YEAR), (grid_outages, math.inf)):
        if x is None or not (math.isfinite(x) and 0 <= x <= most):
            raise LayoutError("the grid's outage hours and count a year are not known")
    during = grid_hours / HOURS_A_YEAR
    hours = 2 * connections * rates.hours * during
    faults = (
        connections * rates.faults * during
        + grid_outages * connections * rates.hours / HOURS_A_YEAR
    )
    return Part(COINCIDENCE, "the site", connections, 1.0, hours, faults)


def _of(rates: Rates, connections: int, share: float) -> tuple[float, float]:
    k = connections
    return k * rates.hours * share, k * rates.faults if share else 0.0


def hours_of(parts: Iterable[Part]) -> float:
    return math.fsum(p.hours for p in parts)


def in_two(
    layout: Layout,
    board: str,
    second: Collection[str],
    second_feeds: Collection[str] = (),
) -> Layout:
    """``layout`` with ``board`` in two sections: the elements ``second`` move to the new one, and each load in
    ``second_feeds`` gets another breaker on the section it is not on."""
    if len(layout.boards.get(board, ())) != 1:
        raise LayoutError(f"{board} is no board in one piece")
    (first,) = layout.boards[board]
    new = f"{board} (2)"
    here = set(layout.on(first))
    second, feeds = set(second), set(second_feeds)
    if unknown := (second | feeds) - here:
        raise LayoutError(f"{', '.join(sorted(unknown))} is not on {board}")
    if not second or second == here:
        raise LayoutError("each section has something on it")
    if other := feeds - layout.loads:
        raise LayoutError(f"{', '.join(sorted(other))} is no load")
    moved = tuple(
        replace(c, section=new) if c.section == first and c.element in second else c
        for c in layout.connections
    )
    added = tuple(Connection(x, first if x in second else new) for x in sorted(feeds))
    return replace(
        layout,
        boards={**layout.boards, board: (first, new)},
        connections=(*moved, *added),
    )


@dataclass(frozen=True)
class SectionLoss:
    """What a fault of one section takes from the other, for a check of what happens at that moment. ``lost``: every
    element not connected to the other section any more, by its name in the layout. ``apart``: of those, the loads that a
    source of their own still feeds, as an island by themselves. ``second_feed``: the loads that stay because they hang
    on both sections."""

    section: str
    lost: frozenset[str]
    apart: frozenset[str]
    second_feed: frozenset[str]


def section_loss(layout: Layout, section: str) -> SectionLoss:
    pair = next((p for p in layout.boards.values() if section in p), ())
    if len(pair) != 2:
        raise LayoutError(f"{section} is not one of two sections")
    (other,) = set(pair) - {section}
    ends: dict[str, set[str]] = {}
    for c in layout.connections:
        ends.setdefault(c.element, set()).add(c.section)
    # Connected is enough: a plant behind a feeder that only carries towards its board still relieves the feeder.
    joined = replace(
        layout,
        connections=(*layout.connections, Connection("", other)),
        both_ways=frozenset(ends),
    ).reached({""}, (section,))
    lost = {
        x
        for x, on in ends.items()
        if not on & joined or (section in on and x not in layout.loads and len(on) == 2)
    }
    both = {x for x in layout.loads if set(pair) <= ends.get(x, set())}
    return SectionLoss(
        section, frozenset(lost), layout.served((section,)) & lost, frozenset(both)
    )


def can_split(layout: Layout, board: str) -> bool:
    """Whether two sections could help: a board in one piece with at least two sources or feeders into it."""
    if len(layout.boards[board]) != 1:
        return False
    (section,) = layout.boards[board]
    return sum(_supplies(layout, x, section) for x in layout.on(section)) >= 2


def _supplies(layout: Layout, element: str, section: str) -> bool:
    if element in layout.sources:
        return True
    ends = [c.section for c in layout.connections if c.element == element]
    if element in layout.loads or len(ends) != 2:
        return False
    return element in layout.both_ways or ends[1] == section


_ONE_BUS = ("generators", "storage_units", "stores", "loads")
_TWO_BUSES = ("links", "lines", "transformers")
_SIZES = ("p_nom_opt", "p_nom", "e_nom_opt", "e_nom", "s_nom_opt", "s_nom")


def layout_of(
    n,
    *,
    outside: Collection[str],
    loads: Collection[str],
    peaks_mw: Mapping[str, float] | None = None,
) -> Layout:
    """The boards of the network ``n``: each electrical bus that is not ``outside`` (the grid's own side of the
    connection), in one piece. ``loads``: the names of the loads the goal counts; ``peaks_mw``: the most each takes,
    with which a source counts for a load only where it can carry it. A unit on offer is in ``n`` with
    its size. An element is named with its table, ``generators/gas_1``. What has no size is not there; what is not used in
    this run still has its breaker. A grid connection is a source where it can bring power to the site: its other end is
    not on a board of the site."""
    buses = [
        str(b)
        for b in n.buses.index
        if str(b) not in outside and str(n.buses.at[b, "carrier"]) in ("AC", "DC")
    ]
    connections, sources, both, power, back, off = [], set(), set(), {}, {}, set()
    for table in (*_ONE_BUS, *_TWO_BUSES):
        frame = getattr(n, table)
        able = _shares(n, table)
        ports = [c for c in ("bus", "bus0", "bus1", "bus2", "bus3") if c in frame]
        for name in frame.index:
            row = frame.loc[name]
            sizes = [float(row[c]) for c in _SIZES if c in frame]
            if table != "loads" and not any(x > 0 for x in sizes):
                continue
            element = f"{table}/{name}"
            ends = [str(row[c]) for c in ports]
            here = [b for b in ends if b in buses]
            ahead, behind = able(name, [c for c, b in zip(ports, ends) if b in buses])
            if len(here) == 2 and behind.ever and not ahead.ever:
                here, ahead, behind = here[::-1], behind, ahead
            connections += [Connection(element, b) for b in here]
            if table != "loads" and not bool(row.get("active", True)):
                off.add(element)
                continue
            if table == "generators" and here:
                sources.add(element)
            if table in _TWO_BUSES and len(here) == 1:
                if set(ends) & set(outside) and ahead.ever:
                    sources.add(element)
            if peaks_mw is not None and table in ("generators", *_TWO_BUSES):
                size = next(x for x in sizes if x > 0)
                power[element], back[element] = size * ahead.worst, size * behind.worst
            if len(here) == 2 and behind.ever:
                both.add(element)
    return Layout(
        boards={b: (b,) for b in buses if any(c.section == b for c in connections)},
        connections=tuple(connections),
        sources=frozenset(sources),
        loads=frozenset(f"loads/{x}" for x in loads),
        both_ways=frozenset(both),
        power=power,
        back=back,
        off=frozenset(off),
        needs={f"loads/{x}": float(mw) for x, mw in (peaks_mw or {}).items()},
    )


class Share(NamedTuple):
    """The share of its size that an element can bring one way, in its worst hour and in its best one."""

    worst: float
    ever: float


_NEVER = Share(0.0, 0.0)


def _shares(n, table: str) -> Callable[[str, list[str]], tuple[Share, Share]]:
    """For an element of ``table`` and its ports on the boards: what it brings from the first of two to the second and
    back; with one port, what it brings to that one."""
    component = n.components[table].name

    def of(column: str, sign: float = 1.0):
        series = (sign * n.get_switchable_as_dense(component, column)).clip(lower=0.0)
        return series.min(), series.max()

    if table in ("loads", "stores", "storage_units"):
        return lambda name, ports: (_NEVER, _NEVER)
    if table != "links":
        worst, ever = of("p_max_pu" if table == "generators" else "s_max_pu")

        def same(name, ports):
            share = Share(float(worst[name]), float(ever[name]))
            return share, share

        return same

    out, home = of("p_max_pu"), of("p_min_pu", -1.0)
    # A link takes in at ``bus0``, or gives there when it runs backwards.
    gives = {
        port: of("efficiency" + port.removeprefix("bus").replace("1", ""))
        for port in ("bus1", "bus2", "bus3")
        if port in n.links
        and "efficiency" + port.removeprefix("bus").replace("1", "") in n.links
    }

    def link(name, ports):
        if not ports:
            return _NEVER, _NEVER
        back = Share(float(home[0][name]), float(home[1][name]))
        last = ports[-1]
        if last == "bus0":
            return back, _NEVER
        # Two ports that both take from a third one pass nothing on to each other.
        if len(ports) > 1 and ports[0] != "bus0" or last not in gives:
            return _NEVER, _NEVER
        worst, ever = (float(a[name] * b[name]) for a, b in zip(out, gives[last]))
        return Share(worst, ever), back if len(ports) > 1 else _NEVER

    return link
