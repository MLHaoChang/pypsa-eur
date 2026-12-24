"""
Ramp rows of committable modular generators (DC study chain 42; the repro of issue 53,
`.scratch/dc-template-study-chain/issues/53-ccgt-ramp-row-for-committable-units.md`).

**Upstream PyPSA gap, PyPSA 1.1.2 (for an upstream report).** ``define_ramp_limit_constraints``
(``pypsa/optimization/constraints.py``) builds one ramp row per generator. When the component also holds a plain
extendable generator, a committable unit's row loses its status terms and takes another generator's ``p_nom``
(the right-hand side is built over the whole index, then the extendable units' ``p_nom`` variable is added on a
subset and linopy aligns it by position). A 20 MW committable gas turbine next to 4 MW of PV and an
extendable backup gets ``p_t − p_{t−1} ≤ 4.0``: it can never reach its minimum load.

This module touches only a generator that is committable, extendable and modular (``p_nom_mod`` > 0, where
PyPSA's status counts the modules on) with a ramp limit set (`units`). It masks PyPSA's ramp cells of that
unit and writes PyPSA's committable formula for it with the module size ``P``:

    up:   p_t − p_{t−1} ≤ RU_t · P · s_{t−1} + RSU · P · (s_t − s_{t−1})
    down: p_t − p_{t−1} ≥ −RD_t · P · s_t − RSD · P · (s_{t−1} − s_t)

An unset limit is 1 (PyPSA's ``fillna(1.0)``); a row is left out where both its limits are unset or the unit
is inactive. The first snapshot uses ``up_time_before`` and ``p_init`` as PyPSA does, or the previous
snapshot's dispatch and status in a rolling horizon. A unit that states its ramp per minute and its start-up
time (`RATE`, `START_H`, set by a template) has RU = RD and RSU derived here from the network's own snapshot
length (`limits`), so a resampled network keeps them right. Every other generator keeps PyPSA's rows.
If PyPSA's rows for a covered unit are not where this module expects them (an upgrade renamed or fixed
them), the solve stops with `RampRowsMissing` rather than mask nothing and add a second set of rows.

Chained in every solve path by ``solver_service.build_lp_chain`` (`wrap_lp`).
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd
from xarray import DataArray

logger = logging.getLogger(__name__)

UP, DOWN = "Generator-p-ramp_limit_up", "Generator-p-ramp_limit_down"
#: The rows this module writes, in place of PyPSA's cells for the same units.
OWN_UP, OWN_DOWN = f"{UP}-committable", f"{DOWN}-committable"
_UP_LIMITS, _DOWN_LIMITS = (
    ("ramp_limit_up", "ramp_limit_start_up"),
    ("ramp_limit_down", "ramp_limit_shut_down"),
)
#: Optional generator columns: the ramp in p.u. of the module per minute and the start-up time in hours.
RATE, START_H = "eh_ramp_pu_per_min", "eh_start_time_h"
#: The warning a clamped start-up ramp logs (`limits`).
START_CLAMPED = "ramp_start_up_clamped"


class RampRowsMissing(RuntimeError):
    """PyPSA built no ramp row for a unit this module would replace (`add_rows`)."""


class ScenariosNotCovered(RuntimeError):
    """A covered unit on a network with scenarios: PyPSA's wrong rows would stand, so the solve stops."""


def _flag(s: pd.Series) -> pd.Series:
    return s.fillna(False).astype(bool)


def _has(n, attrs) -> pd.Series:
    """Per generator: is any of ``attrs`` set, statically or in some snapshot?"""
    g = n.generators
    has = pd.Series(False, index=g.index)
    for attr in attrs:
        if attr in g.columns:
            has |= pd.to_numeric(g[attr], errors="coerce").notna()
        dyn = n.generators_t.get(attr)
        if dyn is not None and not dyn.empty:
            has |= g.index.isin(dyn.columns[dyn.notna().any()])
    return has


def units(n) -> pd.Index:
    """The committable, extendable, modular generators with a ramp limit set: the ones this module covers. Not
    one that is switched off: it has no rows (`inactive_parts`)."""
    g = n.generators
    if g.empty or "committable" not in g.columns:
        return pd.Index([], name="name")
    mod = pd.to_numeric(g.get("p_nom_mod", 0.0), errors="coerce").fillna(0.0) > 0
    covered = _flag(g["committable"]) & _flag(g["p_nom_extendable"]) & mod
    limited = _has(n, _UP_LIMITS) | _has(n, _DOWN_LIMITS)
    return g.index[covered & limited].difference(n.c.generators.inactive_assets)


def snapshot_hours(n) -> float:
    """The network's snapshot length in hours, from the snapshot index as the island rows read it."""
    from services.adequacy.site_peak import _snapshot_hours

    return _snapshot_hours(n)


def limits(
    rate_pu_per_min: float, start_h: float, p_min_pu: float, hours: float
) -> tuple[float, float]:
    """``(RU = RD, RSU)`` per snapshot of ``hours``: the ramp over the snapshot's minutes, capped at 1, and
    the share of the start snapshot at output once the start-up is done (1 − start time / snapshot). RSU
    is floored at the minimum stable load (a start must reach it), with a `START_CLAMPED` warning."""
    ramp = min(1.0, rate_pu_per_min * 60.0 * hours)
    start = 1.0 - start_h / hours
    if start < p_min_pu:
        logger.warning(
            "%s: start-up time %.4g h over a %.4g h snapshot gives %.4g < minimum load %.4g; "
            "clamped to the minimum load",
            START_CLAMPED,
            start_h,
            hours,
            start,
            p_min_pu,
        )
        start = p_min_pu
    return ramp, start


def _check_rows(m, names: pd.Index, n) -> None:
    """G1 (GK A on DC 42): PyPSA's rows exist for every covered unit in every direction it limits."""
    for key, has in ((UP, _has(n, _UP_LIMITS)), (DOWN, _has(n, _DOWN_LIMITS))):
        want = [u for u in names if has[u]]
        if not want:
            continue
        if key not in m.constraints:
            raise RampRowsMissing(
                f"PyPSA built no '{key}' rows (PyPSA 1.1.2 does); the ramp rows of "
                f"{want} cannot be replaced. See services/solver/committable_ramp.py"
            )
        labels = m.constraints[key].data["labels"]
        coords = set(labels.coords["name"].values)
        missing = [
            u
            for u in want
            if u not in coords or not bool((labels.sel(name=u) >= 0).any())
        ]
        if missing:
            raise RampRowsMissing(
                f"'{key}' has no row for {missing}; PyPSA 1.1.2 builds one. See "
                "services/solver/committable_ramp.py"
            )


def add_rows(n, sns) -> int:
    """Mask PyPSA's ramp cells of `units` and add this module's rows; returns the number of units covered."""
    names = units(n)
    if names.empty:
        return 0
    m = n.model
    _check_rows(m, names, n)
    for key in (UP, DOWN):
        if key in m.constraints:
            data = m.constraints[key].data
            data["labels"] = data["labels"].where(
                ~data["labels"].coords["name"].isin(names), -1
            )

    c = n.c["Generator"]
    g = n.generators.loc[names]
    sel = {"name": names}
    up = c.da.ramp_limit_up.sel(snapshot=sns, **sel)
    down = c.da.ramp_limit_down.sel(snapshot=sns, **sel)
    start = c.da.ramp_limit_start_up.sel(**sel)
    shut = c.da.ramp_limit_shut_down.sel(**sel)
    active = c.da.active.sel(snapshot=sns, **sel)
    no_up, no_down = up.isnull() & start.isnull(), down.isnull() & shut.isnull()
    up, down, start, shut = (x.fillna(1.0) for x in (up, down, start, shut))
    if RATE in g.columns and START_H in g.columns:
        hours = snapshot_hours(n)
        for u in names:
            rate, t0 = g.at[u, RATE], g.at[u, START_H]
            if pd.notna(rate) and pd.notna(t0):
                ru, rsu = limits(
                    float(rate), float(t0), float(g.at[u, "p_min_pu"]), hours
                )
                up.loc[{"name": u}] = ru
                down.loc[{"name": u}] = ru
                start.loc[{"name": u}] = rsu
                no_up.loc[{"name": u}] = False
                no_down.loc[{"name": u}] = False

    size = DataArray(g["p_nom_mod"].astype(float).values, coords=[names])
    first = DataArray([1] + [0] * (len(sns) - 1), coords=[sns])
    if sns[0] != n.snapshots[0] and not n.generators_t.p.empty:
        i = n.snapshots.get_loc(sns[0]) - 1
        p_init = DataArray(
            n.generators_t.p.iloc[i].reindex(names).fillna(0.0).values, coords=[names]
        )
        status = n.generators_t.status
        s0 = (
            status.iloc[i].reindex(names)
            if not status.empty
            else pd.Series(np.nan, index=names)
        )
        s_init = DataArray(s0.fillna(1.0).astype(float).values, coords=[names])
    else:
        initially_up = c.da.up_time_before.sel(**sel) > 0
        p_init = c.da.p_init.sel(**sel).where(initially_up, 0)
        s_init = initially_up.astype(float)
        active = active.copy()
        active[{"snapshot": 0}] = active.isel(snapshot=0) & p_init.notnull()
        p_init = p_init.fillna(0.0)

    p = m["Generator-p"].sel(**sel)
    status_var = m["Generator-status"].sel(**sel)
    p_prev = p.shift(snapshot=1) + p_init * first
    s = 1 * status_var
    s_prev = status_var.shift(snapshot=1) + s_init * first

    ramp = p - p_prev
    m.add_constraints(
        ramp - up * size * s_prev - start * size * (s - s_prev) <= 0,
        name=OWN_UP,
        mask=active & ~no_up,
    )
    m.add_constraints(
        ramp + down * size * s + shut * size * (s_prev - s) >= 0,
        name=OWN_DOWN,
        mask=active & ~no_down,
    )
    return len(names)


def wrap_lp(network, user_fn, log_queue=None):
    """Chain `add_rows` after ``user_fn``; ``user_fn`` unchanged when no unit is covered. A covered unit on a
    network with scenarios raises `ScenariosNotCovered` (not covered here; PyPSA's rows would be wrong)."""
    covered = units(network)
    if covered.empty:
        return user_fn
    if getattr(network, "has_scenarios", False):
        raise ScenariosNotCovered(
            f"the ramp rows of committable modular generator(s) {list(covered)} are not written on a network "
            "with scenarios (PyPSA 1.1.2 drops their status); remove the ramp limits or the scenarios"
        )

    def ramp_fn(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        k = add_rows(n, snapshots)
        if k and log_queue is not None:
            try:
                log_queue.put(
                    f"[UC] ramp rows of {k} committable modular generator(s) written with their status"
                )
            except Exception:  # noqa: BLE001 - a log is never a reason to fail differently
                pass

    return ramp_fn
