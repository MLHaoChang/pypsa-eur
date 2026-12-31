"""An always-on asset counts as running in the hour before a window or a stage (E1-57).

PyPSA 1.1.2 keeps the on/off state of a kind (generator or link) in one table. As soon as one unit of the kind is
switched on and off, it stores 0 there for the assets that are always on too. The ramp rows of the next window, or of
the next period solved on its own, read that 0 as "was off": the first hour gets the row of a start. With a limit
downwards the row even asks for a rise, and the window has no plan.

While PyPSA writes the rows, the state of these assets is unset here, which it reads as running. So zeros left by an
earlier window, stage or run do not count. The stored table stays as it was, and an on/off unit keeps its state.
"""

from __future__ import annotations

import contextlib
import functools

import numpy as np
import pandas as pd
from pypsa.optimization import optimize

#: The solve rule (`solve_rules`) that makes a plan solved before the correction read out of date.
RULE, VERSION = "always_on_before_a_window", 1

_LIMITS = (
    "ramp_limit_up",
    "ramp_limit_down",
    "ramp_limit_start_up",
    "ramp_limit_shut_down",
)


def install() -> None:
    """Once per process, for every solve of it."""
    plain = optimize.define_ramp_limit_constraints
    if getattr(plain, RULE, False):
        return

    @functools.wraps(plain)
    def define_ramp_limit_constraints(n, sns, component, attr):
        with _unset(n.c[component]):
            return plain(n, sns, component, attr)

    setattr(define_ramp_limit_constraints, RULE, True)
    optimize.define_ramp_limit_constraints = define_ramp_limit_constraints


@contextlib.contextmanager
def _unset(c):
    stored = c.dynamic.get("status")
    if stored is None or stored.empty:
        yield  # no unit of the kind is switched on and off: PyPSA takes all as running
        return
    always_on = stored.columns.intersection(c.static.index[~_flag(c, "committable")])
    c.dynamic["status"] = stored.assign(**{name: np.nan for name in always_on})
    try:
        yield
    finally:
        c.dynamic["status"] = stored


def _flag(c, name: str) -> pd.Series:
    g = c.static
    if name not in g:
        return pd.Series(False, g.index)
    return g[name].fillna(False).astype(bool)


def touches(n, cfg=None) -> bool:
    """Whether a stored result can hold such a row: the plan solved in windows or period by period, or the check of
    the process units after it (`process_uc.binary_check`) solved on later hours, with an always-on asset that has a
    ramp limit and an on/off unit of the same kind."""
    get = cfg.get if isinstance(cfg, dict) else lambda key: getattr(cfg, key, None)
    in_parts = get("solve_strategy") in ("rolling", "myopic")
    if not in_parts and not _checked_later(n, cfg):
        return False
    return any(_beside_an_on_off_unit(n.c[kind]) for kind in ("Generator", "Link"))


def _checked_later(n, cfg) -> bool:
    """Whether the check after a relaxed plan solves a week that does not begin with the study: a later period, or
    the weeks it samples from a year."""
    from services.solver import process_uc

    if process_uc.planning_uc_mode(n, cfg) not in ("linearised", "plain"):
        return False
    several = isinstance(n.snapshots, pd.MultiIndex)
    for period in n.investment_periods if several else [None]:
        for _first, hours in process_uc._windows(n, period):
            if len(hours) and hours[0] != n.snapshots[0]:
                return True
    return False


def _beside_an_on_off_unit(c) -> bool:
    g = c.static
    active = g["active"].fillna(True).astype(bool)
    on_off = _flag(c, "committable")
    if not (on_off & active).any():
        return False
    limited = g[[x for x in _LIMITS if x in g]].notna().any(axis=1)
    for limit in _LIMITS[:2]:
        by_hour = c.dynamic[limit]
        limited |= g.index.isin(by_hour.columns[by_hour.notna().any()])
    return bool((limited & active & ~on_off).any())
