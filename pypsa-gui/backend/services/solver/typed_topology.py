"""
What the user typed in the topology columns, kept through a solve (engine check E2-22).

PyPSA looks for the connected parts of the grid during a solve and writes its answer into three columns that the
user can type into: ``buses.sub_network`` (the label of the region clustering), ``buses.control`` and
``generators.control``. ``put_back`` returns what was typed and leaves the solver's answer beside it, in
``<column>_solved``.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pandas as pd

#: The columns the user can type into and a solve writes.
TYPED = {"buses": ("control", "sub_network"), "generators": ("control",)}
SOLVED = "_solved"


def typed_topology(n) -> dict:
    """``{table: its typed columns}``, copied before a solve."""
    out = {}
    for table, cols in TYPED.items():
        df = getattr(n, table)
        out[table] = df[[c for c in cols if c in df.columns]].copy()
    return out


def put_back(n, typed: dict, answer: dict | None = None) -> None:
    """
    Write ``typed`` back into ``n`` after a solve and keep the solver's answer beside it.

    ``answer`` is what the solver wrote, as ``typed_topology`` copies it, for a caller that has changed the columns
    since; else it is what they hold now. An empty one records nothing: a run that failed has no answer.

    With nothing changed and no ``SubNetwork`` the solve did not get as far as these columns, or they are back
    already. PyPSA adds no ``SubNetwork`` for a bus on its own, but it writes that bus's columns. The rows are
    removed: they point at the solver's values, and PyPSA builds them again when it needs them.
    """
    if n.sub_networks.empty and _as_typed(n, typed):
        return
    answer = typed_topology(n) if answer is None else answer
    for table, old in typed.items():
        df = getattr(n, table)
        rows = old.index.intersection(df.index)
        for col in old.columns:
            if table in answer:
                df[f"{col}{SOLVED}"] = answer[table][col]
            df.loc[rows, col] = old.loc[rows, col]
    n.remove("SubNetwork", list(n.sub_networks.index))


@contextmanager
def kept(n, answered: Callable[[], bool] = lambda: True) -> Iterator[dict]:
    """
    ``typed_topology`` of ``n``, put back when the block ends, however it ends.

    Enter it with the lock of ``n`` held: an edit that waits for that lock then comes after the write. The solver's
    answer is kept beside it only when the block ends without an error and ``answered()`` holds: a run that failed
    has no answer.
    """
    typed = typed_topology(n)
    whole = False
    try:
        yield typed
        whole = True
    finally:
        put_back(n, typed, None if whole and answered() else {})


def _as_typed(n, typed: dict) -> bool:
    for table, old in typed.items():
        df = getattr(n, table)
        rows = old.index.intersection(df.index)
        if not df.loc[rows, old.columns].equals(old.loc[rows]):
            return False
    return True


def bus_controls(n) -> pd.Series:
    """
    The control type of every bus: what is typed, or, while no bus is typed as the slack, what the last solve
    found.
    """
    typed = n.buses["control"].astype(str)
    if f"control{SOLVED}" not in n.buses.columns or typed.str.lower().eq("slack").any():
        return typed
    solved = n.buses[f"control{SOLVED}"].astype(str)
    return solved.where(solved.isin(("PQ", "PV", "Slack")), typed)
