"""Which assets take part in which investment period, and how storage starts each one (E1-01, E1-02).

Activity: PyPSA runs an asset in period ``p`` when ``build_year <= p < build_year + lifetime``. The typed
values decide. Two values the app writes must not: a build year nobody typed (0) and a life it filled in
for the yearly cost (`keep_active` for the second; the first is moved in `_apply_modelling_assumptions`).

Storage: PyPSA carries the energy content from the last hour of one period into the first of the next,
though the years between are not modelled and the periods stand for different numbers of years. So a
cyclic storage closes its cycle in each period, and any other starts each period with its typed content.
"""

from __future__ import annotations

import math

import pandas as pd

RULE_ACTIVITY, RULE_STORAGE = "typed_years", "storage_per_period"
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
#: component frame -> (cyclic flag, its per-period form, "initial per period" flag, initial content)
STORAGE = {
    "storage_units": (
        "cyclic_state_of_charge",
        "cyclic_state_of_charge_per_period",
        "state_of_charge_initial_per_period",
        "state_of_charge_initial",
    ),
    "stores": ("e_cyclic", "e_cyclic_per_period", "e_initial_per_period", "e_initial"),
}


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


def _unset(df, columns) -> pd.Series:
    """Rows where neither per-period flag was typed."""
    out = pd.Series(True, index=df.index)
    for column in columns:
        if column in df.columns:
            out &= ~df[column].fillna(False).astype(bool)
    return out


def _flag(df, column) -> pd.Series:
    if column not in df.columns:
        return pd.Series(False, index=df.index)
    return df[column].fillna(False).astype(bool)


def storage_per_period(n, undo_actions: list) -> int:
    """Set PyPSA's per-period flag of every storage without one, for this solve; returns how many."""
    count = 0
    if len(periods_of(n)) < 2:
        return count
    for attr, (cyclic, cyclic_pp, initial_pp, _content) in STORAGE.items():
        df = getattr(n, attr)
        if df.empty:
            continue
        rows = _unset(df, (cyclic_pp, initial_pp))
        cycles = _flag(df, cyclic)
        for column, names in (
            (cyclic_pp, df.index[rows & cycles]),
            (initial_pp, df.index[rows & ~cycles]),
        ):
            if len(names):
                undo_actions.append(
                    ("col", attr, column, names, df.loc[names, column].copy())
                )
                df.loc[names, column] = True
                count += len(names)
    return count


def refilled(n) -> list[dict]:
    """Storage that starts each of several periods with a typed content nobody pays for."""
    out = []
    if len(periods_of(n)) < 2:
        return out
    for attr, (cyclic, cyclic_pp, _initial_pp, content) in STORAGE.items():
        df = getattr(n, attr)
        if df.empty or content not in df.columns:
            continue
        starts = ~_flag(df, cyclic) & ~_flag(df, cyclic_pp)
        for name in df.index[starts]:
            mwh = _number(df.at[name, content], 0.0)
            if mwh > 0:
                out.append(
                    {"component": COMPONENTS[attr], "name": str(name), "mwh": mwh}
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
    for a in refilled(n):
        out.append(
            f"{a['name']} starts each period with {_amount(a['mwh'])} MWh that nobody pays for."
        )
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


def storage_touches(n, cfg=None) -> bool:
    if len(periods_of(n)) < 2:
        return False
    return any(
        not df.empty and bool(_unset(df, flags[1:3]).any())
        for df, flags in ((getattr(n, attr), flags) for attr, flags in STORAGE.items())
    )
