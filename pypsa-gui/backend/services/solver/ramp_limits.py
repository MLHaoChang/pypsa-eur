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
_ALL = (*_LIMITS, "ramp_limit_start_up", "ramp_limit_shut_down")  # up, down, up, down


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
    step. The first hour of the study and of each period has no hour before it. Read as the solve ran, with the
    units it switched on and off marked as such."""
    found = []
    for comp, attr in committable_ramp.COMPONENTS.items():
        c = n.c[comp]
        g, p = c.static, c.dynamic[attr]
        if g.empty or p.empty:
            continue
        on_off = committable_ramp._flag(g["committable"]) & _active(g)
        limited = committable_ramp._has(c, _LIMITS) & _active(g)
        limited |= committable_ramp._has(c, _ALL) & on_off
        names = g.index[limited].intersection(p.columns)
        if names.empty:
            continue
        p = p[names].astype(float)
        by_period = isinstance(p.index, pd.MultiIndex)
        step = p.groupby(level=0).diff() if by_period else p.diff()
        sized = committable_ramp._flag(g.loc[names, "p_nom_extendable"])
        size = g.loc[names, "p_nom_opt"].where(sized, g.loc[names, "p_nom"])
        modules = committable_ramp._modules(g).loc[names]
        whole = ~on_off.loc[names] | (modules <= 0)
        size = size.where(whole, modules).astype(float)
        for limits, sign in ((_LIMITS[:1], 1.0), (_LIMITS[1:], -1.0)):
            allowed = _of_plain(c, limits[0], names) * size
            units = names[on_off.loc[names]]
            if len(units):
                allowed[units] = _of_on_off(n, comp, units, sign > 0, size)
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


def _of_plain(c, attr: str, names) -> pd.DataFrame:
    """The share of its size an asset that is always on may move, without end where no limit is set."""
    values = c.da[attr].sel(snapshot=c.snapshots, name=names)
    values = values.transpose("snapshot", "name").to_numpy()
    return pd.DataFrame(values, c.snapshots, names, dtype=float).fillna(np.inf)


def _of_on_off(n, comp: str, units, rises: bool, size) -> pd.DataFrame:
    """What the units that stay on may move, and those that start or stop, by the limits their rows read
    (`committable_ramp.asked`). Not known where a relaxed plan has a unit of free size partly on: its rows then hold
    only loosely."""
    c = n.c[comp]
    sns = c.snapshots
    # A ramp per minute counts where `committable_ramp` writes the rows. PyPSA reads the table for the others.
    ours = units.intersection(committable_ramp.units(n, comp), sort=False)
    others = units.difference(ours, sort=False)
    limits = committable_ramp.asked(n, comp, ours, sns, say=False)
    up, down, start, shut, no_up, no_down = limits
    run, edge = (
        pd.DataFrame(index=sns, columns=units, dtype=float),
        pd.Series(index=units, dtype=float),
    )
    no_row = pd.DataFrame(False, sns, units)
    hourly, at_edge, none = (up, start, no_up) if rises else (down, shut, no_down)
    run[ours] = hourly.transpose("snapshot", "name").to_numpy()
    edge[ours] = at_edge.to_numpy()
    no_row[ours] = none.transpose("snapshot", "name").to_numpy()
    if len(others):
        ends = _ALL[0::2] if rises else _ALL[1::2]
        table = c.static.loc[others, ends[1]].astype(float)
        asked = _of_plain(c, ends[0], others)
        run[others] = asked.where(asked < np.inf, 1.0)
        edge[others] = table.fillna(1.0)
        no_row[others] = (asked == np.inf) & table.isna()

    g = c.static.loc[units]
    on = c.dynamic["status"].reindex(columns=units).astype(float)
    before = on.shift(1)
    # The solver's own count of starts is free in the first hour of a window, and where starting costs nothing:
    # so the most that any count allows which these states permit.
    count = g["p_nom_opt"].where(
        committable_ramp._flag(g["p_nom_extendable"]), g["p_nom"]
    )
    count = (count / size[units]).round().where(size[units] > 0, 1.0)
    least = (on - before).clip(lower=0.0)
    most = np.maximum(np.minimum(on, count - before), least)

    def by(started):
        moved = started if rises else started - on + before
        return (run * (on - started) + edge * moved) * size[units]

    allowed = np.maximum(by(least), by(most)).mask(no_row, np.inf)
    whole = (on - on.round()).abs() <= 1e-5
    free = units[committable_ramp._sized(g)]
    known = whole[free] & whole[free].shift(1, fill_value=True)
    allowed[free] = allowed[free].where(known, np.inf)
    return allowed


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
