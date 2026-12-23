"""A unit that is not built yet was not running before the study (E1-38).

PyPSA's ``up_time_before`` is 1 by default: an on/off unit counts as running before the first hour. For a
candidate whose size the solve chooses in modules that means a module is on in the hour before, so one is
built, even where it is not worth it, and a minimum up time makes it run too. `not_running` takes the typed value out for
the solve and hands back what to restore. A plant with a size of its own (``p_nom``) keeps what the user typed.
"""

from __future__ import annotations

import pandas as pd

#: The rule's name and version among the solve rules (`solve_rules`).
RULE = "candidate_start"
VERSION = 1

_FRAMES = ("generators", "links")


def _running(df: pd.DataFrame) -> pd.Index:
    """The on/off candidates with nothing standing that count as running before the study."""
    needed = ("committable", "p_nom_extendable", "up_time_before")
    if df.empty or not set(needed) <= set(df.columns):
        return df.index[:0]
    flags = [df[c].fillna(False).astype(bool) for c in needed[:2]]
    nothing = ~(pd.to_numeric(df["p_nom"], errors="coerce") > 0)
    before = pd.to_numeric(df["up_time_before"], errors="coerce") > 0
    return df.index[flags[0] & flags[1] & nothing & before]


def not_running(n) -> list[tuple]:
    """Those candidates start from standstill. Returns the undo entries of `assumptions._run_undo_actions`."""
    undo = []
    for attr in _FRAMES:
        df = getattr(n, attr)
        idx = _running(df)
        if len(idx):
            undo.append(
                (
                    "col",
                    attr,
                    "up_time_before",
                    idx,
                    df.loc[idx, "up_time_before"].copy(),
                )
            )
            df.loc[idx, "up_time_before"] = 0
    return undo


def touches(n, cfg=None) -> bool:
    """Whether a stored plan can hold such a candidate as running."""
    return any(len(_running(getattr(n, attr))) for attr in _FRAMES)
