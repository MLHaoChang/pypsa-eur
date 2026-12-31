"""
Which elements of a project network the harmonic screens read, and what each
one states (engine check E6-03).

Loads, generators, batteries and Links all carry harmonic inputs. A source that
is left out reads as 0 %, so every element that can emit is listed, and one
without its inputs stays "no input", which blocks a pass:

* every Load, StorageUnit and Store on an electrical bus. A Store has no
  harmonic inputs, so it blocks a pass until it is drawn as a battery
  (StorageUnit) or behind a Link that states its source;
* every Generator on an electrical bus, except the synchronous ones
  (``SYNCHRONOUS``); a carrier this module does not know is listed;
* every Link that is a process unit (``eh_process``) or converts to or from an
  AC bus at any of its ports (an electrolyser, a fuel cell, an electrode boiler,
  a DC converter), unless it is a synchronous machine that feeds the AC side. A
  Link between AC buses alone is a transformer or a cable, unless its carrier
  says that it is a converter (``CONVERTER``);
* and any of them that states a ``harmonic_source`` or ``harmonic_spectrum``.

A bus counts as electrical unless it is known not to be: it counts in tonnes or
its carrier is a material's, a fuel's or heat's (``NON_ELECTRICAL``), as the
backend's ``site_peak.electric_bus`` has it.

An element at or below ``P_TOL_MW`` is not built, and one that is switched off
is not running: neither emits, so neither is listed. Nor is a generator that
stands for unserved load (``VIRTUAL``). ``linear`` is how a user
declares that an element emits none. ``synchronous_generation`` names the built
generation that needs no harmonic inputs but still sets IEEE 519's strictest row.
"""

from __future__ import annotations

import re

import pandas as pd

from gridspine.producers.campus import (
    CARRIER_KIND,
    GRID_CARRIERS,
    _marked,
    _rating,
    is_solved,
)
from gridspine.schema.campus import P_TOL_MW

#: Sources behind a rotating machine or the grid itself: no converter, so no harmonic input is asked for.
SYNCHRONOUS = (
    GRID_CARRIERS
    | {c for c, kind in CARRIER_KIND.items() if kind == "genset"}
    | {"hydro", "ror", "steam"}
)
#: Generators that stand for load that is not served, or not drawn: no equipment (the backend's
#: ``adequacy/slack.SLACK_CARRIERS``). A solve removes its own, but an older or hand-made file can hold them.
VIRTUAL = frozenset(
    {"load_shedding", "voll_slack", "demand_response", "dc_curtailment"}
)
#: Bus carriers known to be AC. A Link between two of them is a transformer or a cable.
AC_CARRIERS = frozenset(
    {
        "",
        "ac",
        "elec",
        "electricity",
        "low voltage",
        "medium voltage",
        "high voltage",
        "lv",
        "mv",
        "hv",
        "ehv",
    }
)
#: First words of bus carriers that are no electricity (``site_peak.NON_ELECTRIC_CARRIERS`` and the
#: catalogued products); any carrier that names heat is one too.
NON_ELECTRICAL = frozenset(
    {
        "h2",
        "hydrogen",
        "gas",
        "biogas",
        "co2",
        "oil",
        "methanol",
        "biomass",
        "diesel",
        "coal",
        "lignite",
        "nh3",
        "ammonia",
        "steam",
        "n2",
        "ore",
        "concentrate",
    }
)
#: A carrier that makes a Link between two AC buses a converter station.
CONVERTER = re.compile(
    r"(?<![a-z])((hv|mv|lv)?dc|vsc|lcc|b2b|vfd|sfc)(?![a-z])|back.to.back|convert|invert|rectif"
)

COLUMNS = (
    "unit",
    "poc",
    "rated_mva",
    "harmonic_source",
    "harmonic_spectrum",
    "post_filter",
    "component",
    "generation",
    "behind_converter",
)
_TABLES = (
    ("Link", "links"),
    ("Load", "loads"),
    ("Generator", "generators"),
    ("StorageUnit", "storage_units"),
    ("Store", "stores"),
)

#: How the stored screens pick their sources. A run that names another way, or none, is out of date.
HARMONIC_RULE = (
    "links, loads, generators, storage units and stores; one without inputs blocks a pass; "
    "any generation sets the strictest current row"
)


def _text(value) -> str:
    return "" if pd.isna(value) else str(value).strip()


def _process(value) -> bool:
    return _text(value).lower() in ("true", "1", "1.0")


def _built(n, component: str, df, name) -> bool:
    """
    False for an element at or below ``P_TOL_MW``, or switched off
    (``active``). The size of an extendable one is unknown before a solve, so
    it counts as built.
    """
    if "active" in df.columns and not df.at[name, "active"]:
        return False
    if component == "Load":
        values = [df.at[name, "p_set"]] if "p_set" in df.columns else []
        if name in n.loads_t.p_set.columns:
            values = list(n.loads_t.p_set[name])
        return (
            not values or not (pd.Series(values, dtype=float).abs() <= P_TOL_MW).all()
        )  # a power that is no number counts as built
    size = "e_nom" if component == "Store" else "p_nom"
    if (
        f"{size}_extendable" in df.columns
        and _marked(df.at[name, f"{size}_extendable"])
        and not is_solved(n)
    ):
        return True
    return (
        not abs(_rating(df, name, size)) <= P_TOL_MW
    )  # a rating that is no number counts as built


def _virtual(component: str, df, name) -> bool:
    return (
        component == "Generator"
        and "carrier" in df.columns
        and _text(df.at[name, "carrier"]).lower() in VIRTUAL
        and not _stated(df, name)  # a source the user states counts all the same
    )


class _Buses:
    """The buses of a network by what they carry."""

    def __init__(self, n):
        self.carrier = n.buses["carrier"].map(lambda c: _text(c).lower())
        units = n.buses["unit"] if "unit" in n.buses.columns else None
        self.tonnes = (
            set()
            if units is None
            else {b for b in units.index if _text(units[b]) == "t"}
        )

    def known_ac(self, bus) -> bool:
        return self.electrical(bus) and self.carrier[bus] in AC_CARRIERS

    def electrical(self, bus) -> bool:
        """AC, DC or a carrier nobody knows, so that a source is never left out for its bus's name."""
        if bus not in self.carrier.index or bus in self.tonnes:
            return False
        carrier = self.carrier[bus]
        return "heat" not in carrier and carrier.split(" ")[0] not in NON_ELECTRICAL

    def ac(self, bus) -> bool:
        return self.electrical(bus) and self.carrier[bus] != "dc"


def _ports(df, name, buses: _Buses) -> tuple[list, list]:
    """``(the ports in use, those on the AC side)`` of an element."""
    ports = [c for c in df.columns if c.startswith("bus") and c[3:].isdigit()] or [
        "bus"
    ]
    used = [p for p in ports if df.at[name, p] in buses.carrier.index]
    return used, [p for p in used if buses.ac(df.at[name, p])]


def _feeds_ac(n, component: str, df, name, ports, ac, ups) -> bool:
    """
    Whether the element is generation equipment to the site's AC network. A
    battery that cannot discharge is not; nor is a UPS (``ups``), which feeds
    its own load and is a rectifier to the grid.
    """
    if component == "Generator":
        return _text(df.at[name, "carrier"]).lower() not in GRID_CARRIERS
    if component == "StorageUnit":
        limit = n.storage_units_t.p_max_pu
        return (
            name not in ups
            and (
                limit[name].max() if name in limit.columns else df.at[name, "p_max_pu"]
            )
            > 0
        )
    if component == "Store":
        return True
    if component != "Link":
        return False
    if (
        "bus0" in ac
    ):  # it draws from the AC side, unless it can run backwards from another carrier
        limit = n.links_t.p_min_pu
        low = limit[name].min() if name in limit.columns else df.at[name, "p_min_pu"]
        return bool(set(ports) - set(ac)) and low < 0
    return any(
        df.at[name, "efficiency" + ("" if p == "bus1" else p[3:])] > 0 for p in ac
    )


def _stated(df, name) -> bool:
    return any(
        _text(df.at[name, col])
        for col in ("harmonic_source", "harmonic_spectrum")
        if col in df.columns
    )


def _is_process(df, name) -> bool:
    return "eh_process" in df.columns and _process(df.at[name, "eh_process"])


def _synchronous(n, component: str, df, name, used, ac) -> bool:
    """A rotating machine, or the grid, that feeds the site. An electrode boiler on steam is none: it draws."""
    if "carrier" not in df.columns:
        return False
    if _text(df.at[name, "carrier"]).lower() not in SYNCHRONOUS:
        return False
    if component == "Generator":
        return True
    return (
        component == "Link"
        and "bus0" not in ac
        and _feeds_ac(n, component, df, name, used, ac, ())
    )


def _emits(n, component: str, df, name, used, ac, buses: _Buses) -> bool:
    """Whether the element can emit harmonics as far as the network says, its own statement aside."""
    if component == "Link":
        if _is_process(df, name):
            return True
        known = all(buses.known_ac(df.at[name, p]) for p in used)
        converts = bool(ac) and (
            not known or bool(CONVERTER.search(_text(df.at[name, "carrier"]).lower()))
        )
        return converts and not _synchronous(n, component, df, name, used, ac)
    if component == "Store":  # one on a DC bus sits behind a converting Link
        return bool(ac)
    return buses.electrical(df.at[name, "bus"]) and not _synchronous(
        n, component, df, name, used, ac
    )


def harmonic_units(n, poc: str, ups=()) -> pd.DataFrame:
    """
    The harmonic sources of a project network (``COLUMNS``), all lumped at
    ``poc``. ``component`` and ``unit`` together name one element.
    ``generation``: it feeds an AC bus and is neither the grid itself nor one of
    ``ups`` (the storage units the island data knows as UPSs), so IEEE 519 holds
    it to its strictest row. ``behind_converter``: a Load on a DC bus that a
    listed Link feeds, so that both are counted and the total is overstated.
    """
    buses = _Buses(n)
    rows, fed = [], set()
    for component, attr in _TABLES:
        df = getattr(n, attr)
        for name in df.index:
            used, ac = _ports(df, name, buses)
            stated = _stated(df, name)
            if not (stated or _emits(n, component, df, name, used, ac, buses)):
                continue
            if _virtual(component, df, name) or not _built(n, component, df, name):
                continue

            def field(col):
                return df.at[name, col] if col in df.columns else None

            if component == "Link":
                fed |= {df.at[name, p] for p in used}
            behind = (
                component == "Load"
                and df.at[name, "bus"] in fed
                and buses.carrier.get(df.at[name, "bus"]) == "dc"
            )
            rows.append(
                (
                    name,
                    poc,
                    field("rated_mva"),
                    field("harmonic_source"),
                    field("harmonic_spectrum"),
                    field("spectrum_post_filter"),
                    component,
                    _feeds_ac(n, component, df, name, used, ac, ups),
                    behind,
                )
            )
    return pd.DataFrame(rows, columns=list(COLUMNS))


def process_units(n, units: pd.DataFrame) -> pd.DataFrame:
    """
    The rows of ``harmonic_units`` that are Links and either process units or
    state a source, for the screens whose inputs only those have.
    """
    keep = [
        rec["component"] == "Link"
        and (_stated(n.links, rec["unit"]) or _is_process(n.links, rec["unit"]))
        for rec in units.to_dict("records")
    ]
    return units[pd.Series(keep, index=units.index, dtype=bool)].reset_index(drop=True)


def synchronous_generation(n) -> tuple:
    """
    ``({"component", "unit"}, ...)``: the built generation other than the grid
    that ``harmonic_units`` leaves out, since a rotating machine needs no harmonic
    inputs. IEEE 519's strictest row holds for it all the same.
    """
    buses, out = _Buses(n), []
    for component, attr in _TABLES[:1] + _TABLES[2:3]:
        df = getattr(n, attr)
        for name in df.index:
            used, ac = _ports(df, name, buses)
            if (
                ac
                and _synchronous(n, component, df, name, used, ac)
                and _text(df.at[name, "carrier"]).lower() not in GRID_CARRIERS
                and not _stated(df, name)
                and not _is_process(df, name)
                and _built(n, component, df, name)
            ):
                out.append({"component": component, "unit": name})
    return tuple(out)
