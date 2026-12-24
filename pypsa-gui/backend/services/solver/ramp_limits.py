"""The ramp limits of a solved plan: which stored plans had them on the wrong asset, and a check after the solve
(E1-54; ``label_order`` corrects the rows)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from services.solver import committable_ramp

#: The solve rule (`solve_rules`) that makes a plan from before E1-54 read out of date.
RULE, VERSION = "ramp_limit_on_its_own_asset", 1

#: A step above its limit by less than this share of the size, or by less than 1 kW, is the solver's rounding.
TOLERANCE, LEAST_MW = 1e-4, 1e-3

BROKEN = "ramp_limit_exceeded"

_LIMITS = ("ramp_limit_up", "ramp_limit_down")
_ALL = (*_LIMITS, "ramp_limit_start_up", "ramp_limit_shut_down")


def _active(g: pd.DataFrame) -> pd.Series:
    return g["active"].fillna(True).astype(bool)


def touches(n, cfg=None) -> bool:
    """Whether PyPSA's ramp rows could read another asset: one with a ramp limit beside one whose size the solve
    chooses, both generators or both links. On/off units have rows of their own (`committable_ramp`)."""
    for comp in committable_ramp.COMPONENTS:
        c = n.c[comp]
        g = c.static
        if g.empty:
            continue
        on_off = committable_ramp._flag(g["committable"])
        sized = committable_ramp._flag(g["p_nom_extendable"]) & ~on_off & _active(g)
        limited = committable_ramp._has(c, _ALL) & _active(g)
        limited[committable_ramp.units(n, comp)] = False
        if sized.any() and limited.any():
            return True
    return False


def steps_above(n) -> list[str]:
    """In words, for each asset whose output rises or falls by more than its ramp limit allows, its largest such
    step. The first hour of the study and of each period has no hour before it."""
    found = []
    for comp, attr in committable_ramp.COMPONENTS.items():
        c = n.c[comp]
        g, p = c.static, c.dynamic[attr]
        if g.empty or p.empty:
            continue
        limited = committable_ramp._has(c, _LIMITS) & _active(g)
        names = g.index[limited].intersection(p.columns)
        if names.empty:
            continue
        p = p[names].astype(float)
        by_period = isinstance(p.index, pd.MultiIndex)
        step = p.groupby(level=0).diff() if by_period else p.diff()
        sized = committable_ramp._flag(g.loc[names, "p_nom_extendable"])
        size = g.loc[names, "p_nom_opt"].where(sized, g.loc[names, "p_nom"])
        on_off = committable_ramp._flag(g.loc[names, "committable"])
        modules = committable_ramp._modules(g).loc[names]
        size = size.where(~on_off | (modules <= 0), modules).astype(float)
        for limits, sign in (
            (("ramp_limit_up", "ramp_limit_start_up"), 1.0),
            (("ramp_limit_down", "ramp_limit_shut_down"), -1.0),
        ):
            allowed = committable_ramp._own_values(c, limits[0], names) * size
            units = names[on_off]
            if len(units):
                allowed[units] = _of_on_off(c, units, limits, sign > 0, size)
            above = sign * step - allowed
            above = above.where(above > np.maximum(TOLERANCE * size, LEAST_MW))
            for name in names[above.notna().any()]:
                hour = above[name].idxmax()
                word = "rises" if sign > 0 else "falls"
                found.append(
                    f"{comp.lower()} “{name}” {word} by {abs(step.at[hour, name]):,.4g} MW in one step, "
                    f"and its ramp limit allows {allowed.at[hour, name]:,.4g} MW"
                )
    return found


def _of_on_off(c, units, limits, rises: bool, size) -> pd.DataFrame:
    """What the units that stay on may move, and those that start or stop, as `committable_ramp` writes it. Not known
    where a relaxed plan has a unit of free size partly on: its rows then hold only loosely."""
    status = c.dynamic["status"].reindex(columns=units).astype(float)
    started = c.dynamic["start_up"].reindex(columns=units).astype(float).fillna(0.0)
    moved = started if rises else started - status + status.shift(1)
    run, edge = (committable_ramp._own_values(c, attr, units) for attr in limits)
    allowed = (run * (status - started) + edge * moved) * size[units]
    whole = (status - status.round()).abs() <= 1e-5
    free = committable_ramp._sized(c.static).loc[units]
    return allowed.where(whole & whole.shift(1, fill_value=True) | ~free, np.inf)


def broken_is_a_failure(n, status: str, condition: str, phase) -> tuple[str, str]:
    """After a solve: a plan with a step above its ramp limit is no result, so the run fails and says where."""
    if status not in ("ok", "optimal"):
        return status, condition
    found = steps_above(n)
    if not found:
        return status, condition
    more = f", and {len(found) - 5} more" if len(found) > 5 else ""
    phase(
        f"The plan breaks a ramp limit: {'; '.join(found[:5])}{more}. There is no result."
    )
    return "error", BROKEN
