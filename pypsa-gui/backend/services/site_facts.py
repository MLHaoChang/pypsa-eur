# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What a site is, for every engine (package G).

An engine asks here for a fact and never branches on a template. This module names no template either: a template
states its facts in the ``site`` block of its ``eh_template.json``, and a project made before that block existed reads
the block its template ships today. A project without a template states nothing.

The facts: the loads, what each one is and whether it is critical; per period, what grid the site has and whether it is
a generating plant; and which links are one physical connection. A fact nobody stated is None, never a guess.

A load's kind, the products and the proposed goals can come from the project or its template. A kind and a product say
which; a proposed goal is always an assumption and gives the reason it was stated with. Every other fact is the
network's own. What the project states wins, fact by fact: a key that is there and empty states none, a key
that is not there falls back to the template.

This module only reads: it takes the network it is given, so the caller holds the project's lock or passes a copy.

``site.loads`` is a list of ``{"component": "Load" or "Link", "name", "kind"}``. ``{year}`` in a name stands for one of
the project's investment periods (``electrolyser_new_{year}``), so a project built for other years finds its own.

``site.products`` is a list of ``{"load", "label", "unit", "store_may_bridge"}``: the Load that takes the product, whose
yearly amount is the contract. ``site.goals`` is a list of ``{"index", "subject", "limit", "why"}``, for a product with
its ``product`` (the load) and ``share_of``: the goals the app proposes, each an assumption. The goal for the hours short
of all load is not here: it has a setting (``services/reliability_goal.py``).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import networkx as nx
import pandas as pd

from services import growth_placeholders, template_marker
from services.integrated_design import contracts as C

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
CONNECTED, EXPORT, ABSENT = C.GRID_CONNECTED, C.GRID_EXPORT, C.GRID_ABSENT
UNDECIDED = "undecided"
#: The one period of a network without investment periods.
SINGLE_PERIOD = C.SINGLE_PERIOD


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
    rows, source = _stated(marker, "loads")
    out = [
        r
        for r in rows
        if isinstance(r, dict)
        and r.get("component") in tuple(_TABLES)
        and isinstance(r.get("name"), str)
        and r.get("kind") in LOAD_KINDS
    ]
    _left_out("load", len(rows) - len(out))
    return out, source


def _stated(marker: dict | None, key: str) -> tuple[list, str]:
    """The rows of ``site.<key>``, the project's own, else those its template ships today; and which of both. A block
    that is no object, or rows that are no list, state none."""
    if not isinstance(marker, dict):
        return [], PROJECT
    site, source = marker.get("site"), PROJECT
    if site is None or (isinstance(site, dict) and site.get(key) is None):
        site = (template_marker.shipped_marker(marker.get("id")) or {}).get("site")
        source = TEMPLATE
    rows = site.get(key) if isinstance(site, dict) else None
    return (rows if isinstance(rows, list) else []), source


def _left_out(what: str, count: int) -> None:
    if count:
        _log.warning(
            "site facts: %s rows that cannot be used are left out: %d", what, count
        )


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


def has_data_centre(marker: dict | None, n) -> bool | None:
    """Whether the site has a data-centre load: the project holds its set-up, or a load is stated to be IT. None when a
    load's kind is not stated, so that "it has none" is only said of a site whose loads are all known. A Load that takes
    one of the site's products is no consumer of the site and is not asked about."""
    if isinstance(marker, dict) and marker.get("dc_load"):
        return True
    facts = load_facts(marker, n)
    if any(f.kind == "it" for f in facts):
        return True
    rows, _source = _stated(marker, "products")
    # A row that cannot be read sells nothing, so its load stays "not known".
    sold = {
        r["load"]
        for r in rows
        if isinstance(r, dict) and isinstance(r.get("load"), str)
    }
    if any(f.kind is None and f.name not in sold for f in facts):
        return None
    return False


def swing_periods(n) -> list | None:
    """The investment periods in which the load with the fast swing, the data centre's IT load, takes power in some
    hour; None where the network has no periods or no such load, or it takes none in any period.

    The network alone answers, by the name the data-centre set-up gives that load: a solve and the check of its result
    have no template metadata at hand, and must agree. An IT load of another name is not known here."""
    from services.solver.dc_curtailment import IT_LOAD

    if IT_LOAD not in n.loads.index or not n.investment_periods.size:
        return None
    if not n.loads.at[IT_LOAD, "active"]:
        return None
    taken = n.get_switchable_as_dense("Load", "p_set")[IT_LOAD].abs()
    return [p for p, mw in taken.groupby(level=0).max().items() if mw > 0] or None


def ships_data_centre(marker: dict | None) -> bool:
    """Whether the project's template itself comes with a data-centre load."""
    own = {"id": marker.get("id")} if isinstance(marker, dict) else None
    return any(r["kind"] == "it" for r in _stated_loads(own)[0])


def project_has_data_centre(project_dir, n) -> bool | None:
    """``has_data_centre`` of a stored project; not known while its template marker is there and cannot be read, or
    without its network, unless the marker holds the set-up."""
    marker = template_marker.read_marker(project_dir)
    if marker is None and template_marker.present(project_dir):
        return None
    if n is None:
        return True if (marker or {}).get("dc_load") else None
    return has_data_centre(marker, n)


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


def site(marker: dict | None, n) -> C.Site | None:
    """The site as the integrated design's records name it. None when it has no word for the grid: the grid is not
    known, the solve may still build the connection, or the periods differ; and when a period has no years. ``type`` and
    ``absent`` are the caller's to add: this module does not read the campus file."""
    facts = read(marker, n)
    grids = {p.grid.state for p in facts.periods.values()}
    if len(grids) != 1 or not grids <= set(C.GRIDS):
        return None
    years = n.investment_period_weightings.get("years")
    try:
        periods = tuple(
            C.Period(label, 1.0 if label == SINGLE_PERIOD else float(years[int(label)]))
            for label in facts.periods
        )
    except C.ContractError:
        return None
    return C.Site(
        type=None,
        grid=grids.pop(),
        critical_loads=tuple(f.name for f in facts.loads if f.critical),
        periods=periods,
    )


def subjects(marker: dict | None, n, cfg=None, known=None) -> frozenset[str]:
    """What a goal of this site can be about. Only what is known to be there: a load that is active, one
    known to be critical, a product that ``products`` finds, and export where the grid takes power or the solve may
    still build the link. Heat is not among them: nothing states yet which load is one. ``known``: the products, for a
    caller that has them already; so also in the two functions on goals."""
    from services.adequacy.site_peak import electric_loads

    known = products(marker, n, cfg) if known is None else known
    facts = read(marker, n)
    there = {name for name, on in _active(n, "loads", None).items() if on}
    found = {
        C.ALL_LOAD: bool(there & set(electric_loads(n))),
        C.CRITICAL_LOAD: any(f.critical and f.name in there for f in facts.loads),
        C.PRODUCT: bool(known),
        C.EXPORT: any(p.grid.exports in (CONNECTED, UNDECIDED) for p in facts.periods.values()),
        C.WHOLE_SITE: True,
    }  # fmt: skip
    return frozenset(subject for subject, is_there in found.items() if is_there)


def products(marker: dict | None, n, cfg=None) -> tuple[C.Product, ...]:
    """What the site promises to deliver besides power. The contract is the yearly amount of the product's Load in the
    network. A product is left out when its Load is not in the network, takes electricity, has no amount in one of the
    periods, or has a placeholder in one: an amount of the example, for years the user entered, is no contract. Also
    when its bus counts in another unit than the one stated. With the solver settings ``cfg`` the amount is the one the
    solve has to deliver: a load that grows by a factor in a period has it here too."""
    return read_products(marker, n, cfg)[0]


class _Unfit(ValueError):
    """Why a stated product is none here, in words for the user."""


def read_products(marker: dict | None, n, cfg=None) -> tuple[tuple, tuple]:
    """``products``, and those that are stated and left out: the name of each and why. A project has as many products
    as a goal can (``C.MAX_PRODUCTS``); more rows are not read, only counted."""
    from services.adequacy.demand import load_scale_factors
    from services.adequacy.site_peak import electric_loads
    from services.process_products import bus_unit

    rows, stated_by = _stated(marker, "products")
    scenarios = getattr(n, "has_scenarios", False)
    electric = set() if scenarios else set(electric_loads(n))
    unset, out, left = _placeholders(marker), {}, []
    try:
        factors = load_scale_factors(n, cfg)
    except (ArithmeticError, AttributeError, KeyError, TypeError, ValueError):
        factors = None  # then no product can be read
    for r in rows[: C.MAX_PRODUCTS]:
        try:
            name = r["load"]
            if name in out:
                continue
            if scenarios:
                raise _Unfit("the network has several scenarios")
            if name not in n.loads.index:
                raise _Unfit("its load is not in the network")
            if name in electric:
                raise _Unfit("its load takes electricity, so it already counts as load")
            if name in unset:
                raise _Unfit(
                    f"its amount is not set yet for the years of this project. {_set_amount(n)}"
                )
            grown = {str(p): f for p, load, _, f in factors if load == name}  # fmt: skip
            by_period = {p: x * grown.get(p, 1.0) for p, x in _yearly(n, name).items()}  # fmt: skip
            if not min(by_period.values()) > 0:
                raise _Unfit(
                    "its growth factor leaves no amount in a period. Set one above 0"
                )
            unit = r["unit"]
            if (counted := bus_unit(n, n.loads.at[name, "bus"])) not in ("", unit):
                raise _Unfit(
                    f"the network counts it in {counted}, not in {unit}. Set the unit of its bus to {unit}"
                )
            out[name] = C.Product(
                id=name,
                label=r["label"],
                unit=unit,
                contract=next(iter(by_period.values())),
                contract_unit=f"{unit}/yr",
                store_may_bridge=r.get("store_may_bridge") is True,
                source=C.Source(
                    C.CALCULATED,
                    f"the yearly amount of {name} in the network{', with the growth factors of the project' if grown else ''}; name and unit as the {stated_by} states them",
                ),
                contract_by_period=None if SINGLE_PERIOD in by_period else by_period,
            )
        except (AttributeError, KeyError, TypeError, ValueError) as e:
            why = str(e) if isinstance(e, _Unfit) else "what the project states about it cannot be read"  # fmt: skip
            label = r.get("label") if isinstance(r, dict) else None
            left.append((label if isinstance(label, str) and label else "A product", why))  # fmt: skip
    if (more := len(rows) - C.MAX_PRODUCTS) > 0:
        left.append((f"{more} more product{'s' if more > 1 else ''}", f"a project can have at most {C.MAX_PRODUCTS}"))  # fmt: skip
    _left_out("product", len(rows) - len(out))
    return tuple(out.values()), tuple(dict.fromkeys(left))


def _set_amount(n, period=None) -> str:
    """What the user can do about an amount that is not there, in the ``period`` or in every one."""
    years = [str(p) for p in ([*n.investment_periods] if period is None else [period])]
    when = " and ".join(filter(None, (", ".join(years[:-1]), *years[-1:])))
    return "Set the yearly amount of its load" + (f" for {when}" if when else "")


def _placeholders(marker: dict | None) -> set[str]:
    """The loads whose amount is a placeholder in some period (``growth_inputs`` rows that are not set)."""
    rows = marker.get("growth_inputs") if isinstance(marker, dict) else None
    out = set()
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and r.get("set") is False:
            for kind, (_, name, _) in growth_placeholders.KINDS.items():
                if r.get("kind") == kind and name is not None:
                    out.add(name)
                elif r.get("kind") == kind and isinstance(r.get("value"), dict):
                    out |= r["value"].keys()  # one kind names its loads in its value
    return out


def _yearly(n, load: str) -> dict[str, float]:
    """The amount ``load`` takes in a year of each period. The modelled hours stand for the year by their weights."""
    out = {}
    for p in [*n.investment_periods] or [None]:
        taken = -float(n.loads.at[load, "sign"]) * _values(n, "Load", "p_set", load, p)
        weight = n.snapshot_weightings["generators"]
        weight = weight if p is None else weight.loc[p]
        amount = float((taken * weight).sum(skipna=False) / weight.sum())
        if not _active(n, "loads", p)[load] or not amount > 0:
            raise _Unfit(
                f"it has no amount{'' if p is None else f' in {p}'}. {_set_amount(n, p)}"
            )
        out[SINGLE_PERIOD if p is None else str(p)] = amount * C.HOURS_A_YEAR
    return out


def proposed_targets(marker: dict | None, n, cfg=None, known=None) -> tuple[C.Target, ...]:  # fmt: skip
    """The goals the app proposes for the site, each an assumption: a goal the user sets wins. Only one on something
    the site has (``subjects``), and for a product one that ``products`` finds."""
    rows, _ = _stated(marker, "goals")
    known = products(marker, n, cfg) if known is None else known
    has, ids = subjects(marker, n, cfg, known), {p.id for p in known}
    out: dict[tuple, C.Target] = {}
    unread = 0
    for r in rows:
        try:
            index, product = r["index"], r.get("product")
            fits = r["subject"] in has and (product is None or product in ids)
            kind = C.INDICES[index]
            target = C.Target(
                index=index,
                subject=r["subject"],
                rule=kind.rule,
                limit=r["limit"],
                unit=kind.unit,
                source=C.Source(C.ASSUMED, r["why"]),
                product=product,
                share_of=r.get("share_of"),
            )
        except (AttributeError, KeyError, TypeError, ValueError):
            unread += 1
            continue
        if (index, target.subject) == ("lole", C.ALL_LOAD):
            unread += 1  # it has a setting: never two values for one goal
        elif fits:
            out.setdefault(target.scope, target)
    _left_out("goal", unread)
    return tuple(out.values())


def goals_left_out(marker: dict | None, n, cfg=None, known=None) -> tuple[tuple[str, str], ...]:  # fmt: skip
    """The subjects of the stated goals that ``subjects`` does not find here, each with why. A goal on a product is
    left out with it (``read_products``)."""
    rows, _ = _stated(marker, "goals")
    stated = [r.get("subject") for r in rows if isinstance(r, dict)]
    has, facts, out = subjects(marker, n, cfg, known), read(marker, n), []
    if C.CRITICAL_LOAD in stated and C.CRITICAL_LOAD not in has:
        out.append(
            (
                C.CRITICAL_LOAD,
                "no load in the network is known to be critical. Select the bus of a critical load on the map and tick “Critical bus” in its properties",
            )
        )
    if C.EXPORT in stated and C.EXPORT not in has:
        unknown = [p.grid.reason for p in facts.periods.values() if p.grid.exports is None]  # fmt: skip
        why = f"it is not known whether the site can export ({unknown[0]})" if unknown else "the site cannot export"  # fmt: skip
        out.append((C.EXPORT, why))
    return tuple(out)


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
