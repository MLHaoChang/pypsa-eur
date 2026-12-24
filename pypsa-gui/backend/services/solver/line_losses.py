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

import numpy as np
import xarray as xr

#: The segments end at these shares of the highest rating. They lie at most 0.64 % of the full-load loss above the
#: curve, and less at low load.
ENDS = (0.0, 0.1, 0.22, 0.36, 0.52, 0.68, 0.84, 1.0)


def define_losses(n, sns, component: str, *args, **kwargs) -> None:
    """In place of PyPSA's rows, whose tolerances (``args``, ``kwargs``) say how many segments a line gets."""
    from services.solver.built_rings import impedance_sizes

    c = n.components[component]
    if n.has_scenarios:
        define_losses.pypsa_original(n, sns, component, *args, **kwargs)
        return
    if c.static.empty or component not in n.passive_branch_components:
        return
    df = c.static.loc[list(c.active_assets)]
    follows = impedance_sizes(n, component)
    sized = [name for name in df.index if follows.get(name, 0.0) > 0]
    if sized:
        _rows(n, sns, c, sized, [follows[name] for name in sized], None)
    # The others have one resistance at every size. A sized one of them has room for the flow of its largest size.
    others = df.loc[df.index.difference(sized)]
    if len(others):
        size = others["s_nom_max"].where(others["s_nom_extendable"], others["s_nom"])
        if not np.isfinite(size).all():
            names = ", ".join(size.index[~np.isfinite(size)])
            raise ValueError(
                f"Line losses need a largest size for a sized branch that has none today: {names}."
            )
        _rows(n, sns, c, list(others.index), size, size)


def _rows(n, sns, c, names: list[str], belongs_to, size) -> None:
    """``belongs_to``: the size that the resistance of each branch is for. ``size``: None where the solve chooses it."""

    def each(values) -> xr.DataArray:
        array = np.asarray(values, dtype=float)
        return xr.DataArray(array, dims="name", coords={"name": names})

    m = n.model
    loss, flow = (m[f"{c.name}-{of}"].sel(name=names) for of in ("loss", "s"))
    resistance = c.static.loc[names, "r_pu_eff"].astype(float)
    curve = each(resistance.where(np.isfinite(resistance) & (resistance > 0), 0.0))
    curve = curve * each(belongs_to)
    pu = c.da.s_max_pu.sel(snapshot=sns, name=names)
    at = xr.DataArray(list(ENDS), dims="segment") * pu.max("snapshot")
    low, high = at.isel(segment=slice(None, -1)), at.isel(segment=slice(1, None))
    slope, less = curve * (low + high), curve * low * high
    most = (slope * pu - less).max("segment")
    there = loss.labels != -1

    def add(name: str, left, share, sign: str, on) -> None:
        """``left`` against ``share`` of the size."""
        name = f"losses_{name}_{'sized' if size is None else 'fixed'}_{c.name}"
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
