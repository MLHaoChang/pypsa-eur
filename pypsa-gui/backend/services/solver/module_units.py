"""
Plants of several on/off modules: PyPSA's rows that read them as one unit (E1-33, E1-44, `correct_plant_rows`), and each
module of an on/off plant as a unit of its own (E1-40, `add`).

PyPSA plans a plant of several modules as a number of modules that run and one output. That is exact as long as a
module can go from its minimum load to its full load within one time step. Where a ramp limit is slower than that,
the sum hides which module ramps: one that stops makes room for another, and the plan comes out cheaper than any the
modules could follow. `add` then gives every module an output, a status and a start of its own, which add up to the
plant's, and holds each to its own limits. The rows of the plant (`committable_ramp`) stay: they follow from these and
help the solver.

The modules are equal, so the solver would try each plan once per order of them. `_order` keeps one: of the modules
that stood still before the solve, an earlier one is built first and runs at least as many hours.

`module_stages` adds these rows, and only as a second step of the solve. A relaxed plan runs parts of modules, so its
modules have no meaning of their own; it keeps the plant's rows.
"""

from __future__ import annotations

import functools

import numpy as np
import pandas as pd
from xarray import DataArray

from services.solver import window_state

#: The solve rule (`solve_rules`) that makes a plan from before E1-33, E1-40 and E1-44 read out of date.
RULE, VERSION = "module_units", 1


def slow(least, most, up, down, start, shut) -> DataArray:
    """Per plant: can a limit bind so that it matters which module moves? True where a ramp is slower than the way
    from the minimum to the full load in some hour, or where both a start and a stop limit hold a module back."""
    room = (most.max("snapshot") - least.min("snapshot")) - 1e-9
    ramps = (up.min("snapshot") < room) | (down.min("snapshot") < room)
    full = most.max("snapshot") - 1e-9
    return ramps | ((start < full) & (shut < full))


def counts(g: pd.DataFrame, module: pd.Series) -> pd.Series:
    """The most modules each plant has or may be given; inf without a limit."""
    sized = g["p_nom_extendable"].fillna(False).astype(bool)
    size = pd.to_numeric(g["p_nom_max"], errors="coerce").where(sized, g["p_nom"])
    return np.floor(size.fillna(np.inf) / module + 1e-6)


def several(g: pd.DataFrame) -> pd.Index:
    """The on/off plants that have, or may be given, more than one module."""
    if g.empty or "p_nom_mod" not in g.columns or "committable" not in g.columns:
        return pd.Index([], name="name")
    module = pd.to_numeric(g["p_nom_mod"], errors="coerce").fillna(0.0)
    on_off = g["committable"].fillna(False).astype(bool) & (module > 0)
    return g.index[on_off & (counts(g, module.where(module > 0)) > 1)]


def touches(n, cfg=None) -> bool:
    """Whether a stored plan can hold what E1-33 or E1-40 corrected: a plant of several modules with a fixed size
    and a minimum load, with a minimum down time, held on by its minimum up time, or with a limit that is `slow`."""
    from services.solver.committable_ramp import COMPONENTS, unit_limits

    for comp in COMPONENTS:
        c = n.c[comp]
        g = c.static
        names = several(g)
        if names.empty:
            continue
        g = g.loc[names]
        least, most = (c.da[k].sel(name=names) for k in ("p_min_pu", "p_max_pu"))
        fixed = ~g["p_nom_extendable"].fillna(False).astype(bool)
        loaded = (least.max("snapshot") > 0).values
        stays = (g["min_up_time"] > 1) & (g["up_time_before"] > 0)
        if ((fixed & loaded) | (g["min_down_time"] > 0) | stays).any():
            return True
        limits = (x.fillna(1.0) for x in unit_limits(n, c, names)[:4])
        if slow(least, most, *limits).any():
            return True
    return False


def correct_plant_rows(n, comp: str) -> None:
    """Three rows of PyPSA 1.1.2 read a plant of several modules as one unit (E1-33, E1-44). For such a plant:

    - ``com-p-lower``: the minimum load of the whole plant for each module that runs. ``com-mod-p-lower`` holds it
      per module, so the plant leaves the first.
    - ``com-down-time``: with a minimum down time at most one module may run. Here: at most those not held down.
    - ``com-status-min_up_time_must_stay_up``: exactly one module runs while the one that ran before the solve must
      stay on. Here: that one beside all that started since, for they are within their minimum up time too."""
    m, g = n.model, n.c[comp].static
    names = several(g)
    if names.empty or f"{comp}-status" not in m.variables:
        return
    _leave(m, f"{comp}-com-p-lower", names)
    status = m[f"{comp}-status"]
    held = _leave(m, f"{comp}-com-status-min_up_time_must_stay_up", names)
    if held is not None:
        kept_on = {"name": held.indexes["name"]}
        begun = (1 * m[f"{comp}-start_up"].sel(**kept_on)).cumsum("snapshot")
        m.add_constraints(
            status.sel(**kept_on) - begun >= 1,
            name=f"{comp}-com-modules-stay-up",
            mask=held,
        )
    held = _leave(m, f"{comp}-com-down-time", names)
    if held is None:
        return
    steps = g["min_down_time"].astype(int)
    sized = g["p_nom_extendable"].fillna(False).astype(bool)
    number = counts(g, pd.to_numeric(g["p_nom_mod"]).where(lambda v: v > 0))
    later = {"snapshot": slice(1, None)}
    for u in held.indexes["name"]:
        stopped = (1 * m[f"{comp}-shut_down"].sel(name=u)).rolling(snapshot=steps[u])
        row = (stopped.sum() + status.sel(name=u)).isel(**later)
        most = float(number[u])
        if sized[u]:
            row, most = row - m[f"{comp}-n_mod"].sel(name=u), 0.0
        m.add_constraints(
            row <= most, name=f"{comp}-com-modules-down-time-{u}", mask=held.sel(name=u)
        )


def _leave(m, key: str, names) -> DataArray | None:
    """Take ``names`` out of PyPSA's rows ``key``; which cells they had, None without any."""
    if key not in m.constraints:
        return None
    data = m.constraints[key].data
    labels = data["labels"]
    ours = labels.coords["name"].isin(names)
    had = (labels >= 0) & ours
    data["labels"] = labels.where(~ours, -1)
    had = had.sel(name=had.indexes["name"].intersection(names))
    return had if bool(had.any()) else None


def label(comp: str, what: str) -> str:
    return f"module_units_{comp}_{what}"


def remove(m, comp: str) -> None:
    """Take out what `add` wrote.

    Not with linopy's ``remove_variables`` (0.8.0): it also drops each cost term and each row that shares a label with
    the variable, and cells without a variable all have the label -1. For a plant that retires, the costs of the
    whole model went with it. No row or cost of the rest reads a module's variables."""
    ours = label(comp, "")
    for name in [k for k in m.constraints if k.startswith(ours)]:
        m.remove_constraints(name)
    for name in [k for k in m.variables if k.startswith(ours)]:
        m.variables.remove(name)


def add(
    m,
    comp,
    number,
    sized,
    size,
    *,
    p,
    status,
    start_up,
    before,
    limits,
    times,
    carried,
    initial=None,
) -> None:
    """The rows of the modules of the plants ``number`` (plant: its most modules), on the sums ``p``, ``status`` and
    ``start_up``. ``before`` is (output, modules on) the hour before, None without a known output; ``limits`` holds
    least, most, up, down, start, shut in p.u. of a module, whether the plant is in service, and the masks of the
    ramp rows, all by hour and plant;
    ``times`` the minimum up and down time in time steps, ``carried`` each module's state the hour before a later
    window by plant (`window_state.Carried`)."""
    names = pd.Index(number.index, name="name")
    sns = p.indexes["snapshot"]
    module = pd.RangeIndex(1, int(number.max()) + 1, name="module")
    there = DataArray(
        module.to_numpy()[None, :] <= number.to_numpy()[:, None], coords=[names, module]
    )
    at = {"name": names}
    size = size.sel(**at)
    x = {k: v.sel(**at) for k, v in limits.items()}
    # Only while the plant is in service: with several investment periods it may be built later or retire.
    here = limits["active"].sel(**at)
    coords, each = [sns, names, module], (here & there).transpose(..., "name", "module")
    name_of = functools.partial(label, comp)
    out = m.add_variables(lower=0, coords=coords, mask=each, name=name_of("p"))
    on = m.add_variables(binary=True, coords=coords, mask=each, name=name_of("status"))
    begun = m.add_variables(
        lower=0, upper=1, coords=coords, mask=each, name=name_of("start_up")
    )

    def rows(name, row, mask=each):
        # A name that starts with the component has PyPSA read the row's shadow prices into its tables, which have
        # no place for a module: the solve then fails.
        m.add_constraints(row, name=name_of(name), mask=mask)

    rows("output", out.sum("module") - p.sel(**at) == 0, here)
    rows("on", on.sum("module") - status.sel(**at) == 0, here)
    rows("starts", begun.sum("module") - start_up.sel(**at) == 0, here)
    rows("least", out - x["least"] * size * on >= 0)
    rows("most", out - x["most"] * size * on <= 0)

    first = DataArray([1.0] + [0.0] * (len(sns) - 1), coords=[sns])
    p_before, on_before = (v.sel(**at) for v in before)
    ran = (DataArray(module.to_numpy(), coords=[module]) <= on_before) & there
    # A plant that is built later has no module that ran before, whatever its inputs say: PyPSA books no stop for it.
    from_start = here.isel(snapshot=0, drop=True)
    ran = ran.transpose("name", "module")
    given = DataArray(np.nan, coords=[names, module])  # the output of each before
    hours = DataArray(window_state.LONG, coords=[names, module])
    for u, state in carried.items():
        its = {"name": u, "module": slice(1, int(number[u]))}
        was, gave, long = state.modules(int(number[u]))
        ran.loc[its], hours.loc[its] = was, long
        if gave is not None:
            given.loc[its] = gave
    ran, given = ran & from_start, given.where(from_start)
    known = given.notnull()
    held = m.add_variables(
        lower=given.fillna(0.0),
        upper=given.where(known, (size * ran).transpose("name", "module")),
        coords=[names, module],
        mask=there,
        name=name_of("p_before"),
    )
    rows(
        "output-before",
        held.sum("module") == p_before,
        from_start & ~known.any("module"),
    )
    was_on = on.shift(snapshot=1) + ran.astype(float) * first
    was_out = out.shift(snapshot=1) + held * first
    kept, ended = on - begun, begun - on + was_on
    rows("start-is-on", begun - on <= 0)
    # Modules that are off are alike, and the plant's rows leave one of them free for each start. So this row, the
    # down time in `_stay` and "on-is-built" are not needed for the right cost: they help the solver.
    rows("start-was-off", begun + was_on <= 1)
    rows("stop", ended >= 0)
    rows("stops", ended.sum("module") - m[f"{comp}-shut_down"].sel(**at) <= 0, here)
    ramp = out - was_out
    rows(
        "ramp-up",
        ramp - x["up"] * size * kept - x["start"] * size * begun <= 0,
        # A module that stood still starts within its limit also where the output of the one that ran is unknown.
        (x["mask_up"] | (x["mask_off"] & (first > 0) & ~ran)) & each,
    )
    rows(
        "ramp-down",
        ramp + x["down"] * size * kept + x["shut"] * size * ended >= 0,
        x["mask_down"] & each,
    )
    _stay(rows, names, times, on, begun, ended, each)
    left = {
        word: DataArray(times[word].loc[names].to_numpy(), coords=[names]) - hours
        for word in ("up", "down")
    }
    hour = DataArray(np.arange(len(sns)), coords=[sns])
    stays_on = ran & (hour < left["up"])
    stays_off = ~ran & (hour < left["down"])
    if bool(stays_on.any()):
        rows("stays-on", on >= 1, (stays_on & each).transpose(*each.dims))
    if bool(stays_off.any()):
        rows("stays-off", on <= 0, (stays_off & each).transpose(*each.dims))
    built = None
    chosen = names[sized.loc[names].to_numpy()]
    if len(chosen):
        built = m.add_variables(
            binary=True,
            coords=[chosen, module],
            mask=there.sel(name=chosen),
            name=name_of("built"),
        )
        rows(
            "built",
            built.sum("module") - m[f"{comp}-n_mod"].sel(name=chosen) == 0,
            None,
        )
        rows(
            "on-is-built",
            on.sel(name=chosen) - built <= 0,
            each.sel(name=chosen),
        )
    _order(rows, on, built, chosen, there, ran | (left["down"] > 0))


def _stay(rows, names, times, on, begun, ended, each) -> None:
    """The minimum up and down time of each module, in PyPSA's form: from the second hour on, over the hours of the
    solve."""
    if on.sizes["snapshot"] < 2:
        return
    later = {"snapshot": slice(1, None)}
    for word, moved, rest in (("up", begun, 1 * on), ("down", ended, 1 - on)):
        for u in names:
            steps = int(times[word][u])
            if steps > 1:
                last = (1 * moved.sel(name=u)).rolling(snapshot=steps).sum()
                row = (last - rest.sel(name=u)).isel(**later)
                rows(f"{word}-time-{u}", row <= 0, each.sel(name=u).isel(**later))


def _order(rows, on, built, chosen, there, moved) -> None:
    """Of two equal modules the earlier is built first and runs at least as many hours. Those that ran before the
    solve are not equal to the others, nor to each other once they ramp; those that must stay off neither."""
    pair = (there & there.shift(module=-1, fill_value=False)).isel(
        module=slice(None, -1)
    )
    idle = (~moved).isel(module=slice(None, -1))
    if not pair.sizes["module"]:
        return
    head = {"module": slice(None, -1)}
    if built is not None:
        row = (built - built.shift(module=-1)).isel(**head)
        rows("built-in-order", row >= 0, pair.sel(name=chosen))
    hours = on.sum("snapshot")
    row = (hours - hours.shift(module=-1)).isel(**head)
    rows("run-in-order", row >= 0, pair & idle)
