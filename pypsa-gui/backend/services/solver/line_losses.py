"""A line with losses can be loaded up to its rating (E1-50).

PyPSA describes the loss of a line by straight segments that lie on or above the true curve, but caps the loss at the
true one at full load. Near full load the segments lie above that cap, so no flow was allowed there: with the app's
settings a line stopped at about 95 % of its rating. The cap is now the value of the segments themselves at the
rating of the hour.
"""

from __future__ import annotations

from numpy import maximum


def define_secant_losses(n, sns, component: str, *args, **kwargs) -> None:
    """PyPSA's own rows, with the cap at what its segments give at the rating of the hour."""
    define_secant_losses.pypsa_original(n, sns, component, *args, **kwargs)
    rows = n.model.constraints
    if f"{component}-loss_upper" not in rows:
        return
    c = n.components[component]
    largest = c.da.s_nom_max.where(c.da.s_nom_extendable, c.da.s_nom)
    rating = largest * c.da.s_max_pu.sel(snapshot=sns)
    # One row per segment: loss + slope * flow >= offset. "neg" has the same slopes with the other sign.
    segments, cap = (
        rows[f"{component}-loss_secants-pos"],
        rows[f"{component}-loss_upper"],
    )
    slope = segments.coeffs.isel(_term=1, drop=True)
    there = (slope * rating + segments.rhs).max("secant")
    cap.rhs = maximum(cap.rhs, there.reindex_like(cap.rhs)).transpose(*cap.rhs.dims)


def touches(n, cfg) -> bool:
    """Whether a plan from before E1-50 can differ from today's (``solve_rules``)."""
    return bool(getattr(cfg, "transmission_losses", False)) and any(
        (df["r"] > 0).any() for df in (n.lines, n.transformers)
    )


def install() -> None:
    """Once per process. ``assumptions``, which gives every solve its loss settings, calls it at import."""
    from pypsa.optimization import optimize

    own = optimize.define_secant_loss_constraints
    if own is not define_secant_losses:
        define_secant_losses.pypsa_original = own
        optimize.define_secant_loss_constraints = define_secant_losses
