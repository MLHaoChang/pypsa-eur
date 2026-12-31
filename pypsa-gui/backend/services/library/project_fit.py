# SPDX-License-Identifier: MIT
"""Compare the rated voltages of an entry with an existing project."""

from math import isfinite
import re

_COUNTRY = re.compile(r"[A-Za-z]{2}\Z")


def _country(value: object) -> str | None:
    if isinstance(value, str) and _COUNTRY.fullmatch(code := value.strip()):
        return code.upper()
    return None


def _voltage(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if isfinite(number) and number > 0 else None


def of_network(network) -> tuple[tuple[float, ...], str | None]:
    """Read the electrical buses without modifying the network."""
    buses = network.buses
    if "carrier" in buses:
        electrical = buses["carrier"].fillna("").astype(str).str.strip().str.upper()
        buses = buses[electrical.isin(("", "AC", "DC"))]
    rated = sorted(
        {v for raw in buses.get("v_nom", ()) if (v := _voltage(raw)) is not None}
    )
    countries = {code for raw in buses.get("country", ()) if (code := _country(raw))}
    country = next(iter(countries)) if len(countries) == 1 else None
    return tuple(rated[:50]), country


def fit(entry, *, voltages_kv, country) -> tuple[str, str]:
    """Each rated entry voltage must match one of the project's bus voltages."""
    if entry.unreadable:
        return "unknown", "This Library entry could not be read."
    entry_country, site_country = _country(entry.country), _country(country)
    if entry_country and site_country and entry_country != site_country:
        return (
            "no",
            f"This entry is for {entry_country}; the project is in {site_country}.",
        )
    needed = sorted(
        {v for raw in entry.voltages_kv if (v := _voltage(raw)) is not None}
    )
    known = sorted({v for raw in voltages_kv if (v := _voltage(raw)) is not None})
    if not needed or not known:
        return (
            "unknown",
            "The entry or project does not give a rated voltage to compare.",
        )
    for voltage in needed:
        if not any(max(voltage, bus) / min(voltage, bus) <= 1.05 for bus in known):
            nearest = min(known, key=lambda bus: max(voltage, bus) / min(voltage, bus))
            return (
                "no",
                f"The entry needs {voltage:g} kV. The closest project voltage is {nearest:g} kV.",
            )
    return "yes", "Each rated voltage of the entry matches a project voltage."
