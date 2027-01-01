# SPDX-License-Identifier: MIT
"""Compare the rated voltages of an entry with an existing project."""

from dataclasses import dataclass
from math import isfinite
import re

from services.carrier_kind import electric_buses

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


def _same_level(left: float, right: float) -> bool:
    """Match the existing tolerance, with the named 380/400 kV grid pair."""
    return max(left, right) / min(left, right) <= 1.05 or {left, right} == {
        380.0,
        400.0,
    }


@dataclass(frozen=True, slots=True)
class SiteVoltages:
    voltages_kv: tuple[float, ...] = ()
    country: str | None = None
    has_unrated_bus: bool = False


def of_network(network) -> SiteVoltages:
    """Read the electrical buses without modifying the network."""
    buses = network.buses
    buses = buses[buses.index.map(str).isin(electric_buses(network))]
    rated = set()
    has_unrated_bus = False
    for raw in buses.get("v_nom", ()):
        voltage = _voltage(raw)
        # PyPSA and the map editor use 1 kV when no rating is supplied.
        if voltage is None or voltage == 1.0:
            has_unrated_bus = True
        else:
            rated.add(voltage)
    countries = {code for raw in buses.get("country", ()) if (code := _country(raw))}
    country = next(iter(countries)) if len(countries) == 1 else None
    return SiteVoltages(tuple(sorted(rated)[:50]), country, has_unrated_bus)


def fit(entry, *, voltages_kv, country, has_unrated_bus=False) -> tuple[str, str]:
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
        if not any(_same_level(voltage, bus) for bus in known):
            if has_unrated_bus:
                return (
                    "unknown",
                    f"The entry needs {voltage:g} kV. Some project buses have no rated voltage.",
                )
            nearest = min(known, key=lambda bus: max(voltage, bus) / min(voltage, bus))
            return (
                "no",
                f"The entry needs {voltage:g} kV. The closest project voltage is {nearest:g} kV.",
            )
    return "yes", "Each rated voltage of the entry matches a project voltage."
