"""A line with losses can be loaded up to its rating (E1-50).

PyPSA describes the loss of a line by straight segments that lie on or above the true curve, but caps the loss at the
true one at full load. Near full load the segments lie above that cap, so no flow was allowed there: with the app's
settings a line stopped at about 95 % of its rating. The cap is now the value of the segments themselves at the
rating of the hour.

A line that the solve sizes loses less the larger it is built: at twice the size, half as much for the same flow. PyPSA
counts the loss at the size it has today. With ``c`` = resistance times size, which stays the same, the loss is
c * flow² / size. A segment of that curve is linear in flow and size together, so one solve weighs a larger line against
its lower loss, with no search.
"""

from __future__ import annotations

import numpy as np
import xarray as xr
from numpy import maximum

#: Segments from no load to the rating of a sized line. They lie at most 1 / (4 * SEGMENTS²) of the full-load loss
#: above the curve.
SEGMENTS = 10


def define_secant_losses(n, sns, component: str, *args, **kwargs) -> None:
    """PyPSA's own rows, with the cap at what its segments give at the rating of the hour."""
    define_secant_losses.pypsa_original(n, sns, component, *args, **kwargs)
    rows = n.model.constraints
    if f"{component}-loss_upper" not in rows:
        return
    c = n.components[component]
    largest = c.da.s_nom_max.where(c.da.s_nom_extendable, c.da.s_nom)
    s_max_pu = c.da.s_max_pu.sel(snapshot=sns)
    rating = largest * s_max_pu
    # One row per segment: loss + slope * flow >= offset. "neg" has the same slopes with the other sign.
    segments, cap = (
        rows[f"{component}-loss_secants-pos"],
        rows[f"{component}-loss_upper"],
    )
    slope = segments.coeffs.isel(_term=1, drop=True)
    there = (slope * rating + segments.rhs).max("secant")
    cap.rhs = maximum(cap.rhs, there.reindex_like(cap.rhs)).transpose(*cap.rhs.dims)
    _by_size(n, c, s_max_pu)


def _by_size(n, c, s_max_pu) -> None:
    """Of the sized branches, rows in flow and size in place of PyPSA's."""
    from services.solver.built_rings import impedance_sizes

    sizes = impedance_sizes(n, c.name)
    names = [
        name
        for name in c.active_assets
        if sizes.get(name, 0.0) > 0 and float(c.static.at[name, "r_pu_eff"]) > 0
    ]
    if not names:
        return
    m = n.model
    for part in ("loss_upper", "loss_secants-pos", "loss_secants-neg"):
        old = m.constraints[f"{c.name}-{part}"]
        keep = (old.labels != -1) & ~old.labels["name"].isin(names)
        lhs, rhs = old.lhs, old.rhs
        m.remove_constraints(f"{c.name}-{part}")
        sign = "<=" if part == "loss_upper" else ">="
        m.add_constraints(lhs, sign, rhs, name=f"{c.name}-{part}", mask=keep)
    index = xr.DataArray(names, dims="name", coords={"name": names})
    per_size = index.copy(
        data=[float(c.static.at[k, "r_pu_eff"]) * sizes[k] for k in names]
    )
    pu = s_max_pu.sel(name=names)
    top = pu.max("snapshot")
    ends = xr.DataArray(np.linspace(0.0, 1.0, SEGMENTS + 1), dims="segment")
    low = ends.isel(segment=slice(None, -1)) * top
    high = ends.isel(segment=slice(1, None)) * top
    loss, flow, size = (
        m[f"{c.name}-{v}"].sel(name=names) for v in ("loss", "s", "s_nom")
    )
    there = m[f"{c.name}-loss"].labels.sel(name=names) != -1
    for way, sign in (("forward", 1), ("back", -1)):
        m.add_constraints(
            loss - sign * per_size * (low + high) * flow + per_size * low * high * size
            >= 0,
            name=f"loss_by_size_{way}_{c.name}",
            mask=there,
        )
    most = per_size * ((low + high) * pu - low * high).max("segment")
    m.add_constraints(
        loss - most * size <= 0, name=f"loss_by_size_most_{c.name}", mask=there
    )


def touches(n, cfg) -> bool:
    """Whether a plan from before E1-50 can differ from today's (``solve_rules``)."""
    return bool(getattr(cfg, "transmission_losses", False)) and any(
        ((df["r"] > 0) | (df["type"] != "")).any() for df in (n.lines, n.transformers)
    )


def install() -> None:
    """Once per process. ``assumptions``, which gives every solve its loss settings, calls it at import."""
    from pypsa.optimization import optimize

    own = optimize.define_secant_loss_constraints
    if own is not define_secant_losses:
        define_secant_losses.pypsa_original = own
        optimize.define_secant_loss_constraints = define_secant_losses
