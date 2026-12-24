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

import numpy as np

from services.adequacy import fuel_source as FS  # noqa: N812
from services.adequacy.fuel_tank import ASSUMED_H, Tank, full_burn

NAME = "fuel tank"

#: Hours to a delivery at a site with a grid connection where none is entered
#: (owner, FUEL-DELIVERY-1); off the grid it has to be entered.
DELIVERY_H = 72.0

NO_SIZE = "No tank size is entered."
NO_DELIVERY = "The site has no grid connection in every modelled year, so enter how long a fuel delivery takes."


def connected(scope, periods) -> bool:
    """Whether the grid can supply the site in each of ``periods``, as built there
    (``hub_fleet_scope``)."""
    from services.adequacy.activity import block_capacity

    firm = scope.import_firm_mw
    return all(
        any(
            block_capacity(u.capacity_mw, u.capacity_series, a, b) > 0.0
            for u in scope.import_units
        )
        or (firm is not None and float(np.max(np.asarray(firm)[a:b])) > 0.0)
        for _, a, b in periods
    )


def entered(project_dir) -> dict | None:
    """``{field: (value, assumed)}`` of the tank's size and the delivery time; a
    field nobody filled in is not there. None where the project has no island
    requirements, as a power grid. An unreadable file is its own error."""
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config

    if not project_dir:
        return None
    cfg = load_island_config(pathlib.Path(project_dir) / SIDECAR_NAME)
    if cfg is None:
        return None
    req = cfg.get("requirements") or {}
    values, sources = req.get("values") or {}, req.get("sources") or {}
    return {
        f: (float(values[f]), sources[f] == "assumed")
        for f in ("fuel_tank_mwh", "fuel_delivery_h")
        if values.get(f)
    }


def _on_tank(n, name) -> bool:
    return (
        name in n.generators.index
        and FS.source_of(n.generators.at[name, "carrier"]) == FS.TANK
    )


def _drawn(n, inputs):
    """``inputs`` with the gensets on the tank that count as never failing among
    its units: netted out of the load, their fuel could not run out."""
    from services.adequacy.activity import ActivityContext
    from services.adequacy.copt import CoptUnit, must_take_generators

    units, residual, vre = [], inputs.residual, dict(inputs.vre_profiles)
    ctx = None
    for g in must_take_generators(n):
        if not _on_tank(n, g):
            continue
        ctx = ctx or ActivityContext(n, "generators", inputs.periods)
        cap, series = ctx.capacity_series(g, n.generators.loc[g])
        table = n.generators_t.p_max_pu
        share = (
            table[g].reindex(n.snapshots).fillna(0.0).to_numpy(dtype=float)
            if g in table
            else np.full(len(n.snapshots), float(n.generators.at[g, "p_max_pu"]))
        )
        share = np.clip(np.nan_to_num(share, nan=1.0), 0.0, None)
        units.append(
            CoptUnit(
                name=g,
                capacity_mw=cap,
                q=0.0,
                mttr_hours=1.0,
                source="never_failing",
                profile=share,
                capacity_series=series,
            )
        )
        residual = residual + share * (cap if series is None else series)
        vre.pop(g, None)
    if not units:
        return inputs
    return replace(
        inputs,
        units=(*inputs.units, *units),
        residual=np.ascontiguousarray(residual),
        vre_profiles=vre,
    )


def project_dir():
    """Where the project a study runs for keeps its files: the study's own copy
    of them on a worker (``private_study``), None for an unsaved project."""
    from services.pypsa_service import PyPSAService

    return getattr(PyPSAService.solve_target_context(), "storage_dir", None)


def apply(n, inputs, scope):
    """``inputs`` with the site's tank, or as they are with ``fuel_why`` the fuel
    of the gensets that burn from one is not followed. ``n``: the network the
    fleet was read from (``link_supply.fleet_side``)."""
    if not any(_on_tank(n, g) for g in inputs.fuel_units):
        return inputs
    said = entered(project_dir())
    if said is None:
        return inputs
    if "fuel_tank_mwh" not in said:
        return replace(inputs, fuel_why=NO_SIZE)
    size, size_assumed = said["fuel_tank_mwh"]
    if "fuel_delivery_h" in said:
        hours, hours_assumed = said["fuel_delivery_h"]
    elif connected(scope, inputs.periods):
        hours, hours_assumed = DELIVERY_H, True
    else:
        return replace(inputs, fuel_why=NO_DELIVERY)
    inputs = _drawn(n, inputs)
    on_tank = tuple(
        (u.name, FS.efficiency_of(n, u.name)[0])
        for u in inputs.units
        if _on_tank(n, u.name)
    )
    # Off the grid the gensets run all year: there the load decides the size, not
    # their rating, and the stored one counts (GK A2).
    if size_assumed and connected(scope, inputs.periods):
        size = max(size, ASSUMED_H * full_burn(inputs, on_tank))
    tank = Tank(
        NAME,
        size,
        on_tank,
        # A delivery within the hour comes at the end of it.
        max(hours, 1.0),
        size_assumed=size_assumed,
        delivery_assumed=hours_assumed,
    )
    return replace(inputs, tank=tank)
