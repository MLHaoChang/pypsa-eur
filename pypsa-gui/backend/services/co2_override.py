# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A per-snapshot CO2 intensity (t per MWh of electricity) for a generator, in
``generators_t.eh_co2_t_per_mwh`` (DC template review 03: the grid's intensity
by period). One reader for every surface that counts or prices CO2 — the two
Emissions views, the solve diagnostics, the asset results and the LP's CO2
price — so they cannot disagree. A generator with no column there is counted
at its carrier's ``co2_emissions`` / efficiency, bit for bit as before."""

from __future__ import annotations

import math

import pandas as pd

OVERRIDE_ATTR = "eh_co2_t_per_mwh"


def has_override(n, name) -> bool:
    t = n.generators_t.get(OVERRIDE_ATTR)
    return t is not None and name in t.columns


def flat_t_per_mwh(gen: pd.Series, t_per_mwh_fuel: float) -> float:
    """Tonnes CO2 per MWh el of a generator at a snapshot with no override
    figure: its carrier's t per MWh of fuel over its efficiency, a fuel-curve
    genset's times its slope (GK B H1). A missing, non-finite or non-positive
    efficiency reads 1. The one fallback the Emissions views and the CO2 limit
    goal's cap row share."""
    import math

    from services import fuel_curve

    if t_per_mwh_fuel == 0:
        return 0.0
    eff = float(gen.get("efficiency", 1.0))
    if not math.isfinite(eff) or eff <= 0:
        eff = 1.0
    slope = fuel_curve.curve_slope(gen)
    return t_per_mwh_fuel * slope if slope is not None else t_per_mwh_fuel / eff


def fuel_units_without_efficiency(n) -> list[str]:
    """The generators that burn a fossil fuel with CO2 but state no efficiency (missing, or PyPSA's default 1): their
    CO2 is counted as if all the fuel's energy became electricity, which is too low. A fuel curve, an efficiency per
    snapshot or a stated CO2 figure is an answer; so is a carrier that is no fuel, such as the grid."""
    from services import fuel_curve
    from services.economics import co2_intensity_map
    from services.validation_service import _looks_fossil

    gens, co2 = n.generators, co2_intensity_map(n)
    eff_t = n.generators_t.get("efficiency")
    out = []
    for name in gens.index:
        gen = gens.loc[name]
        carrier = str(gen.get("carrier", ""))
        if not co2.get(carrier.lower(), 0.0) > 0 or not _looks_fossil(carrier):
            continue
        if has_override(n, name) or fuel_curve.curve_slope(gen) is not None:
            continue
        if eff_t is not None and name in eff_t.columns:
            continue
        eff = pd.to_numeric(gen.get("efficiency", 1.0), errors="coerce")
        if not math.isfinite(eff) or eff <= 0 or eff == 1.0:
            out.append(str(name))
    return out


def efficiency_note(names: list[str]) -> str | None:
    """What every CO2 figure says while a fuel unit states no efficiency; None when all do."""
    if not names:
        return None
    shown = ", ".join(names[:5]) + (
        f" and {len(names) - 5} more" if len(names) > 5 else ""
    )
    return (
        f"No efficiency entered for {shown}. The CO2 is counted as if all of the fuel's energy became electricity, so "
        "it is too low. Enter the efficiency of each unit."
    )


def t_per_mwh_series(n, name, t_per_mwh_fuel: float, index=None) -> pd.Series | None:
    """Tonnes CO2 per MWh el of generator ``name`` at each snapshot of ``index``
    when its efficiency varies by snapshot (``generators_t.efficiency``, the
    static value where a snapshot has none: PyPSA's ``get_switchable_as_dense``,
    the rule its CO2 constraint counts by). A non-finite or non-positive value
    reads 1, as in `flat_t_per_mwh`. None without such a column, on a
    non-emitting carrier, or for a fuel-curve genset, which keeps its slope."""
    from services import fuel_curve

    eff_t = n.generators_t.get("efficiency")
    if t_per_mwh_fuel == 0 or eff_t is None or name not in eff_t.columns:
        return None
    gen = n.generators.loc[name]
    if fuel_curve.curve_slope(gen) is not None:
        return None
    static = pd.to_numeric(gen.get("efficiency", 1.0), errors="coerce")
    eff = (
        pd.to_numeric(eff_t[name], errors="coerce")
        .reindex(n.snapshots if index is None else index)
        .fillna(static)
    )
    eff = eff.where(eff.map(math.isfinite) & (eff > 0), 1.0)
    return (t_per_mwh_fuel / eff).astype(float)


def override_series(n, name, default: float, index=None) -> pd.Series | None:
    """Tonnes CO2 per MWh el of generator ``name`` at each snapshot of ``index`` (the
    network's snapshots by default); a snapshot with no figure reads ``default``,
    the carrier's own t/MWh el. None when the generator has no override."""
    if not has_override(n, name):
        return None
    s = n.generators_t[OVERRIDE_ATTR][name]
    return (
        s.reindex(n.snapshots if index is None else index).fillna(default).astype(float)
    )


def intensity_series(
    n, name, t_per_mwh_fuel: float, flat: float, index=None
) -> pd.Series | None:
    """Tonnes CO2 per MWh el of generator ``name`` at each snapshot of ``index``:
    the override figure where it has one, else the carrier's ``t_per_mwh_fuel``
    over the snapshot's efficiency (`t_per_mwh_series`), else ``flat``. None when
    neither an override nor a time-varying efficiency applies, so the caller
    keeps its single ``flat`` figure. The one per-snapshot rule every CO2 reader
    shares (AA 23, DC 02a)."""
    varying = t_per_mwh_series(n, name, t_per_mwh_fuel, index)
    ovr = override_series(n, name, flat if varying is None else varying, index)
    return varying if ovr is None else ovr
