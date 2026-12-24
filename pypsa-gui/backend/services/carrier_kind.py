"""What a bus carrier's name says it carries, and which buses and loads are electric: the one list
of names for the whole app (E1-35, E1-46). `frontend/src/utils/busCarriers.ts` holds the same patterns.

`carrier_kind` reads the name without regard to case or blanks. A load is electric by its BUS: the
model balances energy per bus, so a load on an AC bus draws electric power whatever its own carrier
says ("data centre", "heat"). Its own carrier counts only where the bus says nothing.

A bus whose carrier the app doesn't know is read so that a target gets no easier: a Line or a
Transformer to an electric bus makes it electric; otherwise its loads count as electric demand, and
what feeds it is no electric supply. `unknown_bus_carriers` names it to the user.
"""

from __future__ import annotations

import re

ELECTRICITY = "electricity"
HYDROGEN = "hydrogen"
#: A battery's own bus: a load there draws electricity, but what is on it reaches the site only through
#: the battery's converters.
BATTERY = "battery"
#: What a name says where it matters only whether a converter meets electric power.
ELECTRIC = frozenset({ELECTRICITY, BATTERY})


def _word(names: str) -> str:
    """One of `names` as a word of its own: "gas 2", but not the gas in "Las Vegas" or the oil in "coil"."""
    return rf"(?<![a-z])({names})(?![a-z])"


#: In this order: "hydrogen gas" is hydrogen, "hot water" heat, "cooling heat" heat (the chilled-water
#: bus of a data centre). Electricity is matched on the whole name, since its names are short.
PATTERNS: tuple[tuple[str, str], ...] = (
    (HYDROGEN, r"(h2|h₂)(?!o|s\b)|hydrogen"),
    ("ammonia", r"ammonia|nh3|nh₃"),
    ("heat", _word("(district)?heat(ing)?|steam|thermal|hot water|water tanks?")),
    ("cooling", _word("cool(ing|th|ant)?|chill(ed|er)?|cold")),
    (BATTERY, r"batter|\bbess\b|\bli ion\b"),
    (
        ELECTRICITY,
        r"^(ac|dc|el|elec|power|([a-z]+ )*electric(al|ity)?( (grid|network|distribution))*|[elmh]?hv|[lm]v"
        r"|(low|medium|high) voltage)?$",
    ),
    ("co2", r"co2|co₂"),
    ("water", _word("(waste|sea|fresh)?water") + r"|h2o|h₂o"),
    (
        "fuel",
        r"methan|ch4|biomass|diesel|lignite|kerosene|naphtha|uranium|gasoline|"
        + _word(
            "(bio|syn|nat|erd)?gas|lng|lpg|waste|wood|oil|(bio|syn|e)?fuels?|(char)?coal"
        ),
    ),
    ("material", r"\bore\b|slurry|concentrate"),
)
_COMPILED = tuple((kind, re.compile(pattern)) for kind, pattern in PATTERNS)


def _text(name: object) -> str:
    text = (
        re.sub(r"[\s_-]+", " ", name).strip().lower() if isinstance(name, str) else ""
    )
    return "" if text == "nan" else text


def carrier_kind(name: object) -> str | None:
    """The kind of energy or product `name` stands for, or None for a name the app does not know. An
    empty carrier is electricity, as in PyPSA."""
    text = _text(name)
    return next((kind for kind, pattern in _COMPILED if pattern.search(text)), None)


def _bus_kinds(n) -> dict[str, str | None]:
    """{bus: kind}. A Line, a Transformer or a grid import to an electric bus makes electric a bus that doesn't say
    what it carries. Without one, a bus with no carrier goes by its loads: "heat" loads alone make it a heat bus;
    with one electric load among them it is electric, and so are all its loads."""
    from services.process_products import is_product_bus

    buses = n.buses
    if "carrier" not in buses.columns:
        return dict.fromkeys(map(str, buses.index), ELECTRICITY)
    by_name = {c: carrier_kind(c) for c in buses["carrier"].unique()}
    kinds = {str(b): by_name[c] for b, c in buses["carrier"].items()}
    unknown = set()
    for bus in [b for b, kind in kinds.items() if kind is None]:
        if is_product_bus(n, bus):
            kinds[bus] = "material"
        else:
            unknown.add(bus)
    own = n.loads["carrier"] if "carrier" in n.loads.columns else {}
    said: dict[str, set[str]] = {}
    for load, bus in n.loads["bus"].astype(str).items():
        said.setdefault(bus, set()).add(
            (carrier_kind(own[load]) if len(own) else None) or ELECTRICITY
        )
    by_loads = {
        bus: min(kinds_there)
        for bus, kinds_there in said.items()
        if bus in kinds
        and not _text(buses.at[bus, "carrier"])
        and ELECTRICITY not in kinds_there
    }
    open_ = unknown | set(by_loads)
    if not open_:
        return kinds
    imports = (
        n.links[n.links["eh_role"].astype(str).str.strip() == "grid_import"]
        if "eh_role" in n.links.columns
        else n.links.iloc[:0]
    )
    joined: dict[str, set[str]] = {}
    for branches in (n.lines, n.transformers, imports):
        for a, b in zip(
            branches["bus0"].astype(str), branches["bus1"].astype(str), strict=True
        ):
            joined.setdefault(a, set()).add(b)
            joined.setdefault(b, set()).add(a)
    reached = [
        bus for bus in joined if kinds.get(bus) == ELECTRICITY and bus not in open_
    ]
    while reached:
        for bus in joined[reached.pop()] & open_:
            kinds[bus] = ELECTRICITY
            open_.discard(bus)
            reached.append(bus)
    return kinds | {bus: by_loads[bus] for bus in open_ if bus in by_loads}


def bus_kind(n, bus: object) -> str | None:
    """`carrier_kind` of one bus by its name alone; None for a bus the network does not have."""
    if bus not in n.buses.index:
        return None
    return (
        carrier_kind(n.buses.at[bus, "carrier"])
        if "carrier" in n.buses.columns
        else ELECTRICITY
    )


def electric_buses(n) -> set[str]:
    """The buses whose generators, stores and converters count as electric supply."""
    return {bus for bus, kind in _bus_kinds(n).items() if kind == ELECTRICITY}


def electric_loads(n, *, certain: bool = False) -> list[str]:
    """The Loads that draw electricity. `certain` leaves out those that count only because the app doesn't
    know their bus: they must be served, but do not enlarge an allowance."""
    kinds = _bus_kinds(n)
    loads = n.loads
    own = loads["carrier"] if "carrier" in loads.columns else {}
    out = []
    for name, bus in loads["bus"].astype(str).items():
        kind, sure = kinds.get(bus), True
        if kind is None:
            said = carrier_kind(own[name]) if len(own) and _text(own[name]) else None
            sure = said is not None
            kind = said or ELECTRICITY
        elif kind == BATTERY:
            kind, sure = ELECTRICITY, False
        if kind == ELECTRICITY and (sure or not certain):
            out.append(str(name))
    return out


def demand_buses(n) -> set[str]:
    """The buses whose unserved energy is electric: `electric_buses`, and any other with an electric load."""
    electric = set(electric_loads(n))
    return electric_buses(n) | {
        str(b) for load, b in n.loads["bus"].items() if str(load) in electric
    }


def blank_buses_not_electric(n) -> dict[str, str]:
    """{bus: kind} for the buses with no carrier whose loads all name another energy."""
    if "carrier" not in n.buses.columns:
        return {}
    return {
        bus: kind
        for bus, kind in _bus_kinds(n).items()
        if kind != ELECTRICITY and kind and not _text(n.buses.at[bus, "carrier"])
    }


def unknown_bus_carriers(n) -> dict[str, list[str]]:
    """{carrier: its buses} for the buses whose kind the app cannot tell."""
    out: dict[str, list[str]] = {}
    for bus, kind in _bus_kinds(n).items():
        if kind is None:
            out.setdefault(str(n.buses.at[bus, "carrier"]).strip(), []).append(bus)
    return out


#: What counted as electric before E1-46, for `reads_differently`. Never add a name here.
_BEFORE = frozenset({"", "ac", "electricity", "electric", "electrical", "el"})


def reads_differently(n) -> bool:
    """Whether a result from before E1-46 may have left out a bus or a load that counts today, or the
    other way round."""

    def before(name) -> bool:
        return (str(name).strip().lower() if name is not None else "") in _BEFORE

    carriers = n.buses["carrier"] if "carrier" in n.buses.columns else None
    was = {str(b) for b in n.buses.index if carriers is None or before(carriers[b])}
    now, loads = electric_buses(n), set(electric_loads(n))
    if was != now:
        return True
    own = n.loads["carrier"] if "carrier" in n.loads.columns else {}
    return any(
        (str(bus) in was) != (str(load) in loads)
        or (
            bool(len(own))
            and _text(own[load]) != ""
            and before(own[load]) != (str(load) in loads)
        )
        for load, bus in n.loads["bus"].items()
    )
