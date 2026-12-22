"""How a unit starts each investment period (E1-09, E1-20).

**Upstream PyPSA gap, PyPSA 1.1.2.** The ramp, start-up, shut-down and minimum up and down time rows link
every snapshot to the one before it, also across two investment periods: the last hour of 2030 ramps into
the first hour of 2035, and a unit switched off then may not start. PyPSA's default ``up_time_before`` = 1
also says "running for exactly one hour", so a unit with a 24 h minimum up time must run the first 23 h.

One rule for every period, the first too, so a staged plan equals its periods solved alone:

- a unit whose start the user did not type (`_free`: PyPSA's defaults) has met its minimum times. Its first
  hour is free: no ramp row, no start and no stop booked, no hour forced.
- a typed start (``up_time_before``, ``down_time_before``, ``p_init``) holds at the start of each period,
  as PyPSA writes it for the first.

`wrap_lp` runs after PyPSA's rows and `committable_ramp`'s and edits those rows in place. A solve window
that starts inside a period (the rolling horizon, a binary check week) keeps the start it was given.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

RULE = "period_start"
VERSION = 1

_RAMP = (
    "ramp_limit_up",
    "ramp_limit_down",
    "ramp_limit_start_up",
    "ramp_limit_shut_down",
)
#: Rows that look back over hours; PyPSA writes them from the second snapshot on.
_WINDOWS = {"com-up-time": "min_up_time", "com-down-time": "min_down_time"}
#: Rows PyPSA writes from the second snapshot on.
_NOT_FIRST = (
    *_WINDOWS,
    "com-p-before",
    "com-p-current",
    "com-partly-start-up",
    "com-partly-shut-down",
)
_FORCED = (
    "com-status-min_up_time_must_stay_up",
    "com-status-min_down_time_must_stay_up",
)
_TRANSITION = ("com-transition-start-up", "com-transition-shut-down")


def _column(df, attr, default) -> pd.Series:
    if attr not in df.columns:
        return pd.Series(default, index=df.index, dtype=float)
    return pd.to_numeric(df[attr], errors="coerce").astype(float)


def _committable(df) -> pd.Series:
    if "committable" not in df.columns:
        return pd.Series(False, index=df.index)
    return df["committable"].fillna(False).astype(bool)


def _free(df) -> pd.Series:
    """Units on PyPSA's default start: nobody typed how they stand before the first hour."""
    up, down = _column(df, "up_time_before", 1.0), _column(df, "down_time_before", 0.0)
    return (up == 1.0) & (down == 0.0) & _column(df, "p_init", np.nan).isna()


def _ramped(comp) -> pd.Series:
    df = comp.static
    out = pd.Series(False, index=df.index)
    for attr in _RAMP:
        if attr in df.columns:
            out |= pd.to_numeric(df[attr], errors="coerce").notna()
        series = comp.dynamic.get(attr)
        if series is not None and len(series.columns):
            out |= df.index.isin(series.columns[series.notna().any()])
    return out


def _components(n):
    """The components with units that carry a state from hour to hour."""
    for comp in n.components:
        if "up_time_before" in comp.defaults.index and not comp.static.empty:
            units = _committable(comp.static) | _ramped(comp)
            if units.any():
                yield comp, comp.static.loc[units]


def touches(n, cfg=None) -> bool:
    """Whether this rule changes the LP of ``n`` (`solve_rules`)."""
    staged = (
        isinstance(n.snapshots, pd.MultiIndex) and len(n.snapshots.unique(level=0)) > 1
    )
    for _comp, df in _components(n):
        if staged:
            return True
        forced = (
            (_column(df, "min_up_time", 0.0) > 1)
            | (_column(df, "min_down_time", 0.0) > 1)
            | (_column(df, "shut_down_cost", 0.0) != 0)
        )
        if (_committable(df) & _free(df) & forced).any():
            return True
    return False


def _starts(n, sns) -> list[int]:
    """Positions in ``sns`` of each first snapshot of a period."""
    if not isinstance(sns, pd.MultiIndex):
        return [0] if sns[0] == n.snapshots[0] else []
    periods = sns.get_level_values(0)
    firsts = np.flatnonzero(np.r_[True, periods[1:] != periods[:-1]])
    every = n.snapshots
    return [
        int(i)
        for i in firsts
        if sns[i] == every[every.get_level_values(0) == periods[i]][0]
    ]


class _Labels:
    """Which variable, snapshot position and unit a label of this component stands for."""

    def __init__(self, m, name, sns):
        self.kinds, self.values = {}, {}
        for kind in ("p", "status", "start_up", "shut_down"):
            key = f"{name}-{kind}"
            if key in m.variables:
                labels = m.variables[key].labels.transpose("snapshot", "name")
                values = labels.values
                flat = values.ravel()
                order = np.argsort(flat, kind="stable")
                names = list(labels.coords["name"].values)
                self.kinds[kind] = (flat[order], order, values.shape[1], names)
                self.values[kind] = (values, {u: j for j, u in enumerate(names)})

    def at(self, kind, row, unit) -> int:
        values, column = self.values[kind]
        return int(values[row, column[unit]])

    def find(self, label):
        for kind, (flat, order, width, names) in self.kinds.items():
            at = np.searchsorted(flat, label)
            if at < len(flat) and flat[at] == label:
                row, col = divmod(int(order[at]), width)
                return kind, row, names[col]
        return None


def add_rows(n, sns) -> int:
    """Rewrite the linking rows at each period's start; returns the number of units reached."""
    starts = _starts(n, sns)
    if not starts:
        return 0
    reached = 0
    # PyPSA starts the network's first snapshot from the typed start, and any other from the hour before it.
    after = {s for s in starts if s > 0 or sns[0] != n.snapshots[0]}
    for comp, df in _components(n):
        reached += len(df)
        _component_rows(n, comp, df, sns, starts, after)
    return reached


def _component_rows(n, comp, df, sns, starts, after) -> None:
    m, name = n.model, comp.name
    committable, free = _committable(df), _free(df)
    up_before, down_before = (
        _column(df, "up_time_before", 1.0),
        _column(df, "down_time_before", 0.0),
    )
    initially_up = up_before > 0
    p_init = _column(df, "p_init", np.nan).where(initially_up, 0.0)
    # A plain unit has no status: a start typed as "off" says nothing about it.
    typed = pd.Series(
        np.where(committable, ~free, p_init.notna() & initially_up), index=df.index
    )
    family = re.compile(rf"^{re.escape(name)}-(com-.*|p-ramp_limit_.*)$")
    labels = _Labels(m, name, sns)
    for key in list(m.constraints):
        got = family.match(key)
        if not got or key.endswith(_FORCED):
            continue
        data = m.constraints[key].data
        if "snapshot" not in data["labels"].dims or "name" not in data["labels"].dims:
            continue
        kind = got.group(1)
        _edit(data, kind, sns, starts, after, labels, df, typed, initially_up, p_init)
    if not committable.any():
        return
    for key in _FORCED:
        full = f"{name}-{key}"
        if full in m.constraints and starts[0] == 0:
            data = m.constraints[full].data
            own = df.index if 0 in after else df.index[~typed]
            data["labels"] = data["labels"].where(
                ~data["labels"].coords["name"].isin(own), -1
            )
    _forced_starts(
        n, comp, df, sns, starts, after, typed & committable, up_before, down_before
    )


def _edit(
    data, kind, sns, starts, after, labels, df, typed, initially_up, p_init
) -> None:
    rows = data["labels"].transpose("snapshot", "name")
    names = list(rows.coords["name"].values)
    position = {s: i for i, s in enumerate(rows.indexes["snapshot"])}
    keep = rows.values.copy()
    terms = data["vars"].transpose("snapshot", "name", "_term")
    coeffs = data["coeffs"].transpose("snapshot", "name", "_term")
    var, coeff = terms.values.copy(), coeffs.values.copy()
    rhs_rows = data["rhs"].transpose("snapshot", "name")
    rhs = rhs_rows.values.astype(float).copy()
    links = kind in _TRANSITION or "ramp_limit" in kind
    for start in starts:
        at = position.get(sns[start])
        if at is not None and (links or kind in _NOT_FIRST):
            for j, unit in enumerate(names):
                if unit not in typed.index:
                    continue
                if not typed[unit] or kind in _NOT_FIRST:
                    keep[at, j] = -1
                elif start in after:
                    own = start
                    if start == 0:
                        # The row holds the hour before as numbers: write it from the next hour's row.
                        own = 1
                        nxt = position.get(sns[1]) if len(sns) > 1 else None
                        if nxt is None or keep[nxt, j] < 0:
                            keep[at, j] = -1
                            continue
                        var[at, j], coeff[at, j], rhs[at, j] = (
                            var[nxt, j],
                            coeff[nxt, j],
                            rhs[nxt, j],
                        )
                    if not _from_typed_start(
                        var[at, j],
                        coeff[at, j],
                        rhs,
                        (at, j),
                        labels,
                        start,
                        own,
                        unit,
                        float(initially_up[unit]),
                        p_init[unit],
                    ):
                        keep[at, j] = -1
        if kind in _WINDOWS and start > 0:
            for j, unit in enumerate(names):
                if unit not in typed.index:
                    continue
                span = int(_column(df, _WINDOWS[kind], 0.0)[unit])
                for t in range(start + 1, min(start + span, len(sns))):
                    row = position.get(sns[t])
                    if row is None:
                        continue
                    for k, label in enumerate(var[row, j]):
                        found = labels.find(label) if label >= 0 else None
                        if found and found[1] < start:
                            var[row, j, k], coeff[row, j, k] = -1, np.nan
    data["labels"] = rows.copy(data=keep)
    data["vars"] = terms.copy(data=var)
    data["coeffs"] = coeffs.copy(data=coeff)
    data["rhs"] = rhs_rows.copy(data=rhs)


def _from_typed_start(var, coeff, rhs, cell, labels, start, own, unit, up, p0) -> bool:
    """The typed start in place of the hour before ``own``, as PyPSA writes its first snapshot; False when
    PyPSA writes no such row (a running unit with no output typed)."""
    for k, label in enumerate(var):
        found = labels.find(label) if label >= 0 else None
        if not found:
            continue
        kind, row, _unit = found
        if row >= own:
            var[k] = labels.at(kind, row - own + start, unit)
            continue
        value = {"status": up, "p": p0}.get(kind, 0.0)
        if not np.isfinite(value):
            return False
        rhs[cell] -= coeff[k] * value
        var[k], coeff[k] = -1, np.nan
    return True


def _forced_starts(
    n, comp, df, sns, starts, after, typed, up_before, down_before
) -> None:
    """The hours a typed start still has to stay up or down, in each later period."""
    m, name = n.model, comp.name
    if not typed.any() or f"{name}-status" not in m.variables:
        return
    status = m.variables[f"{name}-status"]
    active = comp.da.active
    lengths = np.diff([*starts, len(sns)])
    for word, value, before, attr in (
        ("up", 1, up_before, "min_up_time"),
        ("down", 0, down_before, "min_down_time"),
    ):
        left = (
            (_column(df, attr, 0.0) - before)
            .clip(lower=0)
            .where(typed & (before > 0), 0.0)
        )
        for unit in df.index[left > 0]:
            hours = [
                t
                for start, length in zip(starts, lengths)
                if start in after
                for t in range(start, start + min(int(left[unit]), int(length)))
            ]
            on = active.sel(name=unit, snapshot=sns[hours]) if hours else None
            hours = [t for t, a in zip(hours, on.values) if a] if hours else []
            if hours:
                m.add_constraints(
                    status.sel(name=unit).sel(snapshot=sns[hours]),
                    "=",
                    value,
                    name=f"{name}-{unit}-period-start-stays-{word}",
                )


def wrap_lp(network, user_fn, log_queue=None):
    """Chain `add_rows` after ``user_fn``; ``user_fn`` unchanged when the rule changes nothing."""
    if not touches(network):
        return user_fn

    def period_start_fn(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        k = add_rows(n, snapshots)
        if k and log_queue is not None:
            try:
                log_queue.put(
                    f"[UC] {k} unit(s) start each period on their own, not from the period before"
                )
            except Exception:  # noqa: BLE001 - a log is never a reason to fail differently
                pass

    return period_start_fn
