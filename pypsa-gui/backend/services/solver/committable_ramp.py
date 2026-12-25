"""
Ramp rows of committable generators and links (DC study chain 42, E1-32; the repro of issue 53,
`.scratch/dc-template-study-chain/issues/53-ccgt-ramp-row-for-committable-units.md`).

**Two upstream PyPSA gaps, PyPSA 1.1.2 (for an upstream report).** ``define_ramp_limit_constraints``
(``pypsa/optimization/constraints.py``) builds one ramp row per unit from its status ``s``:

1. When the component also holds a plain extendable unit, a committable unit's row loses its status terms and takes
   another unit's ``p_nom`` (the right-hand side is built over the whole index, then the extendable units' ``p_nom``
   variable is added on a subset and linopy aligns it by position). A 20 MW committable gas turbine next to 4 MW of
   PV and an extendable backup gets ``p_t − p_{t−1} ≤ 4.0``; a fixed unit beside a growing PV plant has no limit.
   Since E1-54 the app aligns by name in every row (`label_order`), so this gap is closed for PyPSA's own rows too.
2. The start-up term ``RSU · P · (s_t − s_{t−1})`` turns negative at a stop, and the shut-down term at a start:
   ``p_t ≥ (RSD − RD) · P`` there. With RD = 0.2 and no shut-down limit a unit starts at 80 % load or not at all.

This module covers every committable unit with a ramp limit set (`units`), but those whose own size is optimised
without modules: PyPSA writes their ramp rows as big-M rows on the start and the stop, which are right. It masks PyPSA's ramp
cells of the unit and writes them from the units kept on and started. ``P`` is the size one status step stands for
(the module, or the whole unit), ``u`` PyPSA's start-up variable, so ``s_t − u_t`` stay on and
``u_t − s_t + s_{t−1}`` stop:

    up:   p_t − p_{t−1} ≤ RU_t · P · (s_t − u_t) + RSU · P · u_t − Pmin_{t−1} · P · (u_t − s_t + s_{t−1})
    down: p_{t−1} − p_t ≤ RD_t · P · (s_t − u_t) + RSD · P · (u_t − s_t + s_{t−1}) − Pmin_t · P · u_t
    only what is off can start, and what starts is on:   u_t ≤ N − s_{t−1},   u_t ≤ s_t

with ``N`` the number of modules (1 for a whole unit). For a whole unit ``u`` is then exactly 1 at a start. Of
several modules one may stop while an idle one starts in its place, which books a start. What stops gave at least
its minimum load and what starts takes it (the terms in ``Pmin``, written for several modules and for a relaxed
plan), so neither hides a ramp of the modules that stay on. Several modules have two rows more (`_module_rows`):
what starts gives at most ``RSU · P``, and what stops gave at most ``RSD · P`` the hour before. The rows know the
sum of the modules only, so where a ramp limit binds within one step they alone give a plan cheaper than the modules
apart. `module_units` then plans each module as a unit of its own (E1-40), and corrects PyPSA's rows that read such
a plant as one unit (E1-33, E1-44).

**A relaxed plan** (``linearized_unit_commitment``) has more rows from PyPSA for a unit whose start and stop cost
the same, 0 included (`RELAXED`). Two are the rows above, but the one on a stop has the wrong sign on its start
term: a start needs ``p_t ≥ (2·(RSD − RD) − Pmin) · P``. The third reads the availability of the wrong hour.
`_relaxed_rows` takes the covered units out of them, and any other unit whose bounds vary by hour. All four rows
read a size of 0 for a unit the solve sizes without modules, which could then never run: it leaves them. The
relaxed plan is then never dearer than the on/off plan.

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
import weakref

import numpy as np
import pandas as pd
from xarray import DataArray

from services.solver import module_stages, module_units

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
#: The fourth of them, right for a unit of a fixed size.
CURRENT = "com-p-current"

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
#: The warning of a later window for plants of several modules with a minimum time.
OVER_THE_BORDER = (
    "%s: a module's minimum up and down time is not carried over from the window before, so a module may start or "
    "stop again too early just after the border"
)
#: The networks whose run has `OVER_THE_BORDER` in its log. Not kept on the network: it would go into its file.
_said: weakref.WeakValueDictionary = weakref.WeakValueDictionary()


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
    """The committable units of ``comp`` with a ramp limit set, but those sized without modules and those never
    in service, which the model leaves out: the ones this module covers."""
    c = n.c[comp]
    g = c.static
    if g.empty or "committable" not in g.columns:
        return pd.Index([], name="name")
    limited = _has(c, _UP_LIMITS) | _has(c, _DOWN_LIMITS)
    idle = g.index.isin(c.inactive_assets)
    return g.index[_flag(g["committable"]) & ~_sized(g) & limited & ~idle]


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


def _relaxed_reach(n, cfg) -> bool:
    """Whether a relaxed plan reads other rows than before E1-32: one with a unit whose start and stop cost the
    same and that is sized without modules, has a ramp limit or has bounds that vary by hour. Without settings
    the plan counts as on/off. An island's generators are committed during its solve only, so a ramp limit or
    bounds that vary by hour on one of a fixed size are enough there."""
    from services.solver.process_uc import planning_uc_mode

    if cfg is None:
        return False
    island = bool(getattr(cfg, "island_constraints", False))
    if not island and planning_uc_mode(n, cfg) != "linearised":
        return False
    for comp in COMPONENTS:
        c = n.c[comp]
        g = c.static
        if g.empty:
            continue
        cost = g.reindex(columns=["start_up_cost", "shut_down_cost"]).fillna(0.0)
        limited = _has(c, _UP_LIMITS) | _has(c, _DOWN_LIMITS)
        timed = g.index.isin(_timed(c))
        reached = _sized(g) | limited | timed
        reached &= _flag(g["committable"])
        if island:
            reached |= (limited | timed) & ~_flag(g["p_nom_extendable"])
        if (reached & (cost.iloc[:, 0] == cost.iloc[:, 1])).any():
            return True
    return False


def touches(n, cfg=None) -> bool:
    """Whether the rows give another plan than before E1-32 (`solve_rules`): a covered unit whose start or stop
    limit is not its ramp limit, or one of several modules, or one of a fixed size that has modules or stands
    beside a plain unit the solve sizes (PyPSA then read another size, or none), or what `_relaxed_reach` says."""
    if _relaxed_reach(n, cfg):
        return True
    for comp in COMPONENTS:
        names = units(n, comp)
        if names.empty:
            continue
        c = n.c[comp]
        g = c.static
        module = _modules(g).loc[names]
        if _several(g.loc[names], module).any():
            return True
        single = module > 0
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
    rate_pu_per_min: float,
    start_h: float,
    p_min_pu: float,
    hours: float,
    say: bool = True,
) -> tuple[float, float]:
    """``(RU = RD, RSU)`` per snapshot of ``hours``: the ramp over the snapshot's minutes, capped at 1, and
    the share of the start snapshot at output once the start-up is done (1 − start time / snapshot). RSU
    is floored at the minimum stable load (a start must reach it), with a `START_CLAMPED` warning."""
    ramp = min(1.0, rate_pu_per_min * 60.0 * hours)
    start = 1.0 - start_h / hours
    if start < p_min_pu:
        if say:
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


def unit_limits(n, c, names, say: bool = True) -> tuple[DataArray, ...]:
    """The ramp up and down by hour, the start and the stop limit in p.u. of a module, NaN where unset, and which
    units have them from a stated ramp per minute (`limits`)."""
    g = c.static.loc[names]
    at = {"name": names}
    up, down, start, shut = (
        c.da[key].sel(**at).copy()
        for key in (*_UP_LIMITS[:1], *_DOWN_LIMITS[:1], _UP_LIMITS[1], _DOWN_LIMITS[1])
    )
    stated = DataArray(
        np.zeros(len(names), dtype=bool), coords={"name": names}, dims="name"
    )
    if RATE in g.columns and START_H in g.columns:
        hours = snapshot_hours(n)
        for u in names[g[[RATE, START_H]].notna().all(axis=1).to_numpy()]:
            ru, rsu = limits(
                *g.loc[u, [RATE, START_H, "p_min_pu"]].astype(float), hours, say
            )
            up.loc[{"name": u}] = down.loc[{"name": u}] = ru
            start.loc[{"name": u}] = rsu
            stated.loc[{"name": u}] = True
    return up, down, start, shut, stated


def asked(
    n, comp: str, names: pd.Index, sns, say: bool = True
) -> tuple[DataArray, ...]:
    """What the ramp rows of ``names`` read, per unit of size: the limits up, down, at a start and at a stop, an unset
    one 1, and where no limit is asked for upwards and downwards (no row there). `ramp_limits` checks a plan by it, and does not ``say`` again what the rows warned about."""
    up, down, start, shut, stated = unit_limits(n, n.c[comp], names, say)
    up, down = up.sel(snapshot=sns), down.sel(snapshot=sns)
    no_up = up.isnull() & start.isnull() & ~stated
    no_down = down.isnull() & shut.isnull() & ~stated
    up, down, start, shut = (x.fillna(1.0) for x in (up, down, start, shut))
    return up, down, start, shut, no_up, no_down


def _check_rows(m, names: pd.Index, c) -> None:
    """G1 (GK A on DC 42): PyPSA's rows exist for every covered unit in every direction it limits."""
    up, down = rows(c.name)
    for key, has in ((up, _has(c, _UP_LIMITS)), (down, _has(c, _DOWN_LIMITS))):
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
    for comp in COMPONENTS:
        module_units.correct_plant_rows(n, comp)
    return sum(_component_rows(n, sns, comp) for comp in COMPONENTS)


def _component_rows(n, sns, comp: str) -> int:
    names = units(n, comp)
    m, c = n.model, n.c[comp]
    if f"{comp}-status" not in m.variables:
        return 0
    relaxed = _relaxed(m, comp)
    if len(relaxed):
        sized = relaxed[_sized(c.static.loc[relaxed]).to_numpy()]
        _mask(m, [f"{comp}-{end}" for end in (*RELAXED, CURRENT)], sized)
        names = names.union(
            relaxed.difference(sized).intersection(_timed(c)), sort=False
        )
    # A solve of one stage has no rows for a unit built in a later one.
    here = c.da.active.sel(snapshot=sns, name=names).any("snapshot")
    names = names[here.values]
    if names.empty:
        return 0
    _check_rows(m, names, c)
    _mask(m, rows(comp), names)

    g = c.static.loc[names]
    sel = {"name": names}
    active = c.da.active.sel(snapshot=sns, **sel)
    up, down, start, shut, no_up, no_down = asked(n, comp, names, sns)
    in_relaxed = DataArray(names.isin(relaxed), coords=[names])

    module = _modules(g)
    size = DataArray(
        module.where(module > 0, g["p_nom"]).astype(float).values, coords=[names]
    )
    first = DataArray([1] + [0] * (len(sns) - 1), coords=[sns])
    everywhere = active  # also the first hour after an unknown output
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

    least, most = (x.sel(snapshot=sns, **sel) for x in c.get_bounds_pu(attr="p"))
    at_least = c.get_bounds_pu(attr="p")[0].sel(**sel)
    known = at_least.isel(snapshot=i) if window else least.isel(snapshot=0)
    known = DataArray(known.values, coords=[names])
    # The minimum load of what starts or stops: a whole unit of an on/off plan has it from its other rows. The
    # hour before the solve counts only where the plant held it.
    several = DataArray(_several(g, module).to_numpy(), coords=[names])
    counts = (several | in_relaxed).astype(float)
    lowest = least
    held = p_init >= known * size * s_init * (1 - 1e-6)
    least_before = least.shift(snapshot=1).fillna(0.0) + known.where(held, 0.0) * first
    least, least_before = least * counts, least_before * counts

    own_up, own_down = own_rows(comp)
    mask_up, mask_down = active & ~no_up, active & ~no_down
    ramp = p - p_prev
    up_row = ramp - up * size * kept - start * size * start_up
    down_row = ramp + down * size * kept + shut * size * stopped
    if counts.any():
        up_row = up_row + least_before * size * stopped
        down_row = down_row - least * size * start_up
    m.add_constraints(up_row <= 0, name=own_up, mask=mask_up)
    m.add_constraints(down_row >= 0, name=own_down, mask=mask_down)
    either = mask_up | mask_down
    m.add_constraints(start_up - s <= 0, name=f"{comp}-com-start-is-on", mask=either)
    _only_the_off_start(n, m, comp, g, module, start_up + s_prev, either)
    modular = names[several.values]
    if len(modular):
        at = {"name": modular}
        _module_rows(
            m,
            comp,
            p.sel(**at)
            - (most * size).sel(**at) * kept.sel(**at)
            - (start * size).sel(**at) * start_up.sel(**at),
            _stop_row(p, kept, stopped, most * size, shut * size).sel(
                snapshot=sns[1:], **at
            ),
            active.sel(**at),
            everywhere.sel(**at),
        )
    _modules_apart(
        n,
        m,
        comp,
        modular.difference(relaxed, sort=False),
        {
            "least": lowest,
            "most": most,
            "up": up,
            "down": down,
            "start": start,
            "shut": shut,
            "mask_up": mask_up,
            "mask_down": mask_down,
            "mask_off": everywhere & ~no_up,
            "active": everywhere,
        },
        size,
        p,
        status_var,
        start_up,
        (p_init, s_init),
        window,
    )
    ours = names[names.isin(relaxed)]
    if len(ours) and len(sns) > 1:
        _relaxed_rows(
            m, comp, ours, sns, p, s, s_prev, start_up, active, most * size, shut * size
        )
    return len(names)


def _modules_apart(
    n, m, comp, names, limits, size, p, status, start_up, before, window
) -> None:
    """Plan the modules of ``names`` one by one where a limit makes it matter which one moves (`module_units`)."""
    if names.empty:
        return
    at = {"name": names}
    keys = ("least", "most", "up", "down", "start", "shut")
    slow = module_units.slow(*(limits[k].sel(**at) for k in keys))
    names = names[slow.sel(**at).values]
    g = n.c[comp].static.loc[names]
    number = module_units.counts(g, _modules(g))
    if number.empty:
        return
    held = number.index[(g[["min_up_time", "min_down_time"]] > 1).any(axis=1)]
    if window and len(held) and _said.get(id(n)) is not n:
        _said[id(n)] = n  # once a run, not once a window
        logger.warning(OVER_THE_BORDER, ", ".join(map(str, held)))
    module_stages.later(
        n,
        m,
        comp,
        number,
        _flag(g["p_nom_extendable"]),
        size=size,
        p=p,
        status=status,
        start_up=start_up,
        before=before,
        limits=limits,
        times={"up": g["min_up_time"], "down": g["min_down_time"]},
    )


def _several(g: pd.DataFrame, module: pd.Series) -> pd.Series:
    """Whether the plant has, or may be given, more than one module."""
    sized = _flag(g["p_nom_extendable"])
    most = pd.to_numeric(g["p_nom_max"], errors="coerce").where(sized, g["p_nom"])
    return (module > 0) & ~(most <= module)


def _sized(g: pd.DataFrame) -> pd.Series:
    """Whether the solve chooses the unit's size without modules."""
    return _flag(g["p_nom_extendable"]) & ~(_modules(g) > 0)


def _timed(c) -> set:
    """The units whose available size or minimum load varies by hour."""
    return {u for attr in ("p_max_pu", "p_min_pu") for u in c.dynamic[attr].columns}


def _mask(m, keys, names) -> None:
    """Take ``names`` out of PyPSA's rows ``keys``."""
    for key in keys:
        if key in m.constraints:
            data = m.constraints[key].data
            data["labels"] = data["labels"].where(
                ~data["labels"].coords["name"].isin(names), -1
            )


def _relaxed(m, comp: str) -> pd.Index:
    """The units with PyPSA's `RELAXED` rows."""
    key = f"{comp}-{RELAXED[0]}"
    return m.constraints[key].indexes["name"] if key in m.constraints else pd.Index([])


def _stop_row(p, kept, stopped, most, shut):
    """``p_{t−1} − Pmax_{t−1} · P · kept_t − RSD · P · stopped_t``, at most 0 from the second hour on."""
    return (
        p.shift(snapshot=1) - most.shift(snapshot=1).fillna(0.0) * kept - shut * stopped
    )


def _module_rows(m, comp, start_row, stop_row, active, everywhere) -> None:
    """Of several modules, the ones that start and the ones that stop next hour are held to their limits by the
    plant's output itself; the ramp rows hold only its change. A start needs no output of the hour before, so its row
    is there ``everywhere``."""
    m.add_constraints(
        start_row <= 0, name=f"{comp}-com-modules-start-up", mask=everywhere
    )
    if active.sizes["snapshot"] > 1:
        m.add_constraints(
            stop_row <= 0,
            name=f"{comp}-com-modules-shut-down",
            mask=active.isel(snapshot=slice(1, None)),
        )


def _relaxed_rows(
    m, comp, ours, sns, p, s, s_prev, start_up, active, most, shut
) -> None:
    """The covered units leave PyPSA's `RELAXED` rows. The two on a partly started or stopped unit are this module's
    ramp rows; the third is written again with the availability of its own hour (limits in MW)."""
    _mask(m, [f"{comp}-{end}" for end in RELAXED], ours)
    most_before = most.shift(snapshot=1).fillna(0.0)
    row = p.shift(snapshot=1) - shut * s_prev - (most_before - shut) * (s - start_up)
    at = {"snapshot": sns[1:], "name": ours}
    m.add_constraints(
        row.sel(**at) <= 0,
        name=f"{comp}-{RELAXED[0]}-committable",
        mask=active.sel(**at),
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
    """``u_t + s_{t−1} ≤ N``. A module that PyPSA takes as running before the first snapshot (``up_time_before``)
    is one it builds, so the row holds from there on."""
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
        m.add_constraints(
            on_before_and_started.sel(name=chosen) - m[f"{comp}-n_mod"].sel(name=chosen)
            <= 0,
            name=f"{name}-modules",
            mask=mask.sel(name=chosen),
        )


def _refuse_scenarios(n) -> bool:
    """Whether the network has a unit for this module; `ScenariosNotCovered` when it has scenarios too."""
    covered = [u for comp in COMPONENTS for u in units(n, comp)]
    if covered and getattr(n, "has_scenarios", False):
        raise ScenariosNotCovered(
            f"the ramp rows of committable unit(s) {covered} are not written on a network "
            "with scenarios (PyPSA 1.1.2 drops their status); remove the ramp limits or the scenarios"
        )
    return bool(covered) or any(
        _flag(n.c[comp].static.get("committable", pd.Series(dtype=bool))).any()
        for comp in COMPONENTS
    )


def wrap_lp(network, user_fn, log_queue=None, *, island=False):
    """Chain `add_rows` after ``user_fn``; ``user_fn`` unchanged on a network without an on/off unit. ``island``:
    the solve commits an island's generators after this call, so the rows are chained whatever the network says
    now. A unit with a ramp limit on a network with scenarios raises `ScenariosNotCovered`."""
    network.meta.pop(module_stages.META_KEY, None)
    _said.pop(id(network), None)
    if not _refuse_scenarios(network) and not island:
        return user_fn

    def ramp_fn(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        _refuse_scenarios(n)
        k = add_rows(n, snapshots)
        if k and log_queue is not None:
            try:
                log_queue.put(
                    f"[UC] ramp rows of {k} committable unit(s) written with their status"
                )
            except Exception:  # noqa: BLE001 - a log is never a reason to fail differently
                pass

    return ramp_fn
