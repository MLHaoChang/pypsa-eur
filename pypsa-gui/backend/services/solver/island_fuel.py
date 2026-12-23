# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Fuel for the hours an island has to last (E4-19): the arithmetic.

The tanks of the fuel buses carry the critical load over ``fuel_autonomy_h``
when, for every set S of the buses,

    Σ_{b∉S} E_b + Σ_t min(P_S, L_t)·Δt ≥ Σ_t L_t·Δt,

E_b the electric energy the usable fuel of bus b gives, P_S what the gensets
of S can give at once: the minimum cut between tanks, hours and load, so it
is exact. ``solver/island.py`` holds the same limit in the solve with a
dispatch of its own (``_fuel_rows``).
"""

from __future__ import annotations

import itertools
import math

import numpy as np

#: How the fuel is judged. A stored result that does not name it was made
#: under an earlier rule, which counted a full tank to its bottom.
FUEL_RULE = "usable-fuel-1"
#: A tank sized to its need meets it to the solver's own accuracy.
TOL = 1e-6
#: Sets of buses grow as 2^n.
MOST_BUSES = 12


def usable_share(low, high) -> float:
    """The part of a tank's size an outage can use: from its highest allowed
    level down to its lowest. A limit that varies counts at its tightest."""
    return max(0.0, float(np.min(high)) - float(np.max(low)))


def outage_window(
    load, step_h: float, hours: float
) -> tuple[np.ndarray, np.ndarray, str]:
    """``(MW, h, basis)`` of the outage the fuel has to last: the window of
    ``hours`` with the most energy where the plan holds a full year
    (``"window"``), else the peak for all of them (``"peak"``)."""
    load = np.asarray(load, dtype=float)
    peak = float(load.max()) if len(load) else 0.0
    steps = math.ceil(hours / step_h - 1e-9)
    if len(load) * step_h < 8760 or steps > len(load):
        return np.array([peak]), np.array([float(hours)]), "peak"
    last = hours - (steps - 1) * step_h  # a part of the last step
    h = np.array([step_h] * (steps - 1) + [last])
    windows = np.lib.stride_tricks.sliding_window_view(load, steps)
    return windows[int(np.argmax(windows @ h))].copy(), h, "window"


def shortage(load, h, power: dict, energy: dict) -> float:
    """MWh of ``load`` that buses with ``power`` MW and ``energy`` MWh
    (electric) leave without supply, whatever way they share it."""
    load, h = np.asarray(load, dtype=float), np.asarray(h, dtype=float)
    buses = list(power)
    if len(buses) > MOST_BUSES:
        raise ValueError(
            f"the fuel check reads at most {MOST_BUSES} fuel buses, this site has {len(buses)}"
        )
    total = float(load @ h)
    worst = 0.0
    for k in range(len(buses) + 1):
        for held in itertools.combinations(buses, k):
            others = sum(energy[b] for b in buses if b not in held)
            most = float(np.minimum(sum(power[b] for b in held), load) @ h)
            worst = max(worst, total - others - most)
    return worst


def holds(load, h, power: dict, energy: dict) -> bool:
    total = float(np.asarray(load) @ np.asarray(h))
    return shortage(load, h, power, energy) <= TOL * total + 1e-9


def need_of(bus, load, h, power: dict, energy: dict) -> float:
    """MWh (electric) ``bus`` has to hold beside the others as they are, at
    most what its gensets can burn."""
    most = float(
        np.minimum(power[bus], np.asarray(load, dtype=float))
        @ np.asarray(h, dtype=float)
    )
    return min(most, shortage(load, h, power, {**energy, bus: 0.0}))


def lasts_h(load, h, power: dict, energy: dict) -> float:
    """The hours from the start of the outage the tanks carry the load."""
    h = np.asarray(h, dtype=float)
    if holds(load, h, power, energy):
        return float(h.sum())
    ends = np.cumsum(h)
    low, high = 0.0, float(ends[-1])
    for _ in range(50):
        mid = (low + high) / 2
        part = np.clip(mid - (ends - h), 0.0, h)
        low, high = (
            (mid, high) if shortage(load, part, power, energy) <= 1e-9 else (low, mid)
        )
    return low if low > TOL else 0.0


def lost_units(units: dict, k: int) -> list[dict]:
    """``[{bus: MW lost}]`` for every way ``k`` gensets can be out: the
    largest units of a bus first. ``units`` is ``{bus: [MW, …]}``."""
    out = []
    for where in itertools.combinations_with_replacement(sorted(units), k):
        out.append(
            {
                b: sum(sorted(units[b], reverse=True)[: where.count(b)])
                for b in set(where)
            }
        )
    return out or [{}]
