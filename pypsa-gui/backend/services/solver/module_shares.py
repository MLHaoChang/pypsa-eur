"""What the modules of an on/off plant can add in time, and the loss of one of them, for the reserve (`operating_reserve`)
and the cover of a loss (`scuc`) (issue 37).

A module that gives ``x`` can add at most its room and at most what it can ramp in time, and its loss takes ``x`` away.
PyPSA has one output and one number of running modules for the plant.

`shares` gives the modules outputs of their own, anew in every hour. The rows are convex and the modules are equal, so
which module takes which part doesn't matter: the first ones run. A start or a stop limit holds as many of them down as
start or stop. This is exact as long as the modules can share anew every hour. Where a ramp limit is too slow for that (`module_units.slow`), it asks
for no more than the real modules must hold, so the bound of the first stage stays a bound (`module_stages`).

`of_modules` is for the later stages of such a plant: there every module has an output, and the rows read these.
"""

from __future__ import annotations

from typing import Any, NamedTuple

import numpy as np
import pandas as pd
import xarray as xr

from services.solver.module_units import label

#: The modules of a plant that `shares` tells apart. Any more run as one group, whose lost module counts at its most.
APART = 24


class Plant(NamedTuple):
    """An on/off plant of modules in the model, by hour. ``size`` is that of a module in MW and ``number`` the most it
    can have; ``least`` and ``most`` are its limits in MW of a module. ``few`` counts the modules that a start or a stop
    limit holds to ``low`` MW in this hour, None without one."""

    p: Any
    status: Any
    number: float
    size: float
    least: xr.DataArray
    most: xr.DataArray
    few: Any
    low: float
    slow: bool

    @property
    def there(self):
        return self.status.labels != -1

    @property
    def single(self) -> dict:
        """What a variable for one module is: a choice, or part of one where the plan is relaxed."""
        attrs = self.status.attrs
        if attrs.get("integer") or attrs.get("binary"):
            return {"binary": True}
        return {"lower": 0.0, "upper": 1.0}


def plant(n, comp, name, number, size, sns) -> Plant:
    """``name`` as the rows here read it. Where a limit makes the modules' outputs hang together from hour to hour, the
    start and stop limits are left to `of_modules`; so at most one of the two is left for ``few``."""
    from services.solver.committable_ramp import unit_limits
    from services.solver.module_units import slow

    m, at, names = n.model, {"name": name}, pd.Index([name], name="name")
    least, most = (
        n.c[comp].da[x].sel(**at, snapshot=sns) for x in ("p_min_pu", "p_max_pu")
    )
    up, down, start, shut = (
        x.fillna(1.0).sel(**at) for x in unit_limits(n, n.c[comp], names, False)[:4]
    )
    apart = bool(slow(least, most, up, down, start, shut))
    few, low, full = None, np.inf, float(most.max()) - 1e-9
    if not apart and float(start) < full:
        few, low = m.variables[f"{comp}-start_up"].sel(**at) * 1.0, float(start)
    elif not apart and float(shut) < full:
        # A module that stops next hour runs its last one now.
        few = m.variables[f"{comp}-shut_down"].sel(**at).shift(snapshot=-1) * 1.0
        low = float(shut)
    p, status = (m.variables[f"{comp}-{x}"].sel(**at) for x in ("p", "status"))
    least, most = (_hourly(v.values, sns) * size for v in (least, most))
    return Plant(p, status, number, size, least, most, few, low * size, apart)


def shares(m, key, x: Plant, held=None, cap: float | None = None):
    """Outputs, and responses that add up to ``held``, of the modules of ``x`` that run. ``cap`` is what a module can
    ramp in time, in MW. Returns the outputs, the responses (None without ``held``) and, where the plant has more than
    `APART` modules and is not ``slow``, 1 where the group runs."""
    sns = x.p.indexes["snapshot"]
    count = int(min(x.number, APART))
    k = pd.RangeIndex(1, count + 1, name="module")
    mask = x.there.expand_dims(module=k, axis=-1)

    def new(what, **how):
        return m.add_variables(coords=[sns, k], mask=mask, name=f"{key}-{what}", **how)

    def rows(what, row):
        m.add_constraints(row, name=f"{key}-{what}")

    def in_order(what, v):
        rows(what, (v.shift(module=1) - v).isel(module=slice(1, None)) >= 0)

    runs, out = new("runs", **x.single), new("p", lower=-np.inf)
    in_order("in-order", 1 * runs)
    rows("least", out - runs * x.least >= 0)
    rows("most", out - runs * x.most <= 0)
    on, total, few, ready, more = (
        runs.sum("module"),
        out.sum("module"),
        None,
        None,
        None,
    )
    if x.few is not None:
        limited = new("limited", **x.single)
        rows("limited-runs", limited - runs <= 0)
        in_order("limited-last", runs - limited)
        rows("low", out - runs * x.most + limited * (x.most - x.low).clip(min=0.0) <= 0)
        few = limited.sum("module")
    if held is not None:
        ready = new("ready", lower=0.0)
        rows("room", ready + out - runs * x.most <= 0)
        if cap is not None:
            rows("in-time", ready - runs * cap <= 0)
    if x.number > count:
        rest, p_rest, few_rest, ready_rest = _group(m, f"{key}-rest", x, held, cap)
        more = m.add_variables(
            coords=[sns], mask=x.there, name=f"{key}-more", **x.single
        )
        rows("rest-runs", rest - more * float(x.number - count) <= 0)
        rows("rest-last", more - runs.isel(module=-1) <= 0)
        on, total = on + rest, total + p_rest
        few = None if few is None else few + few_rest
        if cap is not None and held is not None and not x.slow:
            # The lost one counts at its most, so nothing is asked of it.
            rows("rest-in-time", ready_rest - (rest - more) * cap <= 0)
        if held is not None:
            rows("ready", ready.sum("module") + ready_rest - held == 0)
    elif held is not None:
        rows("ready", ready.sum("module") - held == 0)
    rows("runs", on - x.status == 0)
    rows("p", total - x.p == 0)
    if few is not None:
        rows("few", few - x.few == 0)
    return out, ready, None if x.slow else more


def hold(m, key, x: Plant, held, cap: float) -> None:
    """``held`` is no more than the modules of ``x`` can add in time where a start or a stop limit keeps them from
    sharing the output evenly. No module is lost here, so those at the limit and the others share it in two groups."""
    on, total, few, ready = _group(m, key, x, held, cap)
    for what, row in (
        ("runs", on - x.status),
        ("p", total - x.p),
        ("few", few - x.few),
        ("ready", ready - held),
    ):
        m.add_constraints(row == 0, name=f"{key}-{what}")


def _group(m, key, x: Plant, held, cap):
    """A number of modules that share their output evenly, those a start or a stop limit holds apart from the others.
    Returns how many run, their output, how many the limit holds and what they can add (None where not asked)."""
    sns = x.p.indexes["snapshot"]

    def of(what, most_out):
        def new(name, lower):
            return m.add_variables(
                lower=lower, coords=[sns], mask=x.there, name=f"{key}-{what}-{name}"
            )

        def rows(name, row):
            m.add_constraints(row <= 0, name=f"{key}-{what}-{name}")

        on, out = new("runs", 0.0), new("p", -np.inf)
        rows("least", on * x.least - out)
        rows("most", out - on * most_out)
        if held is None:
            return on, out, None
        ready = new("ready", 0.0)
        rows("room", ready + out - on * x.most)
        if cap is not None:
            rows("in-time", ready - on * cap)
        return on, out, ready

    on, out, ready = of("free", x.most)
    if x.few is None:
        return on, out, None, ready
    few, low, more = of("limited", x.most.clip(max=x.low))
    return on + few, out + low, 1 * few, None if ready is None else ready + more


def _hourly(values: pd.Series, sns) -> xr.DataArray:
    return xr.DataArray(np.asarray(values, dtype=float), coords=[sns])


def of_modules(m, comp, key, names, size, most, held, cap):
    """The outputs of the modules of ``names`` (`module_units.add`) and their responses, which add up to ``held``.
    ``size`` by plant in MW, ``most`` and ``cap`` tables in p.u. of it by hour and plant; ``cap`` NaN without a limit."""
    out, on = (_modules(m, comp, what, names) for what in ("p", "status"))
    mask = out.labels != -1
    ready = m.add_variables(
        lower=0.0, coords=out.coords, mask=mask, name=label(comp, f"{key}-ready")
    )
    most, cap = (_table(v[names] * size[names], out) for v in (most, cap))

    def rows(what, row, where=mask):
        m.add_constraints(row, name=label(comp, f"{key}-{what}"), mask=where)

    rows("room", ready + out - on * most <= 0)
    if bool(cap.notnull().any()):
        rows("in-time", ready - on * cap.fillna(0.0) <= 0, mask & cap.notnull())
    rows("sum", ready.sum("module") - held == 0, mask.any("module"))
    return out, ready


def ready_of(m, comp, names, size, most, cap) -> pd.DataFrame:
    """What the modules of a solved plan can add in time, by hour and plant."""
    out, on = (_modules(m, comp, what, names).solution for what in ("p", "status"))
    most, cap = (_table(v[names] * size[names], out) for v in (most, cap))
    room = np.minimum(on * most - out, (on * cap).fillna(np.inf)).clip(min=0.0)
    return room.sum("module").transpose("snapshot", "name").to_pandas()[names]


def planned_apart(m, comp, names) -> list[str]:
    """Those of ``names`` whose modules have outputs of their own in ``m`` now."""
    key = label(comp, "p")
    if key not in m.variables:
        return []
    known = m.variables[key].indexes["name"]
    return [x for x in names if x in known]


def _modules(m, comp, what, names):
    return m.variables[label(comp, what)].sel(name=names)


def _table(frame: pd.DataFrame, like) -> xr.DataArray:
    return xr.DataArray(
        frame.to_numpy(dtype=float),
        coords={"snapshot": like.indexes["snapshot"], "name": list(frame.columns)},
        dims=["snapshot", "name"],
    )
