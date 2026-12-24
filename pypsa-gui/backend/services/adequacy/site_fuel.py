# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The site's own fuel tank, as entered, in the outage simulation (E4-43 part 2).

``fuel_tank`` simulates a tank; this reads it from the project: the size and the
delivery time of the island requirements, and which gensets burn from it
(``fuel_source``). Without a size, or without a delivery time where none can be
assumed, nothing is followed and the fuel counts as endless, which every result
says (``fuel_tank.endless``)."""

from __future__ import annotations

import pathlib
from dataclasses import replace

from services.adequacy import fuel_source as FS  # noqa: N812
from services.adequacy.fuel_tank import Tank

NAME = "fuel tank"

#: Hours to a delivery at a site with a grid connection where none is entered
#: (owner, FUEL-DELIVERY-1); off the grid it has to be entered.
DELIVERY_H = 72.0

NO_SIZE = "No tank size is entered."
NO_DELIVERY = (
    "The site has no grid connection, so enter how long a fuel delivery takes."
)


def connected(scope) -> bool:
    """Whether the grid can supply the site in some hour (``hub_fleet_scope``)."""
    return any(m.model not in ("islanded", "excluded") for m in scope.link_models)


def entered(project_dir) -> dict:
    """``{field: (value, assumed)}`` of the tank's size and the delivery time; a
    field nobody filled in is not there. An unreadable file is its own error."""
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config

    if not project_dir:
        return {}
    cfg = load_island_config(pathlib.Path(project_dir) / SIDECAR_NAME)
    req = (cfg or {}).get("requirements") or {}
    values, sources = req.get("values") or {}, req.get("sources") or {}
    return {
        f: (float(values[f]), sources.get(f, "assumed") == "assumed")
        for f in ("fuel_tank_mwh", "fuel_delivery_h")
        if values.get(f)
    }


def on_tank(n, units) -> tuple:
    """``((name, efficiency), ...)`` of the sampled ``units`` on the tank."""
    return tuple(
        (u.name, FS.efficiency_of(n, u.name)[0])
        for u in units
        if u.name in n.generators.index
        and FS.source_of(n.generators.at[u.name, "carrier"]) == FS.TANK
    )


def apply(n, inputs, scope, project_dir):
    """``(inputs, why)``: with the site's tank, or as they are and ``why`` the
    fuel of the units that burn from a tank is not followed (None: no such
    unit, or it is followed)."""
    burning = on_tank(n, inputs.units)
    if not burning:
        return inputs, None
    said = entered(project_dir)
    if "fuel_tank_mwh" not in said:
        return inputs, NO_SIZE
    size, size_assumed = said["fuel_tank_mwh"]
    if "fuel_delivery_h" in said:
        hours, hours_assumed = said["fuel_delivery_h"]
    elif connected(scope):
        hours, hours_assumed = DELIVERY_H, True
    else:
        return inputs, NO_DELIVERY
    tank = Tank(
        NAME,
        size,
        burning,
        # The simulation's step; a delivery within the hour is one an hour later.
        max(hours, 1.0),
        size_assumed=size_assumed,
        delivery_assumed=hours_assumed,
    )
    return replace(inputs, tank=tank), None
