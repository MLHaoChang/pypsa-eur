"""
Whether a stored network's last run ended without a plan for all hours.

A project saved after a first run in parts (windows, or period by period) that failed holds the hours before the
failure and nothing after it, and reads as solved. The app undoes such a run since its E1-62; this finds the files from
before. A run with a plan leaves a fingerprint of its inputs and a failed one does not, so only a network without a
fingerprint is read.

An hour is without a plan when a load is entered for it, and neither the loads nor the generators have a result in it.
A stored 0 and "no result" look alike there, since a saved file leaves out a series that is 0 throughout. The loads tell
them apart: a solve writes the load of every hour it solved, also one that is supplied by storage or a link alone or
that is left unserved, so a solved hour with an entered load is never 0 in all of them. Where no load has a stored
result at all, nothing can be told and the network keeps its results. An entered load may have been edited since: only
that it is not 0 counts.

The app and the grid package each hold this file, word for word (`services/solver/` and `gridspine/producers/`): the
app opens projects without the grid package, and the grid package reads them without the app.
"""

from __future__ import annotations

FINGERPRINT = "assistant_solve_input_fingerprint"


def has_unsolved_hours(n) -> bool:
    if (getattr(n, "meta", None) or {}).get(FINGERPRINT) or not n.is_solved:
        return False
    served = n.loads_t.p
    if served.empty:
        return False
    active = n.loads.index[n.loads["active"].astype(bool)]
    entered = n.get_switchable_as_dense("Load", "p_set")[active]
    without = (entered.fillna(0) != 0).any(axis=1)
    for table in (served, n.generators_t.p):
        without &= (table.reindex(n.snapshots).fillna(0) == 0).all(axis=1)
    return bool(without.any())
