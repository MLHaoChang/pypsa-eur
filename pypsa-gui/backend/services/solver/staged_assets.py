"""Which assets take part in which investment period (E1-01).

Activity: PyPSA runs an asset in period ``p`` when ``build_year <= p < build_year + lifetime``. The typed
values decide. Two values the app writes must not: a build year nobody typed (0) and a life it filled in
for the yearly cost (`keep_active` for the second; the first is moved in `_apply_modelling_assumptions`).
"""

from __future__ import annotations

import math

import pandas as pd

RULE_ACTIVITY = "typed_years"
VERSION = 1

COMPONENTS = {
    "generators": "Generator",
    "storage_units": "StorageUnit",
    "stores": "Store",
    "links": "Link",
    "lines": "Line",
    "transformers": "Transformer",
}
_NOMINAL = {"stores": "e_nom", "lines": "s_nom", "transformers": "s_nom"}


def periods_of(n) -> list[int]:
    """The investment periods, in order; empty for a network of one period basis."""
    if not isinstance(n.snapshots, pd.MultiIndex):
        return []
    try:
        return sorted(int(p) for p in n.investment_periods)
    except (TypeError, ValueError):
        return []


def _number(value, default: float) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(out) else out


def typed_build_year(df, name) -> float:
    """The typed build year; 0 when nobody typed one (PyPSA's default)."""
    value = (
        _number(df.at[name, "build_year"], 0.0) if "build_year" in df.columns else 0.0
    )
    return value if math.isfinite(value) and value > 0 else 0.0


def keep_active(n, attr: str, names, undo: list) -> None:
    """After a life was filled in for the yearly cost of ``names`` (they had none): move the build year so
    that PyPSA still runs them in every period from their typed build year on. Where the periods span
    more than the filled life, the life is lengthened to reach the last one."""
    periods = periods_of(n)
    if not periods:
        return
    df = getattr(n, attr)
    for name in names:
        start = typed_build_year(df, name)
        served = [p for p in periods if p >= start]
        life = float(df.at[name, "lifetime"])
        if not served or start + life > served[-1]:
            continue
        year = served[-1] - life + 1.0
        if year > served[0]:
            _set(df, attr, "lifetime", name, float(served[-1] - served[0] + 1), undo)
            year = float(served[0])
        _set(df, attr, "build_year", name, year, undo)


def _set(df, attr, column, name, value, undo) -> None:
    undo.append(
        (
            attr,
            column,
            pd.Index([name]),
            pd.Series({name: df.at[name, column]}, dtype=df[column].dtype),
        )
    )
    df.at[name, column] = (
        df[column].dtype.type(value) if column == "build_year" else value
    )


def never_active(n) -> list[dict]:
    """Assets whose typed years touch no period: retired before the first, not built by the last, or built
    and retired between two."""
    periods = periods_of(n)
    out = []
    for attr, cls in COMPONENTS.items() if periods else ():
        df = getattr(n, attr)
        if df.empty or "build_year" not in df.columns:
            continue
        for name in df.index:
            start = typed_build_year(df, name)
            if not start:
                continue
            life = (
                _number(df.at[name, "lifetime"], math.inf)
                if "lifetime" in df.columns
                else math.inf
            )
            if any(start <= p < start + life for p in periods):
                continue
            why = (
                "later"
                if start > periods[-1]
                else "retired"
                if start + life <= periods[0]
                else "between"
            )
            out.append(
                {
                    "component": cls,
                    "name": str(name),
                    "build_year": int(start),
                    "end_year": None if math.isinf(life) else int(start + life),
                    "why": why,
                    "size": _number(df.at[name, _NOMINAL.get(attr, "p_nom")], 0.0),
                }
            )
    return out


def _amount(mwh: float) -> str:
    return f"{mwh:,.0f}" if mwh >= 10 else f"{mwh:.3g}"


def notes(n) -> list[str]:
    """What the reader of a staged plan must know about its assets, one sentence each."""
    periods = periods_of(n)
    out = []
    for a in never_active(n):
        if a["why"] == "later":
            years = f"it is built in {a['build_year']}, after the last period ({periods[-1]})"
        elif a["why"] == "retired":
            years = f"its last year is {a['end_year'] - 1}, before the first period ({periods[0]})"
        else:
            years = f"it runs from {a['build_year']} to {a['end_year'] - 1}, between two periods"
        # Bounds per period build new units of the asset in the periods: only what stands there is left out.
        bounds = (getattr(n, "meta", None) or {}).get("vintage_bounds") or {}
        if a["name"] in (bounds.get(a["component"]) or {}):
            if a["size"] > 0:
                out.append(
                    f"The {_amount(a['size'])} MW{'h' if a['component'] == 'Store' else ''} of {a['name']} "
                    f"already there takes no part in this plan: {years}."
                )
            continue
        out.append(f"{a['name']} takes no part in this plan: {years}.")
    return out


# ── the solve rules (`solve_rules`) ──────────────────────────────────────────


def activity_touches(n, cfg=None) -> bool:
    """An asset that ran before though its typed years reach no period, or whose life the app fills in."""
    periods = periods_of(n)
    if not periods:
        return False
    if never_active(n):
        return True
    fill = _number(getattr(cfg, "default_lifetime", None), 25.0)
    for attr in COMPONENTS:
        df = getattr(n, attr)
        if df.empty or "overnight_cost" not in df.columns:
            continue
        cost = pd.to_numeric(df["overnight_cost"], errors="coerce")
        life = pd.to_numeric(df["lifetime"], errors="coerce")
        for name in df.index[
            cost.notna() & (cost != 0) & (life.isna() | life.map(math.isinf))
        ]:
            start = typed_build_year(df, name)
            before = [start <= p < start + fill for p in periods]
            if not any(before):
                before = [True] * len(
                    periods
                )  # it was moved to the first period, for the whole horizon
            if before != [p >= start for p in periods]:
                return True
    return False
