# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Which load must stay on: the one definition every reader shares (E4-54).

Two marks, both ``eh_critical``:

* on a **bus**: the bus is the site's critical side, and every load on it is critical;
* on a **load**: this load is critical wherever it is, and its bus is not. What a
  critical load cannot run without is marked too: a data centre's cooling, on the
  same bus as its offices.

So a reader asks one of three questions:

* ``critical_loads``: which loads must stay on (what is lost, what an island keeps);
* ``critical_buses``: which bus is the site (its boundary, its feeders, firm capacity);
* ``fed_buses``: which buses a critical load hangs on (whose only path must be counted).
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np

COLUMN = "eh_critical"


def _marked(frame) -> set[str]:
    from services.solver.process_uc import flag_column

    if frame is None or frame.empty:
        return set()
    return {str(x) for x in frame.index[flag_column(frame, COLUMN)]}


def critical_buses(n) -> set[str]:
    """The buses marked critical."""
    return _marked(n.buses)


def marked_loads(n) -> set[str]:
    """The loads marked themselves, on a critical bus or not."""
    return _marked(n.loads)


def critical_loads(n, buses: Iterable = (), loads: Iterable = ()) -> set[str]:
    """Every load that must stay on: marked, or on a critical bus. ``buses`` and
    ``loads`` are critical besides the marks (a study's own list)."""
    if n.loads is None or n.loads.empty:
        return set()
    at = critical_buses(n) | {str(b) for b in buses}
    named = marked_loads(n) | {str(x) for x in loads}
    return {
        str(x) for x, b in n.loads["bus"].items() if str(b) in at or str(x) in named
    }


def loads_beside(n, buses: Iterable = ()) -> set[str]:
    """The marked loads that are not on a critical bus: a count per bus misses them."""
    at = critical_buses(n) | {str(b) for b in buses}
    return {x for x in marked_loads(n) if str(n.loads.at[x, "bus"]) not in at}


def fed_buses(n) -> set[str]:
    """The critical buses and the buses of the marked loads."""
    return critical_buses(n) | {str(n.loads.at[x, "bus"]) for x in marked_loads(n)}


def load_mw(n, names: Iterable[str]) -> np.ndarray:
    """MW of these loads together, per snapshot, as stored; a switched-off load is 0."""
    from services.adequacy.demand import loads_in_service

    total = np.zeros(len(n.snapshots))
    series = n.loads_t.p_set
    for x in n.loads.index.intersection(list(names)).intersection(loads_in_service(n)):
        if x in series.columns:
            # ``n`` can be one period's view, whose series are the whole plan's.
            total += series[x].loc[n.snapshots].to_numpy(float)
        else:
            total += float(n.loads.at[x, "p_set"] or 0.0)
    return total


def differences(n, island: dict | None) -> tuple[list[str], list[str]]:
    """``(electrical only, network only)``: the loads that only one side marks
    critical. Two empty lists when they agree, or when one side names none."""
    from services.adequacy.dc_backup import critical_loads as electrical

    here, there = critical_loads(n), set(electrical(island))
    if not here or not there:
        return [], []
    return sorted(there - here), sorted(here - there)


def quoted(names: Iterable[str], most: int = 5) -> str:
    """Names for a sentence: “a”, “b” and “c”; from the sixth on, how many more."""
    names = [f"“{x}”" for x in names]
    if len(names) > most:
        names = [*names[:most], f"{len(names) - most} more"]
    return " and ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names)


def note(n, island: dict | None) -> str | None:
    """The sentence beside every figure of the critical load in a project whose
    electrical model marks other loads as critical than its network; None otherwise."""
    there, here = differences(n, island)
    if not there and not here:
        return None
    parts = []
    if there:
        parts.append(
            f"The electrical model counts {quoted(there)} as critical, but the "
            "reliability figures don't."
        )
    if here:
        parts.append(
            f"The reliability figures count {quoted(here)} as critical, but the "
            "electrical model doesn't."
        )
    return " ".join(parts) + (
        " Tick “Critical load” on the load's card, or change the critical loads in the "
        "island settings, so that both mark the same loads. Then run the reliability "
        "study again."
    )


def sidecar(storage) -> dict | None:
    """The project's electrical island settings; None without any it can read."""
    from pathlib import Path

    from services.adequacy.island_config import (
        SIDECAR_NAME,
        ContractError,
        load_island_config,
    )

    if not storage:
        return None
    try:
        return load_island_config(Path(storage) / SIDECAR_NAME)
    except (ContractError, OSError, ValueError):
        return None  # refused by name where the settings themselves are read


def note_field(ctx) -> dict:
    """``note`` as a payload field; empty when there is none, so every other payload
    keeps its keys."""
    n = getattr(ctx, "network", None)
    found = (
        note(n, sidecar(getattr(ctx, "storage_dir", None))) if n is not None else None
    )
    return {"critical_load_note": found} if found else {}
