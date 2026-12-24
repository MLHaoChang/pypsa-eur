"""
Multi-investment-period weighting helpers — the single home for the
`investment_period_weightings.years` lookup that scales per-period quantities
into horizon totals.

Background: `n.statistics()` (and the per-period cost/energy roll-ups) return
values weighted by `snapshot_weightings` but NOT by
`investment_period_weightings.years`. To turn a per-period number into the
user-facing horizon total you multiply each period's value by that period's
`years` (e.g. a 2026+2031 horizon with years=5+5 is otherwise ~5× too small).

This logic was previously a verbatim-triplicated nested closure
(`_years_for_period`) plus an inline `{period: years}` build loop scattered
across the results endpoints. Collapsing it here keeps the weighting basis in
ONE place so a fix (or a PyPSA API change to `investment_period_weightings`)
lands once.

LEAF module: imports only stdlib + pandas. Must never import `routers.*` or
other `services.*` so anything can depend on it without a cycle.

What is intentionally NOT here (it is domain logic that legitimately differs
per caller, not mechanical lookup): the cost-vs-energy weighting-column choice
(`snapshot_weightings["objective"]` for cost vs `["generators"]` for energy —
see `routers/compare.py::_build_snapshot_weights`), and the INTENSIVE-metric
carve-out (capacity_factor / market_value are period-weighted-AVERAGED, not
years-scaled). Those stay with their callers.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from contextlib import contextmanager
from typing import Any

import pandas as pd


def is_multi_period(n) -> bool:
    """True when the network's snapshots are a (period, timestep) MultiIndex."""
    return isinstance(getattr(n, "snapshots", None), pd.MultiIndex)


def period_years_map(n) -> dict:
    """
    `{period -> investment_period_weightings.years}` for a multi-period network.

    Keys are coerced to int (PyPSA's year convention) with a fall-back to the
    raw key if coercion fails; NaN year values collapse to 1.0. Returns an
    EMPTY dict for flat networks or on any error — callers treat "no map" as
    "every period weighs 1.0" (see `years_for_period`).
    """
    out: dict = {}
    if not is_multi_period(n):
        return out
    try:
        ipw = n.investment_period_weightings
        if "years" in ipw.columns:
            for p, y in ipw["years"].items():
                yv = float(y) if y == y else 1.0  # NaN (y != y) -> 1.0
                try:
                    out[int(p)] = yv
                except (TypeError, ValueError):
                    out[p] = yv
    except Exception:
        return {}
    return out


def years_for_period(years_map: dict, p: Any) -> float:
    """
    `years_map[p]` with int-coercion of the key, falling back to 1.0 when the
    period is unknown or the map is empty (flat network). Pair with
    `period_years_map(n)`.
    """
    if not years_map:
        return 1.0
    try:
        return years_map.get(int(p), 1.0)
    except (TypeError, ValueError):
        return years_map.get(p, 1.0)


def snapshot_weights(n, column: str = "objective", sns=None) -> pd.Series:
    """
    Σ-weight per snapshot = ``snapshot_weightings[column]`` × that snapshot's
    ``investment_period_weightings.years``.

    ``sns`` defaults to ``n.snapshots`` but may be an explicit SUBSET of them.
    That matters for the solver: myopic foresight and the SCLOPF path weight
    only the snapshots the current LP actually spans
    (``sns[period_level == current_period]``), and silently substituting the
    full horizon there would inflate every reported cost.

    This is THE weighting basis for turning per-snapshot quantities into
    horizon totals. Getting it wrong is the "~5× too small" bug class this
    module exists to prevent: `snapshot_weightings` alone omits the per-period
    years multiplier, so a 2026+2031 horizon with years=5+5 under-reports by 5×.

    ``column`` stays a caller parameter because the cost-vs-energy choice is
    domain logic, not mechanical lookup (see the module docstring):
      * ``"objective"`` — COST quantities (OPEX, revenue, CAPEX commitment).
      * ``"generators"`` — ENERGY quantities (dispatch GWh, served load,
        emissions). This is the column PyPSA's ``n.statistics()`` and the
        Results-tab energy KPIs use; summing energy on the ``objective``
        column diverges from the Results tab whenever the two differ (e.g.
        representative-week runs).

    Degrades in three steps so a malformed netcdf can't take a view down:
    requested column → ``"objective"`` → 1.0 per snapshot. A flat network
    returns the unscaled snapshot weights.
    """
    if sns is None:
        sns = getattr(n, "snapshots", None)
    if sns is None:
        return pd.Series(dtype=float)
    try:
        sw = n.snapshot_weightings.loc[sns, column].astype(float)
    except Exception:
        # Requested column missing (e.g. an older netcdf with no "generators"
        # column) — fall back to "objective" before the all-1.0 last resort so
        # a representative-week weighting isn't silently dropped.
        try:
            sw = n.snapshot_weightings.loc[sns, "objective"].astype(float)
        except Exception:
            sw = pd.Series(1.0, index=sns, dtype=float)
    if not isinstance(sns, pd.MultiIndex):
        return sw
    years_map = period_years_map(n)
    if not years_map:
        return sw
    try:
        years_s = pd.Series(
            [years_for_period(years_map, p) for p in sns.get_level_values(0)],
            index=sns, dtype=float,
        )
        return sw * years_s
    except Exception:
        return sw


def is_period_only(x: Any) -> bool:
    """
    True when `x` is a bare period/year key (e.g. `2025`) rather than a real
    component/carrier label. PyPSA's multi-period `n.statistics()` sometimes
    emits per-period TOTAL rows alongside the `(period, component, carrier)`
    breakdown; those show up as bare integer years and must be skipped so they
    don't leak into per-component buckets as a spurious "2025" entry.
    """
    s = str(x).strip()
    return s.isdigit() and 1900 <= int(s) <= 2200


#: The frames with a build year and a lifetime.
_BUILT_FRAMES = ("generators", "storage_units", "stores", "links", "lines", "transformers")


def _years(values: pd.Series) -> pd.Series:
    return pd.to_numeric(values, errors="coerce").astype(float)


def _service(df: pd.DataFrame, first) -> tuple[pd.Series, pd.Series, pd.Series]:
    """``(from, life, assumed)`` of each row: an asset without an entered build year (0, negative, empty or not a
    number) is in service from the first period, ``assumed`` says which. A lifetime of theirs that is not above
    0 is none entered."""
    by = _years(df["build_year"])
    life = _years(df["lifetime"]) if "lifetime" in df.columns else pd.Series(math.inf, index=df.index)
    assumed = ~((by > 0) & (by < math.inf))
    return by.mask(assumed, float(first)), life.mask(assumed & ~(life > 0), math.inf), assumed


def in_service(df: pd.DataFrame, period, first) -> pd.Series:
    """Which rows of a component frame are in service in ``period`` by their build year and lifetime. ``first`` is
    the plan's first period, from which an asset without a build year is in service (E1-47)."""
    start, life, _ = _service(df, first)
    return (start <= period) & (period < start + life)


def active_assets(n, component: str, period=None) -> pd.Series:
    """PyPSA's ``get_active_assets`` as the solve applies it: an asset without a build year counts from the first
    period on. Its own takes the year 0 as entered, so one with a lifetime of 25 years is in service in no period
    after the year 25."""
    c = n.components[component]
    active = c.get_active_assets(period)
    if period is None or "build_year" not in c.static.columns or c.static.empty or not len(n.investment_periods):
        return active
    on = c.static["active"].astype(bool) if "active" in c.static.columns else True
    return in_service(c.static, period, min(n.investment_periods)) & on


def without_entered_life(n) -> dict[str, pd.Index]:
    """``{frame: names}`` of the assets with no lifetime entered. Asked before the project's default lifetime is
    filled in (`fill_periodized_cost_defaults`), for `assume_build_years`."""
    out = {}
    for frame in _BUILT_FRAMES:
        df = getattr(n, frame, None)
        if df is not None and not df.empty and "lifetime" in df.columns:
            life = _years(df["lifetime"])
            out[frame] = df.index[~((life > 0) & (life < math.inf))]
    return out


def _in_no_period(n, no_life: Mapping[str, pd.Index] | None = None):
    """``(frame, names)`` of the assets that PyPSA's own rule has in service in no period though they are: those
    without a build year, and those built by the last period whose lifetime is only the project's default."""
    periods = [int(p) for p in n.investment_periods] if is_multi_period(n) else []
    for frame in _BUILT_FRAMES if periods else ():
        df = getattr(n, frame, None)
        if df is None or df.empty or "build_year" not in df.columns:
            continue
        by = _years(df["build_year"])
        end = by + (_years(df["lifetime"]) if "lifetime" in df.columns else math.inf)
        seen = pd.Series(False, index=df.index)
        for p in periods:
            seen |= (by <= p) & (p < end)
        default = df.index.isin((no_life or {}).get(frame, ()))
        names = df.index[(_service(df, min(periods))[2] | (default & (by <= max(periods)))) & ~seen]
        if len(names):
            yield frame, names


def assume_build_years(n, no_life: Mapping[str, pd.Index] | None = None) -> tuple[list[tuple], list[dict]]:
    """Write the first period as the build year of each asset that is in service and that PyPSA would leave out of
    every period (`_in_no_period`). For the length of a solve, or on a private copy: PyPSA's own functions read the
    columns.

    ``no_life`` (`without_entered_life`, asked before the fill) names the assets whose lifetime is the project's
    default: that one sets the yearly cost and does not end their service.

    Returns ``(undo, assumed)``: the solve's ``("col", frame, column, names, originals)`` entries, and one
    ``{"frame", "name", "from", "until"}`` per asset without a build year (``until`` None: it is not retired)."""
    undo: list[tuple] = []
    assumed: list[dict] = []
    for frame, names in list(_in_no_period(n, no_life)):
        df = getattr(n, frame)
        first, last = min(n.investment_periods), max(n.investment_periods)
        rows = df.loc[names]
        no_year = _service(rows, first)[2]
        undo.append(("col", frame, "build_year", names, rows["build_year"].copy()))
        life = _service(rows, first)[1]
        default = names.intersection((no_life or {}).get(frame, names[:0]))
        life[default] = life[default].clip(lower=float(last - first + 1))
        df.loc[names, "build_year"] = int(first)
        if "lifetime" in df.columns:
            undo.append(("col", frame, "lifetime", names, rows["lifetime"].copy()))
            df.loc[names, "lifetime"] = life
        assumed += [{
            "frame": frame, "name": name, "from": int(first),
            "until": None if name in default or not math.isfinite(life[name]) else first + life[name],
        } for name in names if no_year[name]]
    return undo, assumed


def assumed_years(n) -> list[dict]:
    """The assets without a build year whose lifetime matters: `assume_build_years`' answer, with nothing written."""
    out = []
    for frame, names in _in_no_period(n):
        first = min(n.investment_periods)
        life = _service(getattr(n, frame).loc[names], first)[1]
        out += [{"frame": frame, "name": str(name), "from": int(first), "until": first + life[name]}
                for name in names if math.isfinite(life[name])]
    return out


def left_out(n, periods=None) -> list[dict]:
    """The assets whose entered build year and lifetime put them in service in none of the investment periods: they
    take no part in the solve. ``{"frame", "name", "build_year", "until", "why"}`` with ``why`` "later" (built after
    the last period), "retired" (before the first) or "between" (two periods)."""
    periods = sorted(int(p) for p in (n.investment_periods if periods is None else periods))
    out: list[dict] = []
    for frame in _BUILT_FRAMES if periods else ():
        df = getattr(n, frame, None)
        if df is None or df.empty or "build_year" not in df.columns:
            continue
        by, life, none_entered = _service(df, periods[0])
        life = life.where(life > 0, math.inf)
        seen = none_entered.copy()
        for p in periods:
            seen |= (by <= p) & (p < by + life)
        for name in df.index[~seen]:
            end = by[name] + life[name]
            why = "later" if by[name] > periods[-1] else "retired" if end <= periods[0] else "between"
            out.append({"frame": frame, "name": str(name), "build_year": int(by[name]), "until": end, "why": why})
    return out


def retired_within_plan(n, periods=None) -> bool:
    """Whether an asset without a build year has a lifetime that ends before the last period."""
    periods = [int(p) for p in (n.investment_periods if periods is None else periods)]
    for frame in _BUILT_FRAMES if periods else ():
        df = getattr(n, frame, None)
        if df is not None and not df.empty and "build_year" in df.columns:
            start, life, none_entered = _service(df, min(periods))
            if (none_entered & (start + life <= max(periods))).any():
                return True
    return False


def static_private_copy(n):
    """
    A copy of `n` whose static (per-asset) frames are its own and whose time
    series and solver model are `n`'s, shared by reference.

    `copy.deepcopy` with a memo that maps every dynamic frame and `n._model`
    to itself: those are reused as they are, everything else is copied. A
    full `n.copy()` also copies every time series, which costs a sizeable
    fraction of a `n.statistics()` call on a year-long network; this costs
    only the static frames. The copy must never write a shared frame.
    """
    import copy

    memo: dict[int, object] = {}
    for component in n.components:
        for frame in component.dynamic.values():
            memo[id(frame)] = frame
    model = getattr(n, "_model", None)
    if model is not None:
        memo[id(model)] = model
    return copy.deepcopy(n, memo)


@contextmanager
def assumed_years_view(n):
    """``n`` for PyPSA's own functions (statistics, activity masks): a private copy with the first period written in
    where an asset has no build year and needs one, else ``n`` as it is. ``n`` itself is never changed."""
    if next(_in_no_period(n), None) is None:
        yield n
        return
    view = static_private_copy(n)
    assume_build_years(view)
    yield view


def active_period_years(n, component_class: str) -> pd.DataFrame | None:
    """
    Years each asset of ``component_class`` is charged fixed cost for, per
    investment period: ``years[p]`` where PyPSA considers the asset active in
    ``p`` (`active_assets`, i.e. ``build_year <= p < build_year +
    lifetime``), else 0. Index = asset names, columns = periods.

    Returns ``None`` on a flat network, where activity has no period to apply
    to and every asset is charged once.

    This is the rule the LP uses (it multiplies each extendable's capacity
    cost by its per-period activity) and the rule PyPSA's statistics use for
    `cost_breakdown`'s installed CAPEX. Every surface that turns an annual
    fixed cost into a horizon figure uses it, so an asset retired after its
    first period is not charged for the rest of the horizon on one tab and
    only for its life on another.
    """
    if not is_multi_period(n):
        return None
    static = n.c[component_class].static
    years_map = period_years_map(n)
    periods = [p for p in n.investment_periods]
    out = pd.DataFrame(0.0, index=static.index, columns=periods)
    for p in periods:
        active = active_assets(n, component_class, p).reindex(static.index).fillna(False).astype(bool)
        out.loc[active, p] = years_for_period(years_map, p)
    return out
