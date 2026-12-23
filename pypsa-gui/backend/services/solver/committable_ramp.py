"""
Ramp rows of committable generators and links (DC study chain 42, E1-32; the repro of issue 53,
`.scratch/dc-template-study-chain/issues/53-ccgt-ramp-row-for-committable-units.md`).

**Two upstream PyPSA gaps, PyPSA 1.1.2 (for an upstream report).** ``define_ramp_limit_constraints``
(``pypsa/optimization/constraints.py``) builds one ramp row per unit from its status ``s``:

1. When the component also holds a plain extendable unit, a committable unit's row loses its status terms and takes
   another unit's ``p_nom`` (the right-hand side is built over the whole index, then the extendable units' ``p_nom``
   variable is added on a subset and linopy aligns it by position). A 20 MW committable gas turbine next to 4 MW of
   PV and an extendable backup gets ``p_t − p_{t−1} ≤ 4.0``; a fixed unit beside a growing PV plant has no limit.
2. The start-up term ``RSU · P · (s_t − s_{t−1})`` turns negative at a stop, and the shut-down term at a start:
   ``p_t ≥ (RSD − RD) · P`` there. With RD = 0.2 and no shut-down limit a unit starts at 80 % load or not at all.

This module covers every committable unit with a ramp limit set (`units`), but those whose own size is optimised
without modules: PyPSA writes their ramp rows as big-M rows on the start and the stop, which are right. It masks PyPSA's ramp
cells of the unit and writes them from the units kept on and started. ``P`` is the size one status step stands for
(the module, or the whole unit), ``u`` PyPSA's start-up variable, so ``s_t − u_t`` stay on and
``u_t − s_t + s_{t−1}`` stop:

    up:   p_t − p_{t−1} ≤ RU_t · P · (s_t − u_t) + RSU · P · u_t
    down: p_{t−1} − p_t ≤ RD_t · P · (s_t − u_t) + RSD · P · (u_t − s_t + s_{t−1})
    only what is off can start, and what starts is on:   u_t ≤ N − s_{t−1},   u_t ≤ s_t

with ``N`` the number of modules (1 for a whole unit). For a whole unit ``u`` is then exactly 1 at a start. Of
several modules one may stop while an idle one starts in its place, which books a start.

**A relaxed plan** (``linearized_unit_commitment``) has more rows from PyPSA for a unit whose start and stop cost
the same, 0 included (`RELAXED`). Two of them cut off right plans: the one on a stop has the wrong sign on its
start term, so a start needs ``p_t ≥ (2·(RSD − RD) − minimum) · P``, and the one on the hour before reads the
availability of the hour after. `_relaxed_rows` writes them again, so the relaxed plan is never dearer than the
on/off plan.

An unset limit is 1 (PyPSA's ``fillna(1.0)``); a row is left out where both its limits are unset or the unit
is inactive. The first snapshot uses ``up_time_before`` and ``p_init`` as PyPSA does, or the previous
snapshot's dispatch and status in a rolling horizon. A unit that states its ramp per minute and its start-up
time (`RATE`, `START_H`, set by a template) has RU = RD and RSU derived here from the network's own snapshot
length (`limits`), so a resampled network keeps them right. Every other unit keeps PyPSA's rows.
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

#: The solve rule (`solve_rules`) that makes a plan from before E1-32 read out of date.
RULE, VERSION = "ramp_start_stop", 1
#: The components with ramp rows and the attribute of their dispatch the hour before.
COMPONENTS = {"Generator": "p", "Link": "p0"}


def rows(comp: str) -> tuple[str, str]:
    """PyPSA's ramp rows of a component, up and down."""
    return f"{comp}-p-ramp_limit_up", f"{comp}-p-ramp_limit_down"


def own_rows(comp: str) -> tuple[str, str]:
    """The rows this module writes, in place of PyPSA's cells for the same units."""
    up, down = rows(comp)
    return f"{up}-committable", f"{down}-committable"


#: PyPSA's rows of a relaxed plan that `_relaxed_rows` writes again, by the end of their name.
RELAXED = ("com-p-before", "com-partly-start-up", "com-partly-shut-down")

UP, DOWN = rows("Generator")
OWN_UP, OWN_DOWN = own_rows("Generator")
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


def _has(c, attrs) -> pd.Series:
    """Per unit of component ``c``: is any of ``attrs`` set, statically or in some snapshot?"""
    g = c.static
    has = pd.Series(False, index=g.index)
    for attr in attrs:
        if attr in g.columns:
            has |= pd.to_numeric(g[attr], errors="coerce").notna()
        dyn = c.dynamic.get(attr)
        if dyn is not None and not dyn.empty:
            has |= g.index.isin(dyn.columns[dyn.notna().any()])
    return has


def _modules(g: pd.DataFrame) -> pd.Series:
    """The module size per unit, 0 without one."""
    if "p_nom_mod" not in g.columns:
        return pd.Series(0.0, index=g.index)
    return pd.to_numeric(g["p_nom_mod"], errors="coerce").fillna(0.0)


def units(n, comp: str = "Generator") -> pd.Index:
    """The committable units of ``comp`` with a ramp limit set, but those sized without modules: the ones this
    module covers."""
    c = n.c[comp]
    g = c.static
    if g.empty or "committable" not in g.columns:
        return pd.Index([], name="name")
    sized = _flag(g["p_nom_extendable"]) & ~(_modules(g) > 0)
    limited = _has(c, _UP_LIMITS) | _has(c, _DOWN_LIMITS)
    return g.index[_flag(g["committable"]) & ~sized & limited]


def _own_values(c, attr, names) -> pd.DataFrame:
    """The limit per snapshot and unit; unset is 1, as PyPSA reads it."""
    out = pd.DataFrame(index=c.snapshots, columns=names, dtype=float)
    if attr in c.static.columns:
        out[:] = pd.to_numeric(c.static.loc[names, attr], errors="coerce").to_numpy()
    timed = c.dynamic.get(attr)
    if timed is not None and len(timed.columns):
        shared = names.intersection(timed.columns)
        out[shared] = timed[shared].astype(float)
    return out.fillna(1.0)


def touches(n, cfg=None) -> bool:
    """Whether the rows give another plan than before E1-32 (`solve_rules`): a covered unit whose start or stop
    limit is not its ramp limit, or one of a fixed size that has modules or stands beside a plain unit the solve
    sizes (PyPSA then read another size, or none), or a whole unit whose bounds vary by hour (`RELAXED`)."""
    for comp in COMPONENTS:
        names = units(n, comp)
        if names.empty:
            continue
        c = n.c[comp]
        g = c.static
        module = _modules(g).loc[names]
        most = pd.to_numeric(g.loc[names, "p_nom_max"], errors="coerce")
        single = (module > 0) & (most <= module)
        if RATE in g.columns and START_H in g.columns:
            hours = snapshot_hours(n)
            stated = g.loc[names, [RATE, START_H]].notna().all(axis=1).to_numpy()
            for u in names[stated]:
                ramp, start = limits(
                    *g.loc[u, [RATE, START_H, "p_min_pu"]].astype(float), hours
                )
                if max(start, 1.0) > ramp or (start < ramp and not single[u]):
                    return True
            names = names[~stated]
        whole = names[(module.loc[names] <= 0).to_numpy()]
        cost = (
            g.reindex(columns=["start_up_cost", "shut_down_cost"])
            .loc[whole]
            .fillna(0.0)
        )
        timed = {u for a in ("p_max_pu", "p_min_pu") for u in c.dynamic[a].columns}
        if timed & set(whole[(cost.iloc[:, 0] == cost.iloc[:, 1]).to_numpy()]):
            return True  # a relaxed plan's `RELAXED` rows; also said of an on/off plan
        for ramp, edge in (_UP_LIMITS, _DOWN_LIMITS):
            r, e = _own_values(c, ramp, names), _own_values(c, edge, names)
            # A start or stop limit below the ramp limit was right for a single module.
            if ((e > r) | ((e < r) & ~single[names])).any(axis=None):
                return True
        fixed = names[~_flag(g.loc[names, "p_nom_extendable"])]
        if len(fixed) and (
            (module.loc[fixed] > 0).any()
            or (_flag(g["p_nom_extendable"]) & ~_flag(g["committable"])).any()
        ):
            return True
    return False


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


def _check_rows(m, names: pd.Index, c) -> None:
    """G1 (GK A on DC 42): PyPSA's rows exist for every covered unit in every direction it limits."""
    up, down = rows(c.name)
    active = set(c.active_assets)
    for key, has in ((up, _has(c, _UP_LIMITS)), (down, _has(c, _DOWN_LIMITS))):
        want = [u for u in names if has[u] and u in active]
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
    return sum(_component_rows(n, sns, comp) for comp in COMPONENTS)


def _component_rows(n, sns, comp: str) -> int:
    names = units(n, comp)
    m, c = n.model, n.c[comp]
    if f"{comp}-status" not in m.variables:
        return 0
    names = names.intersection(m[f"{comp}-status"].indexes["name"])
    if names.empty:
        return 0
    _check_rows(m, names, c)
    for key in rows(comp):
        if key in m.constraints:
            data = m.constraints[key].data
            data["labels"] = data["labels"].where(
                ~data["labels"].coords["name"].isin(names), -1
            )

    g = c.static.loc[names]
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

    module = _modules(g)
    size = DataArray(
        module.where(module > 0, g["p_nom"]).astype(float).values, coords=[names]
    )
    first = DataArray([1] + [0] * (len(sns) - 1), coords=[sns])
    before = c.dynamic[COMPONENTS[comp]]
    window = sns[0] != n.snapshots[0] and not before.empty
    if window:
        i = n.snapshots.get_loc(sns[0]) - 1
        p_init, s_init = _hour_before(c, names, g, module, i)
    else:
        initially_up = c.da.up_time_before.sel(**sel) > 0
        p_init = c.da.p_init.sel(**sel).where(initially_up, 0)
        s_init = initially_up.astype(float)
        active = active.copy()
        active[{"snapshot": 0}] = active.isel(snapshot=0) & p_init.notnull()
        p_init = p_init.fillna(0.0)

    p = m[f"{comp}-p"].sel(**sel)
    status_var = m[f"{comp}-status"].sel(**sel)
    start_up = 1 * m[f"{comp}-start_up"].sel(**sel)
    p_prev = p.shift(snapshot=1) + p_init * first
    s = 1 * status_var
    s_prev = status_var.shift(snapshot=1) + s_init * first
    if window:
        start_up = _started_first(m, comp, start_up, s, s_init, first)
    kept, stopped = s - start_up, start_up - s + s_prev

    own_up, own_down = own_rows(comp)
    mask_up, mask_down = active & ~no_up, active & ~no_down
    ramp = p - p_prev
    m.add_constraints(
        ramp - up * size * kept - start * size * start_up <= 0,
        name=own_up,
        mask=mask_up,
    )
    m.add_constraints(
        ramp + down * size * kept + shut * size * stopped >= 0,
        name=own_down,
        mask=mask_down,
    )
    either = mask_up | mask_down
    m.add_constraints(start_up - s <= 0, name=f"{comp}-com-start-is-on", mask=either)
    _only_the_off_start(n, m, comp, g, module, start_up + s_prev, either)
    if f"{comp}-{RELAXED[0]}" in m.constraints:
        least, most = (
            c.get_bounds_pu(attr="p")[i].sel(snapshot=sns, **sel) for i in (0, 1)
        )
        _relaxed_rows(
            m,
            comp,
            names,
            sns,
            p,
            s,
            s_prev,
            start_up,
            active,
            *(x * size for x in (least, most, up, down, start, shut)),
        )
    return len(names)


def _relaxed_rows(
    m,
    comp,
    names,
    sns,
    p,
    s,
    s_prev,
    start_up,
    active,
    least,
    most,
    up,
    down,
    start,
    shut,
) -> None:
    """PyPSA's `RELAXED` rows of the covered units, written rightly (Hua and Baldick 2017, limits in MW). With whole
    units each says no more than the unit's own limits: running on, starting, stopping or off."""
    ours = m.constraints[f"{comp}-{RELAXED[0]}"].indexes["name"].intersection(names)
    if ours.empty or len(sns) < 2:
        return
    for end in RELAXED:
        data = m.constraints[f"{comp}-{end}"].data
        data["labels"] = data["labels"].where(
            ~data["labels"].coords["name"].isin(ours), -1
        )
    before = p.shift(snapshot=1)
    lowest = np.minimum(
        least, least.shift(snapshot=1)
    )  # of the two hours: a limit may vary by hour
    rows_ = (
        before
        - shut * s_prev
        - (most.shift(snapshot=1).fillna(0.0) - shut) * (s - start_up),
        p
        - before
        - (lowest.fillna(0.0) + up) * s
        + lowest.fillna(0.0) * s_prev
        + (lowest.fillna(0.0) + up - start) * start_up,
        before
        - p
        - shut * s_prev
        + (shut - down) * s
        + (least + down - shut) * start_up,
    )
    at = {"snapshot": sns[1:], "name": ours}
    for end, row in zip(RELAXED, rows_, strict=True):
        m.add_constraints(
            row.sel(**at) <= 0, name=f"{comp}-{end}-committable", mask=active.sel(**at)
        )


def _hour_before(c, names, g, module, i) -> tuple[DataArray, DataArray]:
    """The output and the units on in snapshot ``i``, the hour before a window. A linearised plan may hold a part
    of a unit there: as in the start and stop check (`process_uc._start_from_plan`), a whole unit below its
    minimum load counts as off, and it then starts from no output."""
    p = c.dynamic[COMPONENTS[c.name]].iloc[i].reindex(names).fillna(0.0)
    status = c.dynamic["status"]
    on = pd.Series(np.nan, index=names)
    if not status.empty:
        on = status.iloc[i].reindex(names)
    count = np.maximum(
        on.fillna(0.0).round(), np.ceil(p / module.where(module > 0) - 1e-6)
    )
    least = c.da.p_min_pu.isel(snapshot=i).sel(name=names).values * g["p_nom"]
    whole = (p >= np.maximum(least * (1 - 1e-6), 1e-6 * g["p_nom"])) | (
        (least <= 0) & (on.round() >= 1)
    )
    on = count.where(module > 0, whole.astype(float))
    return (
        DataArray(p.where(on > 0, 0.0).values, coords=[names]),
        DataArray(on.astype(float).values, coords=[names]),
    )


def _started_first(m, comp, start_up, s, s_init, first):
    """The starts, those of a later window's first hour by a variable of its own: PyPSA counts a unit that was
    running before the window as started again there (it reads no status with a minimum up time of 0)."""
    u0 = m.add_variables(
        lower=0, coords=[s_init.indexes["name"]], name=f"{comp}-window_start_up"
    )
    at = {"snapshot": 0}
    m.add_constraints(
        u0 - s.isel(at) >= -s_init, name=f"{comp}-com-window-start-at-least"
    )
    m.add_constraints(
        u0 - start_up.isel(at) <= 0, name=f"{comp}-com-window-start-is-booked"
    )
    return start_up * (1 - first) + u0 * first


def _only_the_off_start(n, m, comp, g, module, on_before_and_started, mask) -> None:
    """``u_t + s_{t−1} ≤ N``. The first snapshot's row is left out for a size the solve chooses: the unit that
    PyPSA takes as running before it (``up_time_before``) may not be built."""
    name = f"{comp}-com-only-the-off-start"
    chosen = g.index[_flag(g["p_nom_extendable"])]
    given = g.index.difference(chosen, sort=False)
    if len(given):
        count = (g["p_nom"] / module.where(module > 0, g["p_nom"])).loc[given]
        limit = DataArray(count.fillna(1.0).round().values, coords=[given])
        m.add_constraints(
            on_before_and_started.sel(name=given) <= limit,
            name=name,
            mask=mask.sel(name=given),
        )
    if len(chosen):
        later = mask.sel(name=chosen).copy()
        later[{"snapshot": 0}] = False
        m.add_constraints(
            on_before_and_started.sel(name=chosen) - m[f"{comp}-n_mod"].sel(name=chosen)
            <= 0,
            name=f"{name}-modules",
            mask=later,
        )


def wrap_lp(network, user_fn, log_queue=None):
    """Chain `add_rows` after ``user_fn``; ``user_fn`` unchanged when no unit is covered. A covered unit on a
    network with scenarios raises `ScenariosNotCovered` (not covered here; PyPSA's rows would be wrong)."""
    covered = [u for comp in COMPONENTS for u in units(network, comp)]
    if not covered:
        return user_fn
    if getattr(network, "has_scenarios", False):
        raise ScenariosNotCovered(
            f"the ramp rows of committable unit(s) {covered} are not written on a network "
            "with scenarios (PyPSA 1.1.2 drops their status); remove the ramp limits or the scenarios"
        )

    def ramp_fn(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        k = add_rows(n, snapshots)
        if k and log_queue is not None:
            try:
                log_queue.put(
                    f"[UC] ramp rows of {k} committable unit(s) written with their status"
                )
            except Exception:  # noqa: BLE001 - a log is never a reason to fail differently
                pass

    return ramp_fn
