"""The losses of lines and transformers in the solve (E1-50).

A loss is c * flow² / size, with ``c`` = resistance times size: a line built twice as large has half the resistance.
The solve sees that curve as straight segments between a few shares of the rating, the same shares for every line, and
the loss is at most what the segments give at the rating of the hour. A segment is linear in flow and size together, so
one solve weighs a larger line against its lower losses, and a plan run again at its sizes has the same losses.

PyPSA's own rows cap the loss below its segments near full load, so no flow was allowed there: with the app's settings
a line stopped at about 95 % of its rating. They count a sized line's loss at the size it has today, and their segments
follow the resistance that PyPSA fills in for a line with a type only during its first solve.
"""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np
import pandas as pd
import xarray as xr

#: The segments end at these shares of the highest rating. They lie at most 0.64 % of the full-load loss above the
#: curve, and less at low load.
ENDS = (0.0, 0.1, 0.22, 0.36, 0.52, 0.68, 0.84, 1.0)
#: How many ends ``_fine_shares`` sets between the first and the last.
FINE = 24


def define_losses(n, sns, component: str, *args, **kwargs) -> None:
    """In place of PyPSA's rows, whose tolerances (``args``, ``kwargs``) say how many segments a line gets."""
    c = n.components[component]
    if n.has_scenarios:
        define_losses.pypsa_original(n, sns, component, *args, **kwargs)
        return
    if c.static.empty or component not in n.passive_branch_components:
        return
    flow, loss = (n.model[f"{component}-{of}"] for of in ("s", "loss"))
    add_rows(n, sns, component, flow, loss)


def add_rows(n, sns, component: str, flow, loss, prefix: str = "") -> None:
    """The rows for these flows and losses, whose branches may be a part of the network's."""
    c = n.components[component]
    for kind, curve, size, ends in _curves(n, c):
        names = curve.index.intersection(flow.indexes["name"])
        if len(names):
            size = None if size is None else size[names]
            _rows(n, sns, c, kind, curve[names], size, ends, flow, loss, prefix)


def at_today(n, component: str) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Per branch the segments of its loss, as slope and what comes off it, at the size it has or else at its largest."""
    c = n.components[component]
    out = {}
    for _kind, curve, size, ends in _curves(n, c):
        for name in curve.index:
            row = c.static.loc[name]
            today = [float(row["s_nom"]), float(row["s_nom_max"])]
            if size is not None:
                today.insert(0, float(size[name]))
            mva = next((x for x in today if x > 0 and np.isfinite(x)), None)
            if mva is None:
                continue
            low, high = ends[name].to_numpy()[:-1], ends[name].to_numpy()[1:]
            out[name] = curve[name] * (low + high), curve[name] * low * high * mva
    return out


def _curves(n, c) -> Iterator[tuple[str, pd.Series, pd.Series | None, pd.DataFrame]]:
    """For ``_rows``: the kind of branch, its curve, its size and its segments."""
    from services.solver import built_rings

    component = c.name
    df = c.static.loc[list(c.active_assets)]
    follows = built_rings.impedance_sizes(n, component)
    sized = [name for name in df.index if name in follows]
    if sized:
        at_size = pd.Series(follows, dtype=float)[sized]
        per_mva = _resistance(c, sized) * at_size
        # Without a size today there is no resistance yet either: that of 1 MVA says it.
        if none := [name for name in sized if not at_size[name] > 0]:
            back = built_rings.give(n, {(component, name): 1.0 for name in none})
            try:
                n.calculate_dependent_values()
                per_mva[none] = _resistance(c, none)
            finally:
                back()
                n.calculate_dependent_values()
        yield "sized", per_mva, None, _shares(sized)
    # The others have one resistance at every size.
    others = df.loc[df.index.difference(sized)]
    chosen = others["s_nom_extendable"].astype(bool)
    fixed, kept = others.index[~chosen], others.index[chosen]
    if len(fixed):
        size = others.loc[fixed, "s_nom"]
        curve = _resistance(c, fixed) * size
        yield "fixed", curve, size, _shares(fixed)
    if len(kept):
        if names := without_a_largest_size(n):
            raise ValueError(largest_size_message(names))
        size = others.loc[kept, "s_nom_max"]
        size = size.where(np.isfinite(size), 0.0)  # no resistance, so no loss
        resistance = _resistance(c, kept)
        curve, shares = resistance * size, _fine_shares(resistance, size)
        yield "kept", curve, size, shares


def _shares(names) -> pd.DataFrame:
    return pd.DataFrame({name: ENDS for name in names})


def _fine_shares(resistance: pd.Series, size: pd.Series) -> pd.DataFrame:
    """For lines that keep their resistance: only the largest size says how far their segments go, and it can be far
    above every flow. So the segments grow by half from one to the next, and lie at most 4.2 % above the loss. The
    first one ends where 0.01 % of the flow is lost, the last but one where all of it would be."""
    out = pd.DataFrame(index=range(FINE + 2), columns=size.index, dtype=float)
    for name, most in size.items():
        if not resistance[name] * most > 0:
            out[name] = np.linspace(0.0, 1.0, FINE + 2)
            continue
        end = min(most, 1.0 / resistance[name])
        start = min(1e-4 / resistance[name], end / 10)
        out[name] = [0.0, *np.geomspace(start, end, FINE) / most, 1.0]
    return out


def without_a_largest_size(n) -> list[str]:
    """The lines whose loss can't be counted: they keep their resistance at every size, and the segments of their loss
    end at the largest one."""
    from services.solver.built_rings import keeps_its_ohms

    df = n.lines.loc[list(n.c.lines.active_assets)]
    open_ended = df["s_nom_extendable"].astype(bool) & ~np.isfinite(df["s_nom_max"])
    return [
        name
        for name in df.index[open_ended & (df["r"] > 0)]
        if keeps_its_ohms(n, ("Line", name))
    ]


def largest_size_message(names: list[str]) -> str:
    from services.solver.margin_flow import quoted

    one = len(names) == 1
    return (
        f"With line losses on, {quoted(names)} {'needs' if one else 'each need'} a “Maximum capacity”, because "
        f"{'it has' if one else 'they have'} no size today and no line type. Enter one, choose a line type or switch "
        "line losses off."
    )


def _resistance(c, names: list[str]) -> pd.Series:
    resistance = c.static.loc[names, "r_pu_eff"].astype(float)
    return resistance.where(np.isfinite(resistance) & (resistance > 0), 0.0)


def _rows(
    n, sns, c, kind: str, curve: pd.Series, size, ends: pd.DataFrame, flow, loss, prefix
) -> None:
    """``curve``: loss times size over the square of the flow, the same at every size. ``size``: None where the solve
    chooses it. ``ends``: where the segments of each branch end, as shares of the size."""
    names = list(curve.index)

    def each(values) -> xr.DataArray:
        array = np.asarray(values, dtype=float)
        return xr.DataArray(array, dims="name", coords={"name": names})

    m = flow.model
    loss, flow = (of.sel(name=names) for of in (loss, flow))
    curve = each(curve)
    pu = c.da.s_max_pu.sel(snapshot=sns, name=names)
    at = xr.DataArray(
        ends[names].to_numpy(), dims=("segment", "name"), coords={"name": names}
    ) * pu.max("snapshot")
    low, high = at.isel(segment=slice(None, -1)), at.isel(segment=slice(1, None))
    slope, less = curve * (low + high), curve * low * high
    most = (slope * pu - less).max("segment")
    there = loss.labels != -1

    def add(name: str, left, share, sign: str, on) -> None:
        """``left`` against ``share`` of the size."""
        name = f"{prefix}losses_{name}_{kind}_{c.name}"
        if size is None:
            m.add_constraints(
                left - share * m[f"{c.name}-s_nom"].sel(name=names),
                sign,
                0.0,
                name=name,
                mask=on,
            )
        else:
            m.add_constraints(left, sign, share * each(size), name=name, mask=on)

    for way, forward in (("forward", 1), ("back", -1)):
        left = loss - forward * slope * flow
        add(way, left, -less, ">=", there & (curve > 0))
    add("most", 1 * loss, most, "<=", there)


def keep_other_flows(accessor) -> None:
    """PyPSA adds the losses of the hours it solved to a table with every hour, which empties the line flows of the
    others: those of the earlier periods or windows. They stay, and so does the flow of a line that has no loss."""
    lines = accessor._n.c.lines.dynamic
    if "Line-loss" not in accessor._n.model.variables:
        keep_other_flows.pypsa_original(accessor)
        return
    before = {end: lines[end].copy() for end in ("p0", "p1")}
    keep_other_flows.pypsa_original(accessor)
    for end, flows in before.items():
        lines[end] = lines[end].fillna(flows)


def solve_kwargs(cfg) -> dict:
    """For a study's own solve: line losses where the project's solve has them. N-1 security solves without."""
    on = getattr(cfg, "transmission_losses", False) and not getattr(
        cfg, "sclopf", False
    )
    if not on:
        return {}
    install()
    return {"transmission_losses": True}


def touches(n, cfg) -> bool:
    """Whether a plan from before E1-50 can differ from today's (``solve_rules``)."""
    return bool(getattr(cfg, "transmission_losses", False)) and any(
        ((df["r"] > 0) | (df["type"] != "")).any() for df in (n.lines, n.transformers)
    )


def install() -> None:
    """Once per process. ``assumptions``, which prepares every solve, calls it at import."""
    from pypsa.optimization import optimize

    own = optimize.define_secant_loss_constraints
    if own is not define_losses:
        define_losses.pypsa_original = own
        optimize.define_secant_loss_constraints = define_losses
        accessor = optimize.OptimizationAccessor
        keep_other_flows.pypsa_original = accessor.post_processing
        accessor.post_processing = keep_other_flows
