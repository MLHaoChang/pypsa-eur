# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Where the fuel of a genset drawn as a Generator comes from, and how much of it it burns (FUEL-TANK-1).

A genset drawn as a Link burns from its own fuel bus; the model says what is on it. A Generator has no such
bus, so its carrier decides, unit by unit: gas comes by pipeline, also where a tank is entered, and oil or
diesel from the site's one tank (``requirements.fuel_tank_mwh``)."""

from __future__ import annotations

import math

from services.adequacy.bop import fuel_kind

PIPELINE, TANK = "pipeline", "tank"

#: MWh of diesel in a m³ at the lower heating value: 36 MJ/l, Directive (EU) 2018/2001, Annex III. The
#: field that takes m³ converts with the same figure (``islandWords.ts``; parity test).
DIESEL_MWH_PER_M3 = 10.0

#: MWh of fuel for a MWh of electricity where no efficiency is entered: the load spec's default (a diesel figure,
#: lower heating value; parity test). It stands here because an integrated design pins this module's code.
DEFAULT_HEAT_RATE = 2.8


def source_of(carrier) -> str | None:
    """``PIPELINE``, ``TANK``, or None where the carrier does not tell. Biogas does not: it is often made on
    the site."""
    if str(carrier).strip().lower() == "biogas":
        return None
    return {"gas_supply_line": PIPELINE, "fuel_storage_onsite": TANK}.get(
        fuel_kind(carrier)
    )


def default_efficiency() -> float:
    """``DEFAULT_HEAT_RATE`` as an efficiency."""
    return 1.0 / DEFAULT_HEAT_RATE


def efficiency_of(n, generator) -> tuple[float, bool]:
    """``(efficiency, assumed)`` of a Generator that burns fuel, at its lowest over the year. PyPSA's 1.0
    means that nothing was entered, and no engine reaches it: ``default_efficiency`` then."""
    series = n.generators_t.efficiency
    found = (
        series[generator].min()
        if generator in series
        else n.generators.at[generator, "efficiency"]
    )
    eta = float(found)
    if math.isfinite(eta) and 0.0 < eta < 1.0:
        return eta, False
    return default_efficiency(), True


def tank_words(n, gensets) -> str | None:
    """What the entered tank does on this site, where that is not simply all of it: the gensets it serves, and
    why not the others. None where every genset burns from it, or there is none."""
    from services.solver.island import _named

    links = [g for g in gensets if g in n.links.index]
    kinds: dict = {PIPELINE: [], TANK: [], None: []}
    for g in gensets:
        if g in n.generators.index:
            kinds[source_of(n.generators.at[g, "carrier"])].append(g)
    if not (links or kinds[PIPELINE] or kinds[None]):
        return None
    if not (links or kinds[TANK] or kinds[None]):
        return "Not used. Your generators run on gas, which counts as a supply line."

    def verb(names, one, many):
        return f"{_named(names)} {one if len(names) == 1 else many}"

    said = [f"Serves {_named(kinds[TANK])} only." if kinds[TANK] else "Not used."]
    if kinds[PIPELINE]:
        said.append(
            f"{verb(kinds[PIPELINE], 'runs', 'run')} on gas, which counts as a supply line."
        )
    if links:
        said.append(
            f"{verb(links, 'burns', 'burn')} what is stored on the fuel bus in the model."
        )
    if kinds[None]:
        said.append(
            f"Where the fuel of {_named(kinds[None])} comes from is not known from the carrier."
        )
    return " ".join(said)
