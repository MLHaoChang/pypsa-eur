"""What the modules of an on/off plant can add in time, and the loss of one of them, for the reserve (`operating_reserve`)
and the cover of a loss (`scuc`) (issue 37).

A module that gives ``x`` can add at most its room and at most what it can ramp in time, and its loss takes away ``x``
and what it would have added. PyPSA has one output and one number of running modules for the plant.

Where the modules can share the output anew every hour, equal modules share it evenly at best, so the loss is what they
give and add together over how many run (`lose_one`). A start or a stop limit holds some of them down in an hour: those
are a group of their own (`groups`). This is exact for any number of modules.

Where a ramp limit is too slow for that (`module_units.slow`), the same rows ask for no more than the real modules must
hold, so the bound of the first stage stays a bound (`module_stages`). In the later stages every module has an output,
and `of_modules` reads these.
"""

from __future__ import annotations

from typing import Any, NamedTuple

import numpy as np
import pandas as pd
import xarray as xr

from services.solver import cover_start
from services.solver.module_units import label


#: The most modules that are counted in steps of one. Larger plants are counted in powers of two: as exact, with fewer
#: decisions, but the solver finds a plan for a small plant several times faster in steps of one.
ONE_BY_ONE = 10


class Plant(NamedTuple):
    """An on/off plant of modules in the model, by hour. ``number`` is the most modules it can have, ``least`` and
    ``most`` are the limits of one in MW. ``few`` counts the modules that a start or a stop
    limit holds to ``low`` MW in this hour, None without one."""

    p: Any
    status: Any
    number: float
    least: xr.DataArray
    most: xr.DataArray
    few: Any
    low: float

    @property
    def there(self):
        return self.status.labels != -1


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
    return Plant(p, status, number, least, most, few, low * size)


class Group(NamedTuple):
    """Modules of a plant that share evenly: how many run, their output and what they add (0 without a response)."""

    on: Any
    out: Any
    ready: Any


def groups(m, key, x: Plant, held=None, cap=None) -> list[Group]:
    """The modules of ``x`` that a start or a stop limit holds down, and the others. ``held`` is the plant's response and
    ``cap`` what one module can ramp in time, in MW."""
    if x.few is None:
        return [Group(1 * x.status, 1 * x.p, 0 if held is None else 1 * held)]
    sns = x.p.indexes["snapshot"]

    def group(what, on, most_out):
        def new(name, lower):
            return m.add_variables(
                lower=lower, coords=[sns], mask=x.there, name=f"{key}-{what}-{name}"
            )

        def rows(name, row):
            m.add_constraints(row <= 0, name=f"{key}-{what}-{name}")

        out = new("p", -np.inf)
        rows("least", on * x.least - out)
        rows("most", out - on * most_out)
        if held is None:
            return Group(on, out, 0)
        ready = new("ready", 0.0)
        rows("room", ready + out - on * x.most)
        if cap is not None:
            rows("in-time", ready - on * cap)
        return Group(on, out, ready)

    found = [
        group("free", x.status - x.few, x.most),
        group("limited", x.few, x.most.clip(max=x.low)),
    ]
    m.add_constraints(sum(g.out for g in found) - x.p == 0, name=f"{key}-p")
    if held is not None:
        m.add_constraints(sum(g.ready for g in found) - held == 0, name=f"{key}-ready")
    return found


def group_ready(x: Plant, key, cap) -> xr.DataArray:
    """What the modules of ``x`` can add in time in the solved plan, by the outputs that `groups` gave them."""
    m, few = x.p.model, x.few.solution
    ready = 0.0
    for what, on in (("free", x.status.solution - few), ("limited", few)):
        out = m.variables[f"{key}-{what}-p"].solution
        ready = ready + np.minimum(on * x.most - out, on * cap).clip(min=0.0).fillna(
            0.0
        )
    return ready


def lose_one(m, key, x: Plant, loss, gives, held=None, cap=None) -> None:
    """``loss`` is at least that of any module of ``x`` that runs: ``gives`` times its output, and its response."""
    ends = gives * x.least, gives * x.most
    least = np.minimum(*ends).clip(min=0.0)
    most = np.maximum(*ends).clip(min=0.0)
    for i, g in enumerate(groups(m, key, x, held, cap)):
        total = g.out * gives + g.ready
        _at_least_the_mean(m, f"{key}-mean-{i}", loss, total, g.on, x, least, most)


def _at_least_the_mean(m, key, loss, total, on, x: Plant, least, most) -> None:
    """``total`` ≤ ``on`` · ``loss``, with ``on`` a whole number of modules and what one takes away between ``least``
    and ``most``. ``on`` is a sum of steps, and ``part`` is what the loss counts in each: ``loss`` in a step that is
    taken, at most ``most``, and 0 in the others. That is exact, whatever the steps."""
    in_ones = x.number <= ONE_BY_ONE
    count = int(x.number)
    step = pd.RangeIndex(count if in_ones else count.bit_length(), name="step")
    worth = xr.DataArray(1.0 if in_ones else 2.0 ** step.to_numpy(), coords=[step])
    coords = [x.p.indexes["snapshot"], step]
    mask = x.there.expand_dims(step=step, axis=-1)
    taken = m.add_variables(binary=True, coords=coords, mask=mask, name=f"{key}-step")
    part = m.add_variables(lower=0.0, coords=coords, mask=mask, name=f"{key}-part")

    def rows(what, row):
        m.add_constraints(row <= 0, name=f"{key}-{what}")

    rows("in", part - taken * most)
    rows("of", part - loss)
    rows("total", total - (part * worth).sum("step"))
    m.add_constraints((taken * worth).sum("step") - on == 0, name=f"{key}-on")
    cover_start.note(m, key, on, loss, worth, x.number, most)
    # The rest is not needed for the right cost: it helps the solver.
    if in_ones:
        rows("in-order", (taken - taken.shift(step=1)).isel(step=slice(1, None)))
        rows("least", taken.isel(step=0) * least - loss)
    else:
        rows("all", total - loss * float(count))


def _hourly(values: pd.Series, sns) -> xr.DataArray:
    return xr.DataArray(np.asarray(values, dtype=float), coords=[sns])


def of_modules(m, comp, key, names, size, most, held, cap):
    """The responses of the modules of ``names`` (`module_units.add`), which add up to ``held``.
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
    return ready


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
