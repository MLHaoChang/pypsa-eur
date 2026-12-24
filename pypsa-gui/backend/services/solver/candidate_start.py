"""A unit that is not built yet was not running before the study (E1-38).

PyPSA's ``up_time_before`` is 1 by default: an on/off unit counts as running before the first hour. For a
candidate whose size the solve chooses in modules that means a module is on in the hour before, so one is
built, even where it is not worth it, and a minimum up time makes it run too. `not_running` takes the typed value out for
the solve and hands back what to restore. A plant with a size of its own (``p_nom``) keeps what the user typed.
Its stages, one unit for each period with limits, start from standstill too: `assumptions` calls this again after
it made them.
"""

from __future__ import annotations

import pandas as pd

#: The rule's name and version among the solve rules (`solve_rules`).
RULE = "candidate_start"
VERSION = 1

_FRAMES = {"generators": "Generator", "links": "Link"}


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


def _grown_in_stages(n) -> bool:
    """Whether an on/off unit that counts as running has limits per period: each stage is a unit of its own that
    only the solve holds (`apply_vintage_bounds`), with the unit's typed state."""
    bounds = (n.meta or {}).get("vintage_bounds")
    if not isinstance(bounds, dict) or not isinstance(n.snapshots, pd.MultiIndex):
        return False
    for attr, component in _FRAMES.items():
        df = getattr(n, attr)
        if not {"committable", "up_time_before"} <= set(df.columns):
            continue
        on_off = df["committable"].fillna(False).astype(bool)
        before = pd.to_numeric(df["up_time_before"], errors="coerce") > 0
        limited = [u for u, limits in (bounds.get(component) or {}).items() if limits]
        if df.index[on_off & before].isin(limited).any():
            return True
    return False


def touches(n, cfg=None) -> bool:
    """Whether a stored plan can hold such a candidate, or a stage of a unit, as running."""
    return _grown_in_stages(n) or any(len(_running(getattr(n, a))) for a in _FRAMES)
