# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What a site is, for every engine (package G).

An engine asks here for a fact and never branches on a template. This module names no template either: a template
states its facts in the ``site`` block of its ``eh_template.json``, and a project made before that block existed reads
the block its template ships today. A project without a template states nothing.

The facts: the loads, what each one is and whether it is critical; per period, what grid the site has and whether it is
a generating plant; and which links are one physical connection. A fact nobody stated is None, never a guess.

Only a load's kind can come from the project or its template, and says so; every other fact is the network's own.

This module only reads: it takes the network it is given, so the caller holds the project's lock or passes a copy.

``site.loads`` is a list of ``{"component": "Load" or "Link", "name", "kind"}``. ``{year}`` in a name stands for one of
the project's investment periods (``electrolyser_new_{year}``), so a project built for other years finds its own.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import networkx as nx
import pandas as pd

from services import template_marker

_log = logging.getLogger(__name__)

#: What a load can be. The campus file's ``load_kind`` holds the same list (``gridspine.ingest.campus.LOAD_KINDS``).
LOAD_KINDS = (
    "it",
    "cooling",
    "offices",
    "process",
    "electrolysis",
    "residential",
    "hospital",
    "other",
)
#: The network tables a site's loads are in: a consumer that makes a product is a Link.
_TABLES = {"Load": "loads", "Link": "links"}
_YEAR = "{year}"
#: Who stated a fact that the network does not hold: the project itself, or its template as shipped today.
PROJECT, TEMPLATE = "project", "template"

#: What grid a site has. A connection the solve may still build is undecided.
CONNECTED, EXPORT, ABSENT = "connected", "connected_export", "absent"
UNDECIDED = "undecided"
#: The one period of a network without investment periods.
SINGLE_PERIOD = "all"


@dataclass(frozen=True)
class LoadFact:
    """One load of the network. ``kind`` is one of ``LOAD_KINDS``, or None when nobody stated it; ``kind_source`` says
    who did: ``PROJECT``, or ``TEMPLATE`` for a project older than the statement. ``critical`` is a fact of a Load, by
    its bus; None for a Link, and when no bus of the network is marked."""

    component: str
    name: str
    kind: str | None
    kind_source: str | None = None
    critical: bool | None = None


def _stated_loads(marker: dict | None) -> tuple[list[dict], str]:
    """The usable rows of ``site.loads``, the project's own, else those its template ships today; and which of both."""
    if not isinstance(marker, dict):
        return [], PROJECT
    site, source = marker.get("site"), PROJECT
    if site is None:
        site = (template_marker.shipped_marker(marker.get("id")) or {}).get("site")
        source = TEMPLATE
    rows = site.get("loads") if isinstance(site, dict) else None
    out = []
    for r in rows if isinstance(rows, list) else []:
        if (
            isinstance(r, dict)
            and r.get("component") in tuple(_TABLES)
            and isinstance(r.get("name"), str)
            and r.get("kind") in LOAD_KINDS
        ):
            out.append(r)
    if isinstance(rows, list) and len(out) < len(rows):
        _log.warning(
            "site facts: load rows that cannot be read are left out: %d",
            len(rows) - len(out),
        )
    return out, source


def load_facts(marker: dict | None, n) -> tuple[LoadFact, ...]:
    """The loads of network ``n``: every Load, and every Link the site states as one. ``marker`` is the project's
    template metadata (``template_marker.read_marker``)."""
    from services.adequacy.eh_study import critical_buses

    kinds: dict[tuple[str, str], str] = {}
    rows, source = _stated_loads(marker)
    for r in rows:
        years = n.investment_periods if _YEAR in r["name"] else ("",)
        for year in years:
            kinds[r["component"], r["name"].replace(_YEAR, str(year))] = r["kind"]
    marked = set(critical_buses(n))
    facts = []
    for name in n.loads.index:
        kind = kinds.get(("Load", str(name)))
        critical = str(n.loads.at[name, "bus"]) in marked if marked else None
        facts.append(
            LoadFact("Load", str(name), kind, source if kind else None, critical)
        )
    return tuple(facts) + tuple(
        LoadFact(c, name, kind, source)
        for (c, name), kind in kinds.items()
        if c == "Link" and name in n.links.index
    )


def kinds_by_name(marker: dict | None, n) -> dict[str, str]:
    """``{element name: kind}`` for the loads whose kind the site states. A campus unit names its element without the
    component, so a name that is both a Load and a Link of ``n`` is left out."""
    both = set(n.loads.index) & set(n.links.index)
    return {
        f.name: f.kind
        for f in load_facts(marker, n)
        if f.kind is not None and f.name not in both
    }


def kinds_of_units(kinds: dict[str, str], units: dict) -> dict[str, str]:
    """``{unit id: kind}`` for the loads of a campus file's ``units`` whose element is in ``kinds``
    (``kinds_by_name``), whatever the file itself says of them: the hand-off compares the two
    (``campus_bundle.kinds_of_loads``). Units that share an element (a split load) all get its kind."""
    return {
        str(uid): kinds[u["pypsa_name"]]
        for uid, u in units.items()
        if isinstance(u, dict)
        and u.get("kind") == "load"
        and isinstance(u.get("pypsa_name"), str)
        and u["pypsa_name"] in kinds
    }


def state_kinds(kinds: dict[str, str], units: dict) -> None:
    """Write ``kinds`` (``kinds_by_name``) into a draft's ``units``, in memory: ``load_kind`` with the source
    ``template``, never ``user``, so a kind nobody chose never reads as chosen. A load the site does not know keeps no
    key."""
    for uid, u in units.items():
        for kind in kinds_of_units(kinds, {uid: u}).values():
            u["load_kind"] = {"value": kind, "source": "template"}


@dataclass(frozen=True)
class GridFact:
    """What grid the site has in one period: ``CONNECTED``, ``EXPORT`` (it can also deliver to the grid), ``ABSENT``
    (the connection is marked, and nothing can flow through it), ``UNDECIDED``, or None with the ``reason``. ``links``
    are the links between the site and its grid.

    ``imports`` and ``exports`` are whether the site can take power from its grid, and deliver to it: ``CONNECTED``,
    ``UNDECIDED``, ``ABSENT``, or None with the ``reason``. ``state`` does not say either: an ``EXPORT`` site may only
    deliver, and a ``CONNECTED`` one may have an export link that the solve may still build.

    Both are about what the network allows, not about what a finished solve built: a connection that the solve left at
    0 MW stays ``UNDECIDED``."""

    state: str | None
    links: tuple[str, ...] = ()
    reason: str | None = None
    imports: str | None = None
    exports: str | None = None


@dataclass(frozen=True)
class PeriodFacts:
    """The facts that a period can change. ``generating_plant``: the site has no electrical load of its own. Charging a
    battery is none, an electrolyser is one, and what the site exports never decides it. None when that cannot be said:
    the only load is one the solve may still build or has no size, or the site has no supply either."""

    grid: GridFact
    generating_plant: bool | None


@dataclass(frozen=True)
class SiteFacts:
    """``connections`` are the links that are one physical connection, by the text both carry
    (``physical_connection``); ``unknown_connections`` are the links to the grid that do not say, when there are
    several: they may be one or not."""

    loads: tuple[LoadFact, ...]
    periods: dict[str, PeriodFacts]
    connections: dict[str, tuple[str, ...]]
    unknown_connections: tuple[str, ...]


def read(marker: dict | None, n) -> SiteFacts:
    """Every fact of the site of network ``n``; ``marker`` as in ``load_facts``."""
    periods = {
        SINGLE_PERIOD if p is None else str(p): p
        for p in ([*n.investment_periods] or [None])
    }
    if getattr(n, "has_scenarios", False):
        unknown = PeriodFacts(
            GridFact(None, reason="the network has scenarios, which are not read"), None
        )
        return SiteFacts((), dict.fromkeys(periods, unknown), {}, ())
    side, links, reason = _grid_side(n)
    by_text: dict[str, tuple[str, ...]] = {}
    texts = {str(x): _connection_text(n, x) for x in n.links.index}
    for x, text in texts.items():
        if text:
            by_text[text] = (*by_text.get(text, ()), x)
    return SiteFacts(
        loads=load_facts(marker, n),
        periods={
            label: PeriodFacts(
                _grid(n, p, side, links, reason), _generating_plant(n, p, side)
            )
            for label, p in periods.items()
        },
        connections=by_text,
        unknown_connections=tuple(x for x in links if not texts[x])
        if len(links) > 1
        else (),
    )


def _connection_text(n, link) -> str:
    """The link's ``physical_connection``; "" when it states none."""
    text = (
        n.links.at[link, "physical_connection"]
        if "physical_connection" in n.links.columns
        else None
    )
    return text.strip() if isinstance(text, str) else ""


def _ends(n, table: str = "links") -> list[tuple[str, str, str]]:
    return [
        (str(x), str(a), str(b))
        for x, a, b in getattr(n, table)[["bus0", "bus1"]].itertuples()
    ]


def _grid_side(n) -> tuple[set[str], tuple[str, ...], str | None]:
    """The buses that are the grid's, the links between them and the site, and why they are not known.

    The connection is found as the reliability run finds it (``archetypes.select_import_links``): links with the role,
    whose grid end is the one they bring power from, then marked buses, which belong to the grid when they hold its
    supply and nothing of the site. The run's third way, any link of an electric carrier, finds a site's own cables too
    and settles nothing here."""
    from models.energy_hub import ImportOverlaySpec
    from services.adequacy import archetypes

    found, rule = archetypes.select_import_links_with_rule(n, ImportOverlaySpec())
    side: set[str] = set()
    marked = archetypes._poc_buses(n)
    if rule == "eh_role":
        for x, a, b in _ends(n):
            if x in found:
                backwards = (_values(n, "Link", "p_max_pu", x) <= 0).all() and (
                    _values(n, "Link", "p_min_pu", x) < 0
                ).any()
                side.add(b if backwards else a)
                marked -= {a, b}
    for bus in sorted(marked):
        if reason := _not_the_grids_alone(n, bus):
            return (
                set(),
                (),
                f"the marked bus {bus} {reason}, so it does not show which side is the grid",
            )
        side.add(bus)
    if not side:
        return side, (), "no link and no bus is marked as the grid connection"
    if side >= set(n.buses.index.astype(str)):
        return set(), (), "every bus is marked as the grid connection"
    for table in ("lines", "transformers"):
        if any((a in side) != (b in side) for _, a, b in _ends(n, table)):
            return (
                side,
                (),
                "a line or transformer leads to the grid, and only links are read",
            )
    more = [
        c
        for c in n.links.columns
        if c.startswith("bus") and c[3:].isdigit() and c not in ("bus0", "bus1")
    ]
    if n.links[more].astype(str).isin(side).any(axis=None):
        return side, (), "a link with more than two ends leads to the grid"
    if any(a in side and b in side for _, a, b in _ends(n)):
        return set(), (), "a link joins two buses that are both marked as the grid"
    return side, tuple(x for x, a, b in _ends(n) if (a in side) != (b in side)), None


def _not_the_grids_alone(n, bus: str) -> str | None:
    """Why the marked bus may be the site's own: it has no supply, holds something of the site, or is what joins two
    parts of the network, as a site's own switchboard does."""
    from services.adequacy.slack import slack_generator_mask
    from services.flow_service import site_equipment_on

    if not (
        (n.generators["bus"].astype(str) == bus) & ~slack_generator_mask(n.generators)
    ).any():
        return "has no supply"
    touching = {x for x, a, b in _ends(n) if bus in (a, b)}
    if held := site_equipment_on(n, bus, touching):
        return f"also has the {held[0]}"
    graph = nx.Graph(
        (a, b)
        for table in ("links", "lines", "transformers")
        for _, a, b in _ends(n, table)
    )
    if bus not in graph:
        return None
    others = set(graph[bus]) - {bus}
    graph.remove_node(bus)
    if others and not others <= nx.node_connected_component(graph, min(others)):
        return "leads to parts that nothing else joins"
    return None


def _grid(
    n, period, side: set[str], links: tuple[str, ...], reason: str | None
) -> GridFact:
    if reason is not None:
        return GridFact(None, reason=reason)
    into, out, unknown = [], [], None
    for x in links:
        size, along, back = _flow(n, x, period)
        if size is None:
            return GridFact(None, links, f"the size of {x} is not a number")
        outward = str(n.links.at[x, "bus1"]) in side
        for side_of, can in (
            (into, back if outward else along),
            (out, along if outward else back),
        ):
            side_of.append(ABSENT if can is False or size == ABSENT else can and size)
        if size != ABSENT and None in (along, back):
            unknown = f"the availability or the efficiency of {x} is not a number"
    imports, exports = sides = _best(into), _best(out)
    if exports == CONNECTED:
        return GridFact(EXPORT, links, None if imports else unknown, *sides)
    if None in sides:
        return GridFact(None, links, unknown, *sides)
    if imports == CONNECTED:
        return GridFact(CONNECTED, links, None, *sides)
    return GridFact(UNDECIDED if UNDECIDED in sides else ABSENT, links, None, *sides)


def _best(states: list[str | None]) -> str | None:
    """What several links give together. One that is there settles it; one that is unknown leaves it open."""
    for state in (CONNECTED, None, UNDECIDED):
        if state in states:
            return state
    return ABSENT


def _flow(n, link, period) -> tuple[str | None, bool | None, bool | None]:
    """Whether the link is there in the period (``CONNECTED``, ``UNDECIDED`` while the solve may still build it,
    ``ABSENT``; None when its size is not a number), and whether it can carry power from ``bus0`` to ``bus1`` and back
    in some hour (None when no hour shows that it can, and one is not a number)."""
    row = n.links.loc[link]
    if not _active(n, "links", period)[link]:
        return ABSENT, False, False
    extendable = bool(row["p_nom_extendable"])
    sizes = pd.to_numeric(
        row[["p_nom_min", "p_nom_max"] if extendable else ["p_nom"]], errors="coerce"
    )
    if sizes.isna().any():
        return None, False, False
    if sizes.iloc[0] > 0:
        size = CONNECTED
    else:
        size = UNDECIDED if extendable and sizes.iloc[1] > 0 else ABSENT
    # Both have to be above 0 in the same hour, so the smaller one decides; one at 0 settles it alone.
    pair = pd.concat(
        [_values(n, "Link", a, link, period) for a in ("p_max_pu", "efficiency")],
        axis=1,
    )
    along = pair.min(axis=1).where(pair.notna().all(axis=1) | (pair <= 0).any(axis=1))
    return (
        size,
        _in_some_hour(along),
        _in_some_hour(-_values(n, "Link", "p_min_pu", link, period)),
    )


def _in_some_hour(values: pd.Series) -> bool | None:
    """Whether a value is above 0. None when none is, and one is not a number."""
    return True if (values > 0).any() else None if values.isna().any() else False


def _active(n, table: str, period) -> pd.Series:
    from services.adequacy.activity import active_mask

    return active_mask(n, table, "ALL" if period is None else period)


def _values(n, component: str, attribute: str, name, period=None) -> pd.Series:
    """The attribute in each hour of the period, or of all periods."""
    s = n.get_switchable_as_dense(component, attribute)[name]
    return s if period is None else s.loc[period]


def _generating_plant(n, period, side: set[str]) -> bool | None:
    from services.adequacy.site_peak import electric_bus, electric_loads

    active = _active(n, "loads", period)
    unknown = False
    for x in electric_loads(n):
        if active[x] and str(n.loads.at[x, "bus"]) not in side:
            p = _values(n, "Load", "p_set", x, period)
            if (p > 0).any():
                return False
            unknown |= bool(p.isna().any())
    for x in n.links.index:
        draws = _draws_only(n, x, period, electric_bus)
        if draws is not False:
            size = _flow(n, x, period)[0]
            if draws and size == CONNECTED:
                return False
            unknown |= size != ABSENT
    supply = any(
        (
            _active(n, table, period) & ~getattr(n, table)["bus"].astype(str).isin(side)
        ).any()
        for table in ("generators", "storage_units")
    )
    return None if unknown or not supply else True


def _draws_only(n, link, period, electric_bus) -> bool | None:
    """Whether the link takes electricity and gives none back: ``bus0`` is an input, and each further end is one where
    its efficiency is negative in an hour of the period. None when an efficiency that decides it is not a number."""
    row, takes = n.links.loc[link], electric_bus(n, n.links.at[link, "bus0"])
    unknown = False
    for c in n.links.columns:
        if (
            not (c.startswith("bus") and c[3:].isdigit())
            or c == "bus0"
            or row[c] not in n.buses.index
        ):
            continue
        if electric_bus(n, row[c]):
            draws = _in_some_hour(
                -_values(
                    n,
                    "Link",
                    "efficiency" if c == "bus1" else f"efficiency{c[3:]}",
                    link,
                    period,
                )
            )
            if draws is False:
                return False
            takes, unknown = True, unknown or draws is None
    return None if unknown else takes
