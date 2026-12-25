# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The unit size a user enters for one plant: what its form shows, and the settings entry behind it (E4-56).

The size is kept in the solver settings (``firm_power_unit_mw``), not as the asset's build step, which would also
make the solve build in whole steps. The other places that can name a size are shown beside it (``unit_sizes``)."""

from __future__ import annotations

from collections.abc import Mapping

FIELD = "firm_power_unit_mw"
#: The classes the reliability studies draw outages for unit by unit.
CLASSES = {"Generator": "generators", "Link": "links"}
#: The tables whose asset names the settings' sizes are kept by.
_NAMED = (*CLASSES.values(), "storage_units")


def stored(cfg) -> dict:
    """The sizes entered so far, by asset name; none when the settings hold something else there."""
    sizes = getattr(cfg, FIELD, None)
    return dict(sizes) if isinstance(sizes, Mapping) else {}


def counted(n, component: str, name: str) -> bool:
    """Whether the reliability studies count this asset's own units."""
    from services.adequacy.link_supply import firm_link_candidates
    from services.adequacy.slack import is_slack_carrier, is_slack_name
    from services.carrier_kind import electric_buses

    if component == "Link":
        return name in firm_link_candidates(n)
    row = n.generators.loc[name]
    return (
        str(row["bus"]) in electric_buses(n)
        and not is_slack_name(name)
        and not is_slack_carrier(row["carrier"])
    )


def entry(n, component: str, name: str, cfg, island: Mapping | None) -> dict:
    """What the form shows: the size entered here, the units it gives, every other place that names a size, and what
    is wrong when they cannot be used together."""
    from services.adequacy.copt import solved_capacity
    from services.adequacy.unit_sizes import (
        SETTINGS,
        UnitSizeError,
        named_sizes,
        unit_sizes,
    )

    mw = solved_capacity(getattr(n, CLASSES[component]).loc[name])
    out = {
        "counted": counted(n, component, name),
        "unit_mw": stored(cfg).get(name),
        "capacity_mw": mw,
        "units": None,
        "source": None,
        "assumed": None,
        "elsewhere": [],
        # The settings hold a size by name alone, so one entry counts for a Generator and a Link of one name.
        "also": [
            c
            for c, attr in CLASSES.items()
            if c != component and name in getattr(n, attr).index
        ],
        "problem": None,
    }
    try:
        out["elsewhere"] = [
            {"place": place, "mw": size, "assumed": assumed}
            for place, size, assumed in named_sizes(n, component, name, cfg, island)
            if place != SETTINGS
        ]
        split = unit_sizes(n, component, [name], {name: mw}, cfg, island)[name]
    except UnitSizeError as exc:
        return out | {"problem": str(exc)}
    return out | {
        "units": len(split.sizes_mw),
        "source": split.source,
        "assumed": split.assumed,
    }


def check(n, component: str, name: str, unit_mw: float) -> None:
    """Refuse a size that this plant cannot have (``UnitSizeError``), before it is stored."""
    from services.adequacy.copt import solved_capacity
    from services.adequacy.unit_sizes import check_size

    row = getattr(n, CLASSES[component]).loc[name]
    check_size(
        name,
        solved_capacity(row),
        unit_mw,
        sized_by_solve=bool(row["p_nom_extendable"]),
    )


def with_size(cfg, name: str, unit_mw: float | None) -> dict:
    """The settings' sizes with this asset's set, or taken out with None."""
    sizes = stored(cfg)
    sizes.pop(name, None)
    return sizes if unit_mw is None else sizes | {name: unit_mw}


def renamed(n, cfg, old: str, new: str | None) -> dict | None:
    """The settings' sizes after ``old`` became ``new`` (None: was deleted); None when nothing moves. The settings know an asset by its
    name alone, so a size stays when another class still has an asset called ``old``."""
    sizes = stored(cfg)
    if old not in sizes or old in names(n):
        return None
    size = sizes.pop(old)
    return sizes if new is None else {**sizes, new: size}


def names(n) -> set[str]:
    """Every asset name a size can be kept under."""
    return {str(name) for attr in _NAMED for name in getattr(n, attr).index}


def undone(n, had: set[str], cfg, then: Mapping | None) -> dict | None:
    """The settings' sizes after an undo that turned a network with the names ``had`` into ``n``; None when nothing
    moves. An asset it brings back takes its size ``then``, one it takes away loses its own, and any other keeps the
    size it has now: entering one is no undo step."""
    now, sizes = names(n), stored(cfg)
    kept = {k: v for k, v in sizes.items() if k in now or k not in had}
    back = {k: v for k, v in (then or {}).items() if k in now - had}
    return None if (after := kept | back) == sizes else after
