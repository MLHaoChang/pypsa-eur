"""What a bus carrier's name says it carries: the one list of names for the whole app (E1-35).

`carrier_kind` reads the name without regard to case or blanks. None means the app does not know the
name; every caller decides what that means for it, and `unknown_bus_carriers` names them to the user.
`frontend/src/utils/busCarriers.ts` holds the same patterns (`tests/test_carrier_kind.py` compares them).
"""

from __future__ import annotations

import re

ELECTRICITY = "electricity"
HYDROGEN = "hydrogen"

#: In this order: "hydrogen gas" is hydrogen, "hot water" heat, "cooling heat" heat (the chilled-water
#: bus of a data centre), "heat pump electricity" heat. Electricity is matched on the whole name, since
#: its names are short.
PATTERNS: tuple[tuple[str, str], ...] = (
    (HYDROGEN, r"(h2|h₂)(?!o|s\b)|hydrogen"),
    ("ammonia", r"ammonia|nh3|nh₃"),
    ("heat", r"heat|steam|thermal|hot water|water tank"),
    ("cooling", r"cool|chill|cold"),
    (ELECTRICITY,
     r"^(ac|dc|el|elec|power|([a-z]+ )*electric(al|ity)?( (grid|network|distribution))*|[elmh]?hv|[lm]v"
     r"|(low|medium|high) voltage|((home|ev|li ion) )?battery)?$"),
    ("co2", r"co2|co₂"),
    ("water", r"water|h2o|h₂o"),
    ("fuel", r"gas|methan|ch4|lng|lpg|biomass|waste|wood|oil|diesel|fuel|coal|lignite|kerosene|naphtha|uranium"),
    ("material", r"\bore\b|slurry|concentrate"),
)
_COMPILED = tuple((kind, re.compile(pattern)) for kind, pattern in PATTERNS)


def carrier_kind(name: object) -> str | None:
    """The kind of energy or product `name` stands for, or None for a name the app does not know. An
    empty carrier is electricity, as in PyPSA."""
    text = re.sub(r"[\s_-]+", " ", name).strip().lower() if isinstance(name, str) else ""
    if text == "nan":
        text = ""
    return next((kind for kind, pattern in _COMPILED if pattern.search(text)), None)


def bus_kind(n, bus: object) -> str | None:
    """`carrier_kind` of a bus; None for a bus the network does not have."""
    if bus not in n.buses.index:
        return None
    return carrier_kind(n.buses.at[bus, "carrier"]) if "carrier" in n.buses.columns else ELECTRICITY


def quoted(names: list[str], limit: int = 5) -> str:
    """“A”, “B” and “C”; past `limit` names, the first ones "and N more"."""
    shown = [f"“{name}”" for name in names[:limit]]
    if len(names) > limit:
        return f"{', '.join(shown)} and {len(names) - limit} more"
    return " and ".join([", ".join(shown[:-1]), shown[-1]] if len(shown) > 1 else shown)


def unknown_bus_carriers(n) -> dict[str, list[str]]:
    """{carrier: its buses} for the names the app does not know, product buses aside."""
    from services.process_products import is_product_bus

    out: dict[str, list[str]] = {}
    for bus in n.buses.index:
        if bus_kind(n, bus) is None and not is_product_bus(n, bus):
            out.setdefault(str(n.buses.at[bus, "carrier"]).strip(), []).append(str(bus))
    return out
