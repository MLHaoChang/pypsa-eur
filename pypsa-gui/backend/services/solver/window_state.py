"""
The state of the on/off units at the start of a later window (E1-36).

A solve in windows, or period by period, starts each window from the hour before it. PyPSA 1.1.2 takes that state from
the hours a unit has been on, limited to its minimum up time (``optimization/constraints.py``). With a minimum of 0, the
default, every unit then reads as off: its start is paid again in every window, and a stop in the first hour is not
booked, so the minimum down time after it is not kept. The same holds for a plant of several modules, of which PyPSA
reads one, and for a status that the solver left at 0.9999999.

`hold` gives PyPSA's rows for the first hour the state of the hour before, and writes the rows of the minimum times with
the starts and stops of the hours before the window in them.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from xarray import DataArray


#: The solve rule (`solve_rules`) that makes a plan from before E1-36 read out of date.
RULE, VERSION = "state_over_windows", 1


def touches(n, cfg=None) -> bool:
    """Whether a stored plan was solved in windows or period by period with an on/off unit whose starts, stops or
    minimum times count, or which has a ramp limit: with whole units and in a relaxed plan. Or whether the check of
    its process units (`process_uc.binary_check`) solved later hours with such a unit."""
    from services.solver import always_on, committable_ramp
    from services.solver.assumptions import dispatched_strategy

    if cfg is None:
        return False
    # A solve with outages asked for still runs in windows when the grid has no branch to take out.
    if dispatched_strategy(
        cfg, sclopf=False
    ) == "full" and not always_on._checked_later(n, cfg):
        return False
    counts = ["start_up_cost", "shut_down_cost", "min_up_time", "min_down_time"]
    for comp in ("Generator", "Link"):
        g = n.c[comp].static
        if g.empty or "committable" not in g.columns:
            continue
        if (g.loc[_flag(g["committable"]), counts].fillna(0) > 0).any(axis=None):
            return True
        if len(committable_ramp.units(n, comp)):
            return True
    return False


def _flag(s: pd.Series) -> pd.Series:
    return s.fillna(False).astype(bool)


def is_later(n, sns) -> bool:
    return sns[0] != n.snapshots[0]


def modules_of(g: pd.DataFrame) -> pd.Series:
    """The module size per unit, 0 without one."""
    if "p_nom_mod" not in g.columns:
        return pd.Series(0.0, index=g.index)
    return pd.to_numeric(g["p_nom_mod"], errors="coerce").fillna(0.0)


#: A state this close to a whole number is one: what the solver leaves of it.
NEAR = 1e-6


def on_and_output(n, c, attr, names, hours: slice):
    """The units on (modules for a plant with modules) and the output ``attr`` in these hours. A relaxed plan holds
    parts of units, and its next window goes on from them. Where the solve that starts now takes whole units, as the
    check of a relaxed plan does (`process_uc._start_from_plan`), a unit below its minimum load counts as off, and it
    then starts from no output."""
    g, module = c.static.loc[names], modules_of(c.static.loc[names])
    p = c.dynamic[attr].iloc[hours].reindex(columns=names).fillna(0.0)
    status = c.dynamic["status"]
    if status.empty:
        said = pd.DataFrame(np.nan, index=p.index, columns=names)
    else:
        said = status.iloc[hours].reindex(columns=names)
    part = said.where((said - said.round()).abs() > NEAR, said.round()).clip(lower=0.0)
    said = said.round()
    least = c.da.p_min_pu.isel(snapshot=hours).sel(name=names)
    least = least.transpose("snapshot", "name").to_numpy() * g["p_nom"].to_numpy()
    size = g["p_nom"].to_numpy()
    whole = (p >= np.maximum(least * (1 - 1e-6), 1e-6 * size)) | (
        (least <= 0) & (said >= 1)
    )
    count = np.maximum(said.fillna(0.0), np.ceil(p / module.where(module > 0) - 1e-6))
    on = whole.astype(float)
    on.loc[:, (module > 0).to_numpy()] = count.loc[:, (module > 0).to_numpy()]
    if getattr(n, "_linearized_uc", False):
        known = part.notna()
        return part.where(known, on), p.where(known | (on > 0), 0.0)
    return on, p.where(on > 0, 0.0)


def whole_before(n, c, attr, names, i: int) -> None:
    """Write the state of these units before hour ``i`` as whole units. The check of a relaxed plan solves a week twice,
    relaxed and with whole units, and compares the two: both start from the same
    state. That state is assumed, not planned: a unit that the plan has partly on counts as on or off here, by its output.
    Without it the difference would hold a part of a start, and not only the cost of the on/off decision.

    Read hour by hour, a unit near its minimum load would start and stop within its own minimum times, and no whole unit
    could go on from there. So only the last start or stop of each module counts: before it, the module stood or ran."""
    if i == 0 or names.empty:
        return
    g = c.static.loc[names]
    module = modules_of(g)
    size = module.where(module > 0, g["p_nom"])
    number = (g["p_nom"] / size).round().fillna(1.0)
    relaxed, n._linearized_uc = getattr(n, "_linearized_uc", False), False
    try:
        state = modules_before(n, c, attr, names, i - 1, number)
        last = on_and_output(n, c, attr, names, slice(i - 1, i))[1].iloc[0]
    finally:
        n._linearized_uc = relaxed
    status, before = c.dynamic["status"], n.snapshots[:i]
    status = status.reindex(index=n.snapshots, columns=status.columns.union(names))
    status, output = status.astype(float), c.dynamic[attr].copy()
    ago = np.arange(i)[::-1, None]  # 0 for the last hour
    for u in names:
        on = (state[u].on == (state[u].hours > ago)).sum(axis=1)
        status.loc[before, u], output.loc[before, u] = on, on * size[u]
    output.loc[before[-1], names] = last
    c.dynamic["status"], c.dynamic[attr] = status, output


#: The hours of a module that has not moved as far back as anyone looks.
LONG = 10**9


@dataclass
class Carried:
    """Each module of a plant the hour before a window: whether it runs, its output (None if only the plant's is
    known) and for how many hours it has run or stood. Those that run come first, then those that must stay off."""

    on: np.ndarray
    p: np.ndarray | None
    hours: np.ndarray
    held: int  # how many must stay off

    @classmethod
    def of(cls, on, p, hours, down: int) -> Carried:
        off = ~on & (hours < down)
        order = np.lexsort((-hours, ~off, ~on))
        return cls(
            on[order], None if p is None else p[order], hours[order], int(off.sum())
        )

    def modules(self, number: int) -> tuple[np.ndarray, np.ndarray | None, np.ndarray]:
        """The same for ``number`` modules: more have stood for long, and only such are left out."""
        more = max(number - len(self.on), 0)
        return tuple(
            None if x is None else np.append(x, np.full(more, new, x.dtype))[:number]
            for x, new in ((self.on, False), (self.p, 0.0), (self.hours, LONG))
        )


def modules_before(
    n, c, attr, names, i: int, number: pd.Series | None = None
) -> dict[str, Carried]:
    """The modules of these plants after hour ``i``, from the number of them on: the one that ran longest stops, the
    one that stood longest starts, as in `module_stages._by_module`. Without their ``number``, any that starts may be one
    that stood for long."""
    g = c.static.loc[names]
    down = pd.to_numeric(g["min_down_time"]).fillna(0).astype(int)
    back = max(int(g[["min_up_time", "min_down_time"]].max(axis=None)), 1)
    now = on_and_output(n, c, attr, names, slice(i, i + 1))[0].iloc[0]
    starts, stops = _moves(n, c, attr, names, i, back)
    found = {}
    for u in names:
        ran = int(now[u] - starts[u].sum() + stops[u].sum())
        most = max(ran, 0) + int(starts[u].sum())
        on = np.arange(most if number is None else int(number[u])) < ran
        hours = np.full(len(on), LONG)
        for t in range(back):
            up, off = int(starts[u][t]), int(stops[u][t])
            order = np.argsort(-hours, kind="stable")
            begin, end = order[~on[order]][:up], order[on[order]][:off]
            on[begin], on[end] = True, False
            hours[begin] = hours[end] = 0
            hours = np.minimum(hours + 1, LONG)
        found[u] = Carried.of(on, None, hours, down[u])
    return found


def before_study(c, names) -> pd.DataFrame:
    """``up_time_before`` and ``down_time_before`` of these units: 0 for one that is not in service in the first hour.
    PyPSA's default says that each unit ran in the hour before the study, and one built later never did."""
    there = c.da.active.isel(snapshot=0).sel(name=names).to_numpy()
    times = c.static.loc[names, ["up_time_before", "down_time_before"]]
    return times.fillna(0).astype(int).mul(there, axis=0)


def _moves(n, c, attr, names, i: int, back: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The starts and the stops in the ``back`` hours up to hour ``i``, the last one last, those before the study
    from ``up_time_before`` and ``down_time_before``."""
    g = c.static.loc[names]
    have = min(back, i + 1)
    on = on_and_output(n, c, attr, names, slice(max(i - have, 0), i + 1))[0]
    on = on.reset_index(drop=True)
    ran, stood = before_study(c, names).to_numpy().T
    if i - have < 0:
        first = pd.DataFrame([(ran > 0).astype(float)], columns=names)
        on = pd.concat([first, on], ignore_index=True)
    step = on.diff().iloc[1:].to_numpy()
    full = np.zeros((back, len(names)))
    full[back - have :] = step
    starts, stops = np.clip(full, 0.0, None), np.clip(-full, 0.0, None)
    for u in range(len(names)):  # the last move before the study
        up = ran[u] > 0
        ago = have + (ran[u] if up else stood[u])
        if have < ago <= back:
            (starts if up else stops)[back - ago, u] += 1.0
    return pd.DataFrame(starts, columns=names), pd.DataFrame(stops, columns=names)


#: PyPSA's rows of the minimum times, and those `module_units.correct_plant_rows` writes in their place.
_TIMES = (
    "com-up-time",
    "com-down-time",
    "com-status-min_up_time_must_stay_up",
    "com-status-min_down_time_must_stay_up",
    "com-modules-stay-up",
    "com-modules-down-time-",
)


def hold(n, sns, comp: str, attr: str) -> None:
    m, c = n.model, n.c[comp]
    if f"{comp}-status" not in m.variables or not is_later(n, sns):
        return
    status, start_up, shut_down = (
        m[f"{comp}-{k}"] for k in ("status", "start_up", "shut_down")
    )
    names = m.variables[f"{comp}-status"].indexes["name"]
    i = n.snapshots.get_loc(sns[0]) - 1
    before = on_and_output(n, c, attr, names, slice(i, i + 1))[0].iloc[0]
    at = {"snapshot": 0}
    for key, sign in (("start-up", -1.0), ("shut-down", 1.0)):
        rhs = m.constraints[f"{comp}-com-transition-{key}"].data["rhs"]
        first = rhs.isel(at)
        value = DataArray((sign * before).to_numpy(), coords=[names])
        rhs[at] = value.sel(name=first.indexes["name"]).to_numpy()

    for key in [k for k in m.constraints if k.startswith(f"{comp}-com-")]:
        if key.removeprefix(f"{comp}-").startswith(_TIMES):
            m.remove_constraints(key)
    g = c.static.loc[names]
    active = c.da.active.sel(snapshot=sns, name=names)
    module = modules_of(g)
    sized = _flag(g["p_nom_extendable"]) & (module > 0)
    number = (g["p_nom"] / module.where(module > 0, np.nan)).round().fillna(1.0)
    for word, moved in (("up", start_up), ("down", shut_down)):
        steps = pd.to_numeric(g[f"min_{word}_time"]).fillna(0).astype(int)
        units = names[steps > 0]
        if units.empty:
            continue
        back = int(steps.max())
        past = _moves(n, c, attr, units, i, back)[word == "down"].to_numpy()
        for k, u in enumerate(units):
            # Hour t still counts the moves since t − steps + 1; before the window that leaves fewer each hour.
            late = np.zeros(len(sns))
            for t in range(min(steps[u] - 1, len(sns))):
                late[t] = past[back - (steps[u] - 1 - t) :, k].sum()
            late = DataArray(late, coords=[sns])
            row = (1 * moved.sel(name=u)).rolling(snapshot=steps[u]).sum()
            if word == "up":
                row, most = row - status.sel(name=u), -late
            elif sized[u]:
                row = row + status.sel(name=u) - m[f"{comp}-n_mod"].sel(name=u)
                most = -late
            else:
                row, most = row + status.sel(name=u), number[u] - late
            m.add_constraints(
                row <= most,
                name=f"{comp}-com-{word}-time-in-window-{u}",
                mask=active.sel(name=u),
            )
