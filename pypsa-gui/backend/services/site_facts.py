# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What a site is, for every engine (package G).

An engine asks here for a fact and never branches on a template. This module names no template either: a template
states its facts in the ``site`` block of its ``eh_template.json``, and a project made before that block existed reads
the block its template ships today. A project without a template states nothing.

The facts: the loads, what each one is and whether it is critical; per period, what grid the site has and whether it is
a generating plant; and which links are one physical connection. A fact nobody stated is None, never a guess.

This module only reads: it takes the network it is given, so the caller holds the project's lock or passes a copy.

``site.loads`` is a list of ``{"component": "Load" or "Link", "name", "kind"}``. ``{year}`` in a name stands for one of
the project's investment periods (``electrolyser_new_{year}``), so a project built for other years finds its own.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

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
        else:
            _log.warning("site facts: a load row that cannot be read is left out")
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
        facts.append(LoadFact("Load", str(name), kind, source if kind else None, critical))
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
    are the links between the site and its grid."""

    state: str | None
    links: tuple[str, ...] = ()
    reason: str | None = None


@dataclass(frozen=True)
class PeriodFacts:
    """The facts that a period can change. ``generating_plant``: the site has no electrical load of its own; charging a
    store is none, and what it exports never decides it. None while the only load is one the solve may still build."""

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
    side, links, reason = _grid_side(n)
    by_text: dict[str, tuple[str, ...]] = {}
    texts = {str(x): _connection_text(n, x) for x in n.links.index}
    for x, text in texts.items():
        if text:
            by_text[text] = (*by_text.get(text, ()), x)
    return SiteFacts(
        loads=load_facts(marker, n),
        periods={
            SINGLE_PERIOD if p is None else str(p): PeriodFacts(
                _grid(n, p, side, links, reason), _generating_plant(n, p)
            )
            for p in ([*n.investment_periods] or [None])
        },
        connections=by_text,
        unknown_connections=tuple(x for x in links if not texts[x]) if len(links) > 1 else (),
    )


def _connection_text(n, link) -> str:
    """The link's ``physical_connection``; "" when it states none."""
    text = n.links.at[link, "physical_connection"] if "physical_connection" in n.links.columns else None
    return text.strip() if isinstance(text, str) else ""


def _grid_side(n) -> tuple[set[str], tuple[str, ...], str | None]:
    """The buses that are the grid's, the links between them and the site, and why they are not known. The connection
    is found as the reliability run finds it (``archetypes.select_import_links``): a link with the role, then a marked
    bus. Its third way, any link of an electric carrier, finds a site's own cables too and settles nothing here."""
    from models.energy_hub import ImportOverlaySpec
    from services.adequacy import archetypes

    found, rule = archetypes.select_import_links_with_rule(n, ImportOverlaySpec())
    if rule == "eh_role":
        side = {str(n.links.at[x, "bus0"]) for x in found}
    else:
        side = archetypes._poc_buses(n)
        if not side:
            return side, (), "no link and no bus is marked as the grid connection"
        if not n.generators["bus"].astype(str).isin(side).any():
            return side, (), "the marked bus has no supply, so it does not show which side is the grid"
    for table in (n.lines, n.transformers):
        if any((str(a) in side) != (str(b) in side) for a, b in zip(table["bus0"], table["bus1"])):
            return side, (), "a line or transformer leads to the grid, and only links are read"
    links = tuple(
        str(x) for x, a, b in n.links[["bus0", "bus1"]].itertuples() if (str(a) in side) != (str(b) in side)
    )
    return side, links, None


def _grid(n, period, side: set[str], links: tuple[str, ...], reason: str | None) -> GridFact:
    if reason is not None:
        return GridFact(None, reason=reason)
    into, out = [], []
    for x in links:
        size, along, back = _flow(n, x, period)
        if size is None:
            return GridFact(None, links, f"the size of {x} is not a number")
        outward = str(n.links.at[x, "bus1"]) in side
        into.append(size if (back if outward else along) else ABSENT)
        out.append(size if (along if outward else back) else ABSENT)
    if CONNECTED in out:
        return GridFact(EXPORT, links)
    if CONNECTED in into:
        return GridFact(CONNECTED, links)
    return GridFact(UNDECIDED if UNDECIDED in (*into, *out) else ABSENT, links)


def _flow(n, link, period) -> tuple[str | None, bool, bool]:
    """Whether the link is there in the period (``CONNECTED``, ``UNDECIDED`` while the solve may still build it,
    ``ABSENT``; None when its size is not a number), and whether it can carry power from ``bus0`` to ``bus1`` and back
    in some hour."""
    row = n.links.loc[link]
    if not n.components["Link"].get_active_assets(investment_period=period)[link]:
        return ABSENT, False, False
    extendable = bool(row["p_nom_extendable"])
    sizes = pd.to_numeric(row[["p_nom_min", "p_nom_max"] if extendable else ["p_nom"]], errors="coerce")
    if sizes.isna().any():
        return None, False, False
    if sizes.iloc[0] > 0:
        size = CONNECTED
    else:
        size = UNDECIDED if extendable and sizes.iloc[1] > 0 else ABSENT
    along = (_hours(n, "Link", "p_max_pu", link, period) > 0).any()
    back = (_hours(n, "Link", "p_min_pu", link, period) < 0).any()
    return size, bool(along), bool(back)


def _hours(n, component: str, attribute: str, name, period) -> pd.Series:
    """The value of each hour of the period; an hour without one is 0."""
    s = n.get_switchable_as_dense(component, attribute)[name]
    return (s if period is None else s.loc[period]).fillna(0.0)


def _generating_plant(n, period) -> bool | None:
    from services.adequacy.site_peak import electric_bus, electric_loads

    active = n.components["Load"].get_active_assets(investment_period=period)
    if any(active[x] and (_hours(n, "Load", "p_set", x, period) != 0).any() for x in electric_loads(n)):
        return False
    makes = [x for x, a, b in n.links[["bus0", "bus1"]].itertuples() if electric_bus(n, a) and not electric_bus(n, b)]
    sizes = {_flow(n, x, period)[0] for x in makes}
    if CONNECTED in sizes:
        return False
    return None if sizes & {None, UNDECIDED} else True
