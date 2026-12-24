# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Fuel units that state no efficiency (E5-34). A carrier's ``co2_emissions`` is per MWh of fuel, so a unit without an
efficiency (PyPSA's default is 1) is counted as if all of the fuel's energy became electricity: its CO2 is too low.
The totals keep counting it so, as PyPSA's own CO2 limit does, and say which units it is."""

from __future__ import annotations

import re

import pandas as pd
from services import fuel_curve
from services.co2_override import has_override
from services.economics import co2_intensity_map
from services.validation_service import _looks_fossil

#: Fuels that the zero-CO2 check's words leave out (there, a synthetic fuel with 0 is right; here the CO2 is above 0).
_MORE_FUELS = re.compile(r"\b(lng|lpg|hfo|kerosene|propane|butane|gasoline|petrol)\b")
SHOWN = 5


def _burns_fossil_fuel(carrier: str) -> bool:
    words = carrier.lower().replace("_", " ").replace("-", " ")
    return _looks_fossil(words) or bool(_MORE_FUELS.search(words))


def _states_efficiency(n, name: str) -> bool:
    """A usable figure other than 1 in every hour: an efficiency per snapshot, with the unit's own where it has none."""
    own = pd.to_numeric(n.generators.at[name, "efficiency"], errors="coerce")
    per_hour = n.generators_t.efficiency
    if name not in per_hour.columns:
        values = pd.Series([own])
    else:
        values = pd.to_numeric(per_hour[name], errors="coerce").fillna(own)
    return bool(((values > 0) & (values != 1.0) & (values != float("inf"))).all())


def fuel_units_without_efficiency(n) -> list[str]:
    """The generators that burn a fossil fuel with CO2 and state no efficiency. Not named: a fuel supply (it feeds a
    bus of fuel, and its CO2 per MWh of fuel is right), a carrier that is no fuel such as the grid, and a unit whose
    fuel curve or own CO2 figure answers the question."""
    gens, co2 = n.generators, co2_intensity_map(n)
    out = []
    for name in gens.index:
        gen = gens.loc[name]
        carrier = str(gen.get("carrier", ""))
        if not co2.get(carrier.lower(), 0.0) > 0 or not _burns_fossil_fuel(carrier):
            continue
        bus = str(gen.get("bus", ""))
        bus_carrier = str(n.buses.at[bus, "carrier"]) if bus in n.buses.index else ""
        if co2.get(bus_carrier.lower(), 0.0) > 0 or _burns_fossil_fuel(bus_carrier):
            continue
        if has_override(n, name) or fuel_curve.curve_slope(gen) is not None:
            continue
        if not _states_efficiency(n, name):
            out.append(str(name))
    return out


def efficiency_note(names: list[str]) -> str | None:
    """What a CO2 figure says while these units state no efficiency; None without any."""
    if not names:
        return None
    if len(names) == 1:
        return (
            f"“{names[0]}” has no efficiency (100 % is assumed). Its CO₂ is counted as if all of the fuel's energy became "
            "electricity, so it is too low. Enter its efficiency."
        )
    more = f" and {len(names) - SHOWN} more" if len(names) > SHOWN else ""
    shown = ", ".join(f"“{name}”" for name in names[:SHOWN])
    return (
        f"These units have no efficiency (100 % is assumed): {shown}{more}. Their CO₂ is counted as "
        "if all of the fuel's energy became electricity, so it is too low. Enter the efficiency of each."
    )


def emissions_note(n, dispatch: pd.DataFrame) -> str | None:
    """``efficiency_note`` for a CO2 total over ``dispatch`` (MW per snapshot): only units that ran make it too low."""
    ran = {str(g) for g in dispatch.columns if (dispatch[g].fillna(0.0) > 1e-6).any()}
    return efficiency_note([g for g in fuel_units_without_efficiency(n) if g in ran])
