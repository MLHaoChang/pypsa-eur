# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What the simulation does not draw but whose size is known: faults of the switchboards that the units share, protection
that trips without a fault, and a fault that a breaker does not clear.

They are worked out from the site's own network, never from a name, and stand on the bad end of a figure, never on its
mean (``contracts.Sized``). Each takes the bad end of its assumed values, and for the energy the load that it takes out.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping

from services.adequacy import board_faults as B
from services.adequacy.bop import BOP_LIBRARY
from services.integrated_design import contracts as C

TRIP, NOT_CLEARED, COOLING = "protection_trip", "fault_not_cleared", "cooling"

#: The bad end of the values: a fault of a board per breaker on it, a trip without a fault once in 15 years for 4 h, and
#: a breaker that alone feeds a load once in 210 years for 168 h (``.scratch/integrated-design/issues/
#: 01-p0-first-slice.md``, condition 12, with the sources).
BAD_END = B.Rates(B.BUS_YEARS_BAD, trip_hours=4 / 15, load_breaker_hours=168 / 210)
#: A fault that its breaker does not clear: the electrical faults of one branch in a year, the share not cleared at its
#: bad end, and the hours to restore the board.
FAULTS_A_BRANCH, NOT_CLEARED_SHARE = 0.02, 0.06
#: Hours a year of a cooling plant whose load needs two of its three units (the same condition).
COOLING_H = 0.2
RESTORE_H = BOP_LIBRARY["protection_restore"].mttr_hours


def of(n, *, outside: Collection[str], loads_mwh: Mapping[str, float], peaks_mw: Mapping[str, float]) -> dict[str, tuple[C.Sized, ...]]:  # fmt: skip
    """The lines for the hours short (``lole``) and for the energy (``eens``) a year of network ``n``. ``outside``: the
    buses of the grid's own side; ``loads_mwh``: the demand a year of each load that the goal counts, and
    ``peaks_mw`` the most it takes in an hour: a source counts for a load only where it can carry it. Raises
    ``board_faults.LayoutError`` where the network does not show how a load is fed."""
    layout = B.layout_of(n, outside=outside, loads=loads_mwh, peaks_mw=peaks_mw)
    demand = {f"loads/{x}": v for x, v in loads_mwh.items()}
    every = math.fsum(demand.values())
    states = {f"{c.element} at {c.section}": ((), c) for c in layout.connections}
    parts = B.board_faults(layout, BAD_END)

    def energy(p: B.Part) -> float:
        state = states[p.where] if p.kind == B.LOAD_BREAKER else ((p.where,), None)
        rest = layout.kept(*state)
        lost = layout.loads - rest
        # The rest can be short of supply too, every load at the worst, unless it is known to be carried.
        part = lost and layout.carries(rest, *state)
        mwh = math.fsum(demand[x] for x in lost) if part else every
        return p.hours * mwh / C.HOURS_A_YEAR

    trips = [p for p in parts if p.kind == B.TRIP]
    boards = [p for p in parts if p.kind != B.TRIP]
    breakers = sum(p.connections for p in boards if p.kind != B.LOAD_BREAKER)
    alone = sum(p.kind == B.LOAD_BREAKER for p in boards)
    branches = len({c.element for c in layout.connections})
    not_cleared = branches * FAULTS_A_BRANCH * NOT_CLEARED_SHARE * RESTORE_H
    lines = (
        (
            C.SWITCHGEAR,
            f"Faults of the switchboards that the units share: {breakers} breakers on {len(layout.boards)} "
            f"{'board' if len(layout.boards) == 1 else 'boards'}, and {alone} that alone "
            f"{'feeds' if alone == 1 else 'feed'} a load. This holds for repair around the clock",
            B.hours_of(boards),
            math.fsum(energy(p) for p in boards),
            "one fault of a board in 650 years for each of its breakers, 87 h to repair; one failure in 210 years of a "
            "breaker that alone feeds a load, 168 h to repair",
        ),
        (
            TRIP,
            "Protection that switches a board off without a fault",
            B.hours_of(trips),
            math.fsum(energy(p) for p in trips),
            "once in 15 years for each board with a source on it, 4 h",
        ),
        (
            NOT_CLEARED,
            f"A fault that its breaker does not clear, on {branches} branches",
            not_cleared,
            not_cleared * every / C.HOURS_A_YEAR,
            f"{FAULTS_A_BRANCH:g} faults a year on each branch, {NOT_CLEARED_SHARE:.0%} of them not cleared, "
            f"{RESTORE_H:g} h to restore the board",
        ),
        (
            # No load of a network says whether it stops without cooling, so every site has this line.
            COOLING,
            "Failure of the cooling: the project does not say whether a load stops without it. A fault that stops all "
            "chillers at once is not counted, as no published figure was found",
            COOLING_H,
            COOLING_H * every / C.HOURS_A_YEAR,
            f"{COOLING_H:g} h a year where two of three cooling units are needed",
        ),
    )
    out = {"lole": [], "eens": []}
    for key, text, hours, mwh, source in lines:
        for index, adds in (("lole", hours), ("eens", mwh)):
            out[index].append(C.Sized(key, text, adds, C.Source(C.ASSUMED, source)))
    return {index: tuple(found) for index, found in out.items()}
