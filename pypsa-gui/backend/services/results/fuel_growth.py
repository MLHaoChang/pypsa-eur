# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""How much of a generator's running cost is fuel, so that the finance case grows that part at
the fuel rate and the rest at the operating-cost rate (E5-03, owner decision FUEL-RATE-1).

Which generators burn fuel goes by one explicit list of carriers, never by the carrier's CO2
figure: hydrogen has none, and biomass or nuclear are often entered without one. A carrier on
neither list keeps the operating-cost rate, and the case says so. With a fuel curve the fuel is
known (`services.fuel_curve`); without one it is the typed share of the cost per MWh, 100 % when
none is typed, and the case says that this is assumed. O&M per running hour, start and stop
costs are never fuel. A Link has no fuel here: its fuel is the supply line of its fuel bus."""

from __future__ import annotations

import numpy as np

from services import fuel_curve

BURNS_FUEL = frozenset(
    {
        *("gas", "natural gas", "ccgt", "ocgt", "biogas", "biomethane", "lng", "lpg"),
        *("chp", "gas chp", "biomass chp", "oil", "diesel", "hvo", "fuel oil"),
        *("coal", "hard coal", "lignite", "peat", "waste"),
        *("biomass", "solid biomass", "wood", "nuclear", "uranium"),
        *("hydrogen", "h2", "fuel cell", "ammonia", "nh3", "methanol"),
    }
)
NO_FUEL = frozenset(
    {
        *("solar", "solar rooftop", "solar hsat", "solar thermal", "pv", "csp"),
        *("wind", "onwind", "offwind", "offwind ac", "offwind dc", "offwind float"),
        *("wind onshore", "wind offshore", "onshore wind", "offshore wind"),
        *(
            "hydro",
            "ror",
            "run of river",
            "phs",
            "geothermal",
            "wave",
            "tidal",
            "battery",
        ),
        "grid",  # electricity that is bought
    }
)


def burns_fuel(carrier) -> bool | None:
    """None when the app does not know the carrier."""
    name = " ".join(str(carrier).lower().replace("_", " ").replace("-", " ").split())
    return True if name in BURNS_FUEL else False if name in NO_FUEL else None


def fuel_fraction(n, name: str, mask, opex: float, share: float) -> float:
    """The fuel part of generator ``name``'s running cost ``opex`` over the snapshots of
    ``mask`` (weighted like `n.statistics.opex`), as a fraction of it."""
    w = n.snapshot_weightings.objective.to_numpy(dtype=float)[mask]
    p = n.generators_t.p[name].to_numpy(dtype=float)[mask]
    row = n.generators.loc[name]
    curve = fuel_curve.curve_of(row)
    if curve is not None:
        slope, _, price = curve
        idle = fuel_curve.no_load_fuel_t(n)
        idle = idle[name].to_numpy(dtype=float)[mask] if name in idle else 0.0
        return float((w * (slope * p + idle) * price).sum()) / opex
    cost = n.get_switchable_as_dense("Generator", "marginal_cost", inds=[name])[name]
    quadratic = n.get_switchable_as_dense(
        "Generator", "marginal_cost_quadratic", inds=[name]
    )[name]
    per_mwh = cost.to_numpy(dtype=float)[mask]
    per_mwh = per_mwh + quadratic.to_numpy(dtype=float)[mask] * p
    return share * float((w * p * np.nan_to_num(per_mwh)).sum()) / opex


def fuel_fractions(
    n, assets, fin, key: str, mask, flags: list[str]
) -> dict[str, float]:
    """{generator: the fuel part of its running cost in period ``key``}, for each of the ledger's
    ``assets`` whose running cost is an operating cost there. Flags what is assumed, unknown or
    typed for a generator that cannot use it."""
    out: dict[str, float] = {}
    for a in assets:
        opex = a.opex.get(key)
        if a.component != "Generator" or not opex or a.name not in n.generators_t.p:
            continue
        typed = fin.fuel_share_by_asset.get(a.name)
        carrier = n.generators.at[a.name, "carrier"]
        burns = burns_fuel(carrier)
        curve = fuel_curve.curve_of(n.generators.loc[a.name]) is not None
        if burns is None and not curve:
            flags.append(f"fuel_carrier_unknown:{a.name}:{carrier}")
        if typed is not None and (curve or not burns):
            flags.append(f"fuel_share_not_used:{a.name}")
        if not (burns or curve):
            continue
        if typed is None and not curve:
            flags.append(f"fuel_share_assumed:{a.name}")
        out[a.name] = fuel_fraction(
            n, a.name, mask, opex, 1.0 if typed is None else typed
        )
    if out:
        flags.append("fuel_growth_keeps_dispatch")
    return out
