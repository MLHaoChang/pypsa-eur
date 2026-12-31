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
#: Sets of buses grow as 2^n, and the ways to lose the spare gensets with
#: both numbers: at most a few seconds of work (``check_work``).
MOST_BUSES = 12
MOST_WORK = 50_000_000
#: The plan's dispatch variables of the outages: 40,000 add about 20 s to a solve.
MOST_ROWS = 40_000
#: Tank levels that share a reserve: the time of the solve grows with the buses squared x the steps. Four
#: buses in a year of hours (140,160) add about 50 s.
MOST_LEVELS = 150_000


def usable_share(low, high) -> float:
    """The part of a tank's size an outage can use: from its highest allowed
    level down to its lowest. A limit that varies counts at its tightest."""
    return max(0.0, float(np.min(high)) - float(np.max(low)))


def outage_window(
    load, step_h: float, hours: float
) -> tuple[np.ndarray, np.ndarray, str]:
    """``(MW, h, basis)`` of the outage the fuel has to last. Where the plan
    holds a full year (``"window"``) it stands for every outage of ``hours``
    in it (``_hardest``), else it is the peak for all of them (``"peak"``)."""
    load = np.asarray(load, dtype=float)
    peak = float(load.max()) if len(load) else 0.0
    steps = math.ceil(hours / step_h - 1e-9)
    if not _full_year(len(load), step_h) or not 0 < steps <= len(load):
        return np.array([peak]), np.array([float(hours)]), "peak"
    return *_hardest(load, step_h, steps, hours - (steps - 1) * step_h), "window"


def _full_year(steps: int, step_h: float) -> bool:
    return steps * step_h >= 8760


def _hardest(load, step_h, steps, part) -> tuple[np.ndarray, np.ndarray]:
    """One outage that is as hard as the hardest of all windows of ``steps``
    steps, for any gensets and tanks (GK A2). The one with the most energy is
    not: a day with less of it and higher peaks can need a second tank.

    Gensets of P MW leave max_u (E(u) - P·u) of a window to others, E(u) the
    energy of its highest u hours. So only the largest E(u) of any window
    counts, and of that only its concave envelope: its slopes are the MW.
    ``part`` h of the first or the last step belong to the outage."""
    n = steps - 1  # the whole steps
    most, with_part = np.zeros(n + 1), np.zeros(n + 1)
    count = len(load) - n
    ends = [(0, n)] if part > step_h * (1 - 1e-9) else [(0, n), (1, 0)]
    room = max(1, 4_000_000 // max(n, 1))
    for whole, partly in ends:
        for at in range(0, count, room):
            stop = min(count, at + room)
            energy = np.zeros((stop - at, n + 1))
            if n:
                rows = np.lib.stride_tricks.sliding_window_view(load[whole:], n)[
                    at:stop
                ]
                np.cumsum(np.sort(rows, axis=1)[:, ::-1], axis=1, out=energy[:, 1:])
            energy *= step_h
            most = np.maximum(most, energy.max(axis=0))
            beside = load[partly + at : partly + stop, None] * part
            with_part = np.maximum(with_part, (energy + beside).max(axis=0))
    u = np.arange(n + 1) * step_h
    points = sorted([*zip(u, most), *zip(u + part, with_part)])
    hull: list[tuple[float, float]] = []
    for x, y in points:
        if hull and x - hull[-1][0] < 1e-9 * step_h:  # the same hours twice
            x, y = hull[-1][0], max(y, hull.pop()[1])
        while len(hull) > 1 and (hull[-1][1] - hull[-2][1]) * (x - hull[-2][0]) <= (
            y - hull[-2][1]
        ) * (hull[-1][0] - hull[-2][0]):
            hull.pop()
        hull.append((x, y))
    x, y = np.array(hull).T
    return np.diff(y) / np.diff(x), np.diff(x)


def check_work(
    buses: int, spare: int, load_steps: int, step_h, hours, periods, levels: int = 0
) -> None:
    """Refuse a site whose fuel check would take minutes: the ways the spare
    gensets can be out x the sets of buses x the steps of the outage, and the
    outages of the plan to look through (``MOST_WORK``), or the plan's
    dispatch of every way (``MOST_ROWS``), or the reserve held in every step
    on the ``levels`` buses whose tank level is modelled (``MOST_LEVELS``),
    in every period."""
    if buses > MOST_BUSES:
        raise ValueError(
            f"the fuel check reads at most {MOST_BUSES} fuel buses, this site has {buses}. Join fuel buses"
        )
    steps = math.ceil(hours / step_h - 1e-9)
    ways = math.comb(buses + spare - 1, spare)
    window = steps if _full_year(load_steps, step_h) and steps <= load_steps else 1
    work = periods * (ways * 2**buses * window + load_steps * steps)
    rows = periods * ways * buses * window
    held = periods * levels**2 * load_steps if buses > 1 else 0
    if work > MOST_WORK or rows > MOST_ROWS:
        fields = ["“Genset redundancy (N+k)”"] * (spare > 0) + ["“Fuel autonomy (h)”"]
        raise ValueError(
            f"this site is too large for the fuel check: {spare} spare "
            f"genset{'' if spare == 1 else 's'} on {buses} fuel bus{'' if buses == 1 else 'es'}, "
            f"for {hours:g} h. Lower {' or '.join(fields)}{', or join fuel buses' if buses > 1 else ''}"
        )
    if held > MOST_LEVELS:
        raise ValueError(
            f"this site is too large for the fuel check: the tanks on {levels} fuel buses, in "
            f"{periods * load_steps:,} time steps. Join fuel buses, or use longer time steps"
        )


def _margins(load, h, power: dict, energy: dict) -> np.ndarray:
    """MWh each set of buses leaves without supply where it alone decides;
    below 0, what is over."""
    load, h = np.asarray(load, dtype=float), np.asarray(h, dtype=float)
    p, e = (np.array([d[b] for b in power], dtype=float) for d in (power, energy))
    held = (np.arange(2 ** len(p))[:, None] >> np.arange(len(p))) & 1 == 1
    # the sum of the marked entries, where some can be infinite
    of = lambda x, mark: np.where(mark, x, 0.0).sum(axis=1)  # noqa: E731
    most = np.minimum(of(p, held)[:, None], load) @ h
    return load @ h - of(e, ~held) - most


def shortage(load, h, power: dict, energy: dict) -> float:
    """MWh of ``load`` that buses with ``power`` MW and ``energy`` MWh
    (electric) leave without supply, whatever way they share it."""
    return max(0.0, float(_margins(load, h, power, energy).max()))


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


def lasts_h(
    load, step_h: float, hours: float, cases: list[dict], energy: dict
) -> float:
    """The hours, at most ``hours``, that the tanks carry the load through any
    outage of that length, whichever of ``cases`` (the MW of each bus) holds."""

    def margins(length) -> np.ndarray:
        mw, h, _ = outage_window(load, step_h, length)
        return np.concatenate([_margins(mw, h, power, energy) for power in cases])

    mw, h, _ = outage_window(load, step_h, hours)
    if all(holds(mw, h, power, energy) for power in cases):
        return float(hours)
    low, high = 0, math.ceil(hours / step_h - 1e-9)
    while high - low > 1:
        mid = (low + high) // 2
        low, high = (low, mid) if margins(mid * step_h).max() > 1e-9 else (mid, high)
    low, high = low * step_h, min(high * step_h, hours)
    under, over = margins(low), margins(high)
    for _ in range(6):
        mid = (low + high) / 2
        at = margins(mid)
        if at.max() > 1e-9:
            high, over = mid, at
        else:
            low, under = mid, at
    # Within a step each margin grows ever faster with the hours, so the
    # straight line from ``low`` to ``high`` meets 0 no later than it does.
    late = over > 1e-9
    room = np.clip(-under[late], 0.0, None)
    low += (high - low) * float((room / (over[late] + room)).min())
    return low if low > TOL else 0.0


def lost_units(units: dict, k: int) -> list[dict]:
    """``[{bus: MW lost}]`` for every way ``k`` gensets can be out: the
    largest units of a bus first. ``units`` is ``{bus: [MW, …]}``. Where a bus
    has fewer units than a way takes from it, another way loses more."""
    if k >= sum(map(len, units.values())):
        return [{b: sum(mw) for b, mw in units.items() if mw}]
    out = []
    for where in itertools.combinations_with_replacement(sorted(units), k):
        if any(where.count(b) > len(units[b]) for b in where):
            continue
        out.append(
            {
                b: sum(sorted(units[b], reverse=True)[: where.count(b)])
                for b in set(where)
            }
        )
    return out or [{}]
