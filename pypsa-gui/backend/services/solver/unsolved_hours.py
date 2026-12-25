"""
Whether the results stored in a network cover only some of its hours.

A project saved after a first run in parts (windows, or period by period) that failed holds the hours before the
failure and nothing after it, and reads as solved. The app undoes such a run since its E1-62; this finds the files from
before, and a file solved outside the app for its first hours only. A run of the app with a plan leaves a fingerprint
of its inputs, so only a network without one is read.

The hours are without a result when a load is entered for one of the last hours, and nothing has a result from there to
the end. Hours without a result before others with one are never counted: such a run leaves only its last hours empty,
and a load may have been entered since the solve.

A stored 0 and "no result" look alike, since a saved file leaves out a series that is 0 throughout. The loads tell them
apart: a solve writes the load of every hour it solved, also one that is supplied by storage or a link alone or that is
left unserved, so a solved hour with an entered load is never 0 in all of them. Where no load has a stored result at
all, nothing can be told and the network keeps its results.

The app and the grid package each hold this file, word for word (`services/solver/` and `gridspine/producers/`): the
app opens projects without the grid package, and the grid package reads them without the app.
"""

from __future__ import annotations

FINGERPRINT = "assistant_solve_input_fingerprint"

#: What a solve writes for an hour. The price and the storage level also show an hour solved without any load.
_RESULTS = (
    ("loads", "p"),
    ("generators", "p"),
    ("links", "p0"),
    ("storage_units", "p"),
    ("storage_units", "state_of_charge"),
    ("stores", "p"),
    ("stores", "e"),
    ("buses", "marginal_price"),
)


def has_unsolved_hours(n) -> bool:
    if (getattr(n, "meta", None) or {}).get(FINGERPRINT) or not n.is_solved:
        return False
    if n.loads_t.p.empty:
        return False
    active = n.loads.index[n.loads["active"].astype(bool)]
    entered = n.get_switchable_as_dense("Load", "p_set")[active]
    solved = None
    for component, attr in _RESULTS:
        table = getattr(n, f"{component}_t")[attr].reindex(n.snapshots).fillna(0)
        here = (table != 0).any(axis=1).to_numpy()
        solved = here if solved is None else solved | here
    after = len(solved) - solved[::-1].argmax() if solved.any() else 0
    return bool((entered.fillna(0) != 0).any(axis=1).to_numpy()[after:].any())
