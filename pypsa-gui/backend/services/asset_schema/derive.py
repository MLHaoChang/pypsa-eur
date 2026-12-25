"""
PyPSA's cost columns, derived from an asset's investment parts.

For a composite asset (`schema.COMPOSITE`) this is the one place its annual `capital_cost` comes from:

    capital_cost = sum over parts of  overnight x scale x annuity(rate, part lifetime)
    (scale: the part's `scale_by` column, `max_hours` for a battery's energy part, `length` for a line)
    fom_cost     = sum over parts of  overnight x scale x fom_share
    lifetime     = the longest part's lifetime (the part that retires the asset; shorter parts are replacements)
    overnight_cost = NaN

`overnight_cost` stays empty on purpose: when it is set, PyPSA 1.1.2 annuitises it over the single `lifetime`
and ignores `capital_cost` (`pypsa.costs.periodized_cost`), which would charge a battery's inverter over the
storage block's life. The annuity is `periodized_costs._annuity`, the GUI's one annuity.

`capital_cost` is ANNUAL here, like every `capital_cost` the GUI stores; the solve-time fill
(`periodized_costs.fill_periodized_cost_defaults`) re-derives it with the discount rate in force and then scales
it to the modelled horizon.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from services.asset_schema.schema import CLASS_ATTR, composite_parts, part_columns
from services.solver.periodized_costs import Rates, _annuity


def class_label(component_class: str) -> str:
    """The class in the user's words, as the edit card names it (`frontend/src/utils/componentLabels.ts`)."""
    return "Storage" if component_class == "StorageUnit" else component_class


def number(v: Any) -> float | None:
    """A finite-or-inf float, or None for a missing or NaN value."""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def has_parts(component_class: str, values: Mapping[str, Any]) -> bool:
    """True when `values` prices at least one part of a composite class."""
    return any(number(values.get(p.column("overnight"))) is not None for p in composite_parts(component_class))


def owned_columns(component_class: str) -> tuple[str, ...]:
    """The PyPSA columns `derive_composite` writes on a priced row, so a write of one is re-derived away. The
    asset's `lifetime` is owned only when every part has a lifetime of its own; a Line's per-km part takes the
    asset's lifetime, so there it is an input."""
    specs = composite_parts(component_class)
    if not specs:
        return ()
    cols = ("capital_cost", "fom_cost", "overnight_cost")
    return cols + ("lifetime",) if all(spec.own_lifetime for spec in specs) else cols


def part_scales(component_class: str, row: Mapping[str, Any]) -> dict[str, float]:
    """The column each part of a class is scaled by (`max_hours`, `length`), read from `row`."""
    out: dict[str, float] = {}
    for spec in composite_parts(component_class):
        if spec.scale_by:
            v = number(row.get(spec.scale_by))
            out[spec.scale_by] = 1.0 if v is None else v
    return out


def derive_composite(component_class: str, parts: Mapping[str, Any], *, discount_rate: float,
                     max_hours: float | None = None,
                     scales: Mapping[str, float] | None = None,
                     asset_lifetime: Any = None) -> dict[str, float]:
    """
    The derived PyPSA columns of a composite asset. Refuses a priced part without a lifetime. `scales` maps
    each part's `scale_by` column to its value (`part_scales`); `max_hours` is the battery's shorthand for it.
    A missing scale counts as 1. `asset_lifetime` is the lifetime of a part without one of its own.
    """
    specs = composite_parts(component_class)
    if not specs:
        raise ValueError(f"{component_class} has no composite investment parts")
    scales = {k: float(v) for k, v in (scales or {}).items()}
    if max_hours is not None:
        scales.setdefault("max_hours", float(max_hours))
    capital = fom = 0.0
    lifetimes: list[float] = []
    for spec in specs:
        overnight = number(parts.get(spec.column("overnight")))
        if overnight is None:
            continue
        life = number(parts.get(spec.column("lifetime")) if spec.own_lifetime else asset_lifetime)
        if life is None or not math.isfinite(life) or life <= 0:
            raise ValueError(f"{class_label(component_class)} {spec.name} part is priced but has no lifetime")
        share = number(parts.get(spec.column("fom_share"))) or 0.0
        per_unit = overnight * (scales.get(spec.scale_by, 1.0) if spec.scale_by else 1.0)
        capital += per_unit * _annuity(float(discount_rate), life)
        fom += per_unit * share
        lifetimes.append(life)
    if not lifetimes:
        raise ValueError(f"{component_class} has no priced investment part")
    return {"capital_cost": capital, "fom_cost": fom, "lifetime": max(lifetimes),
            "overnight_cost": float("nan")}


def split_parts(component_class: str, kwargs: dict) -> tuple[dict, dict]:
    """Separate a composite class's part fields from the PyPSA kwargs (the catalog whitelist would drop them)."""
    cols = set(part_columns(component_class))
    parts = {k: v for k, v in kwargs.items() if k in cols}
    rest = {k: v for k, v in kwargs.items() if k not in cols}
    return rest, parts


def effective_discount_rate(asset_rate: Any, project: Rates | float) -> float:
    """The rate that annuitises an asset: its own when it has one, else the project's. `Rates` makes the nominal
    rate real; a float says both are used as they are (inside a fill, or a study that states a real rate)."""
    r = number(asset_rate)
    if isinstance(project, Rates):
        return project.real(r)
    return r if r is not None else float(project)


def apply_parts(n, component_class: str, name: str, parts: Mapping[str, Any], *, discount_rate: float) -> None:
    """
    Write a composite asset's parts and its derived columns onto an existing row. When `parts` prices nothing,
    its lifetimes and FOM shares are kept for the price to come and no cost column is touched, so an asset typed
    the old way (a bare `capital_cost`) keeps its costs.
    """
    df = getattr(n, CLASS_ATTR[component_class])
    current = {c: df.at[name, c] for c in part_columns(component_class) if c in df.columns}
    merged = {**current, **{k: v for k, v in parts.items()}}
    if not has_parts(component_class, merged):
        _write_parts(df, name, {c: v for c, v in merged.items() if number(v) is not None})
        return
    asset_lifetime = df.at[name, "lifetime"] if "lifetime" in df.columns else None
    derived = derive_composite(component_class, merged, scales=part_scales(component_class, df.loc[name]),
                               discount_rate=discount_rate, asset_lifetime=asset_lifetime)
    _write_parts(df, name, {c: merged.get(c) for c in part_columns(component_class)})
    for col, v in derived.items():
        df.at[name, col] = v


def _write_parts(df, name: str, parts: Mapping[str, Any]) -> None:
    for col, value in parts.items():
        v = number(value)
        if col not in df.columns:
            df[col] = float("nan")
        df.at[name, col] = float("nan") if v is None else v


def upfront_zero_beside_yearly(row) -> bool:
    """An upfront cost of 0 beside a yearly cost: the solve takes the 0 and ignores the yearly cost."""
    return number(row.get("overnight_cost")) == 0 and bool(number(row.get("capital_cost")))


def scale_purchase_cost(n, component_class: str, name: str, factor: float, *, discount_rate: float) -> bool:
    """
    Multiply an asset's purchase cost by `factor` where the solve reads it; False when it has none. A priced
    composite asset moves each part's upfront cost, and its FOM share / `factor` so its fixed O&M stays put. A plain
    asset moves `overnight_cost` and `capital_cost` together, since the solve ignores the second beside the first:
    an upfront cost of 0 counts too, so nothing moves then.
    """
    df = getattr(n, CLASS_ATTR[component_class])
    row = df.loc[name]
    if has_parts(component_class, row):
        parts: dict[str, float] = {}
        for spec in composite_parts(component_class):
            overnight = number(row.get(spec.column("overnight")))
            if overnight is None:
                continue
            parts[spec.column("overnight")] = overnight * factor
            share = number(row.get(spec.column("fom_share")))
            if share:
                parts[spec.column("fom_share")] = share / factor
        apply_parts(n, component_class, name, parts, discount_rate=discount_rate)
        return any(parts.get(s.column("overnight")) for s in composite_parts(component_class))
    if number(row.get("overnight_cost")) == 0:
        return False
    moved = False
    for col in ("capital_cost", "overnight_cost"):
        value = number(row.get(col))
        if value:
            df.at[name, col] = value * factor
            moved = True
    return moved
