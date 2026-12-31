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
from contextlib import contextmanager
from typing import Any

import pandas as pd


def is_multi_period(n) -> bool:
    """True when the network's snapshots are a (period, timestep) MultiIndex."""
    return isinstance(getattr(n, "snapshots", None), pd.MultiIndex)


def stage_count(n) -> int:
    """How many investment periods the network is solved over: 0 for one without periods (a plain time index), else
    their number, 1 included. PyPSA declares the periods of a two-level index itself; where an index has two levels
    and no period is declared, its first level is counted, so this is above 0 exactly where `is_multi_period` holds.

    The one place a guard asks whether a study has periods to deal with; whether the periods change what is in
    service is `has_stages`."""
    periods = len(getattr(n, "investment_periods", ()))
    if periods or not is_multi_period(n):
        return periods
    return int(n.snapshots.get_level_values(0).nunique())


def has_stages(n) -> bool:
    """
    True when the network's investment periods change what is in service, whatever the
    solver settings say: more than one period, or a single one in which some part that is
    switched on is not in service.
    """
    periods = list(n.investment_periods)
    if len(periods) != 1:
        return bool(periods) or is_multi_period(n)
    for name in ("Generator", "Line", "Link", "Transformer", "StorageUnit", "Store"):
        c = n.c[name]
        if not c.static.empty and (c.get_active_assets() & ~active_assets(n, name, periods[0])).any():
            return True
    return False


def branches_change(n) -> bool:
    """Whether a line or transformer is in service in one investment period and not in another."""
    for name in ("Line", "Transformer"):
        if n.c[name].static.empty:
            continue
        per_period = [active_assets(n, name, period) for period in n.investment_periods]
        if any((now != per_period[0]).any() for now in per_period[1:]):
            return True
    return False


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


def in_the_run(static: pd.DataFrame) -> pd.DataFrame:
    """
    The rows of a component table the solve takes in: a part switched off
    (``active`` False) carries nothing and costs nothing, so no total counts it.
    A table without the column, or a blank in it, is in the run.
    """
    if "active" not in static.columns:
        return static
    return static[static["active"].fillna(True).astype(bool)]


def years_in_service(n, component_class: str) -> pd.Series:
    """
    Years each asset pays its fixed cost for over the horizon: the sum of
    `active_period_years`; on a flat network 1, and 0 for a switched-off part.
    """
    table = active_period_years(n, component_class)
    if table is not None:
        return table.sum(axis=1)
    static = n.c[component_class].static
    return pd.Series(static.index.isin(in_the_run(static).index).astype(float), index=static.index)


#: The frames with a build year and a lifetime.
_BUILT_FRAMES = ("generators", "storage_units", "stores", "links", "lines", "transformers")


def _years(values: pd.Series) -> pd.Series:
    return pd.to_numeric(values, errors="coerce").astype(float)


#: The years an asset without a lifetime is in service for, unless the project's settings say otherwise
#: (`SolverConfig.default_lifetime`).
ASSUMED_LIFE = 25.0
#: Where a solve keeps the years it assumed, for the readers of its results (`assumed_life`).
ASSUMED_LIFE_KEY = "assumed_lifetime"


def assumed_life(n, cfg=None) -> float:
    """The years an asset with an upfront cost and no entered lifetime is in service for: the setting of ``cfg`` before
    a solve; without ``cfg`` what the solve behind ``n``'s results assumed."""
    if cfg is None:
        held = (getattr(n, "meta", None) or {}).get(ASSUMED_LIFE_KEY)
    else:
        held = getattr(cfg, "default_lifetime", None)
    try:
        years = float(held)
    except (TypeError, ValueError, OverflowError):
        return ASSUMED_LIFE
    return years if 0 < years < math.inf else ASSUMED_LIFE


def life_is_assumed(df: pd.DataFrame) -> pd.Series:
    """Which rows of a component frame have an upfront cost and no entered lifetime (empty, endless, or not above 0).
    The solve fills in the assumed one for exactly these (`periodized_costs._fill_overnight_defaults`)."""
    if "overnight_cost" not in df.columns or "lifetime" not in df.columns:
        return pd.Series(False, index=df.index)
    cost = _years(df["overnight_cost"])
    life = _years(df["lifetime"])
    return cost.notna() & (cost != 0) & ~((life > 0) & (life < math.inf))


def _service(df: pd.DataFrame, first, assumed_years: float) -> tuple[pd.Series, pd.Series, pd.Series]:
    """``(from, life, assumed)`` of each row: an asset without an entered build year (0, negative, empty or not a
    number) is in service from the first period, ``assumed`` says which. A lifetime that is empty or not above 0 is
    none entered: the asset has ``assumed_years`` where the solve assumes them (`life_is_assumed`), else no end."""
    by = _years(df["build_year"])
    life = _years(df["lifetime"]) if "lifetime" in df.columns else pd.Series(math.inf, index=df.index)
    life = life.where(life > 0, math.inf).mask(life_is_assumed(df), assumed_years)
    assumed = ~((by > 0) & (by < math.inf))
    return by.mask(assumed, float(first)), life, assumed


def in_service(df: pd.DataFrame, period, first, assumed_years: float) -> pd.Series:
    """Which rows of a component frame are in service in ``period`` by their build year and lifetime. ``first`` is
    the plan's first period, from which an asset without a build year is in service (E1-47); ``assumed_years``
    (`assumed_life`) is how long one is whose lifetime the solve assumes (E1-49)."""
    start, life, _ = _service(df, first, assumed_years)
    return (start <= period) & (period < start + life)


def active_assets(n, component: str, period=None) -> pd.Series:
    """PyPSA's ``get_active_assets`` as the solve applies it: an asset without a build year counts from the first
    period on, and one with an upfront cost and no lifetime ends after the assumed one. PyPSA's own takes the year 0
    as entered, so one with a lifetime of 25 years is in service in no period after the year 25."""
    c = n.components[component]
    active = c.get_active_assets(period)
    if period is None or "build_year" not in c.static.columns or c.static.empty or not len(n.investment_periods):
        return active
    on = c.static["active"].astype(bool) if "active" in c.static.columns else True
    return in_service(c.static, period, min(n.investment_periods), assumed_life(n)) & on


def activity_mask(n, component: str) -> pd.DataFrame:
    """PyPSA's ``get_activity_mask`` as the solve applies it (`active_assets`): snapshots by assets."""
    mask = n.components[component].get_activity_mask()
    if mask.empty or not is_multi_period(n):
        return mask
    rows = pd.DataFrame({p: active_assets(n, component, p) for p in n.investment_periods}).T
    return rows.loc[n.snapshots.get_level_values(0), mask.columns].set_axis(n.snapshots)


def _read_otherwise(n):
    """``(frame, names)`` of the assets that PyPSA's own rule has in service in other periods than the solve does."""
    periods = [int(p) for p in n.investment_periods] if is_multi_period(n) else []
    for frame in _BUILT_FRAMES if periods else ():
        df = getattr(n, frame, None)
        if df is None or df.empty or "build_year" not in df.columns:
            continue
        by = _years(df["build_year"])
        end = by + (_years(df["lifetime"]) if "lifetime" in df.columns else math.inf)
        differs = pd.Series(False, index=df.index)
        for p in periods:
            differs |= in_service(df, p, min(periods), assumed_life(n)) != ((by <= p) & (p < end))
        if "active" in df.columns:
            differs &= df["active"].astype(bool)
        if differs.any():
            yield frame, df.index[differs]


def assume_build_years(n) -> tuple[list[tuple], list[dict]]:
    """Write the build year and the lifetime the solve goes by into each asset that PyPSA's own functions would read
    otherwise (`_read_otherwise`). For the length of a solve, or on a private copy: they read the columns.

    Returns ``(undo, assumed)``: the solve's ``("col", frame, column, names, originals)`` entries, and one
    ``{"frame", "name", "from", "until"}`` per asset without a build year (``until`` None: it is not retired)."""
    undo: list[tuple] = []
    assumed: list[dict] = []
    for frame, names in list(_read_otherwise(n)):
        df = getattr(n, frame)
        first = min(n.investment_periods)
        rows = df.loc[names]
        start, life, no_year = _service(rows, first, assumed_life(n))
        undo.append(("col", frame, "build_year", names, rows["build_year"].copy()))
        df.loc[names, "build_year"] = start.astype(int)
        if "lifetime" in df.columns:
            undo.append(("col", frame, "lifetime", names, rows["lifetime"].copy()))
            df.loc[names, "lifetime"] = life
        assumed += [{
            "frame": frame, "name": name, "from": int(first),
            "until": first + life[name] if math.isfinite(life[name]) else None,
        } for name in names if no_year[name]]
    return undo, assumed


def assumed_years(n) -> list[dict]:
    """The assets without a build year whose entered lifetime matters: `assume_build_years`' answer, with nothing
    written."""
    out = []
    for frame, names in _read_otherwise(n):
        first, rows = min(n.investment_periods), getattr(n, frame).loc[names]
        _, life, no_year = _service(rows, first, math.inf)
        out += [{"frame": frame, "name": str(name), "from": int(first), "until": first + life[name]}
                for name in names if no_year[name] and math.isfinite(life[name])]
    return out


def ended_by_assumption(n, periods=None, years: float | None = None) -> list[dict]:
    """The assets that leave the plan before its last period only because no lifetime is entered and the solve assumes
    one (E1-49): ``{"frame", "name", "from", "until", "years"}``. One that ends before the first period is in
    `left_out` too."""
    periods = sorted(int(p) for p in (n.investment_periods if periods is None else periods))
    years = assumed_life(n) if years is None else years
    out: list[dict] = []
    for frame in _BUILT_FRAMES if periods else ():
        df = getattr(n, frame, None)
        if df is None or df.empty or "build_year" not in df.columns:
            continue
        start, life, _ = _service(df, periods[0], years)
        ends = start + life
        on = df["active"].astype(bool) if "active" in df.columns else True
        out += [{"frame": frame, "name": str(name), "from": int(start[name]), "until": ends[name], "years": years}
                for name in df.index[life_is_assumed(df) & on & (ends <= periods[-1])]]
    return out


def assumed_life_notes(n, ended: list[dict] | None = None) -> list[str]:
    """What the run check, the solve log and the results say of the assets in `ended_by_assumption`: a list of one
    sentence, or empty."""
    ended = ended_by_assumption(n) if ended is None else ended
    if not ended:
        return []
    first = min(n.investment_periods)

    def one(a: dict) -> str:
        gone = f", before the first investment period ({first}), so it is never in the plan" if a["until"] <= first else ""
        return f"“{a['name']}” in {a['until']:.0f} (in service from {a['from']}){gone}"

    if len(ended) == 1:
        a = ended[0]
        when = (f"the first investment period ({first}), so it is never in the plan" if a["until"] <= first
                else "the plan does")
        return [f"No lifetime is entered for “{a['name']}”, so {a['years']:g} years are assumed (the project's default "
                f"lifetime), and it ends in {a['until']:.0f}, before {when}. Enter the real lifetime if that is wrong."]
    more = f" and {len(ended) - 5} more" if len(ended) > 5 else ""
    return [f"No lifetime is entered for these assets, so {ended[0]['years']:g} years are assumed (the project's default "
            f"lifetime), and they end before the plan does: {'; '.join(one(a) for a in ended[:5])}{more}. Enter the real "
            "lifetime where that is wrong."]


def left_out(n, periods=None, years: float | None = None) -> list[dict]:
    """The assets whose entered build year and lifetime put them in service in none of the investment periods: they
    take no part in the solve. ``{"frame", "name", "build_year", "until", "why"}`` with ``why`` "later" (built after
    the last period), "retired" (before the first) or "between" (two periods). ``years``: `assumed_life`."""
    years = assumed_life(n) if years is None else years
    periods = sorted(int(p) for p in (n.investment_periods if periods is None else periods))
    out: list[dict] = []
    for frame in _BUILT_FRAMES if periods else ():
        df = getattr(n, frame, None)
        if df is None or df.empty or "build_year" not in df.columns:
            continue
        by, life, none_entered = _service(df, periods[0], years)
        seen = none_entered.copy()
        for p in periods:
            seen |= (by <= p) & (p < by + life)
        for name in df.index[~seen]:
            end = by[name] + life[name]
            why = "later" if by[name] > periods[-1] else "retired" if end <= periods[0] else "between"
            out.append({"frame": frame, "name": str(name), "build_year": int(by[name]), "until": end, "why": why})
    return out


def reads_otherwise(n) -> bool:
    """Whether PyPSA's own rule, which the readers of the results went by before E1-47, has an asset in service in
    other periods than the solve."""
    return next(_read_otherwise(n), None) is not None


def solved_otherwise(n, periods=None, years: float | None = None) -> bool:
    """Whether a staged solve from before E1-47 had an asset in other periods than the solve has now. It wrote the
    first period into each asset that no period had, with a lifetime to the end of the plan where its own was
    shorter."""
    periods = sorted(int(p) for p in (n.investment_periods if periods is None else periods))
    years = assumed_life(n) if years is None else years
    for frame in _BUILT_FRAMES if periods else ():
        df = getattr(n, frame, None)
        if df is None or df.empty or "build_year" not in df.columns:
            continue
        first, last = periods[0], periods[-1]
        by = _years(df["build_year"]).replace([math.inf, -math.inf], math.nan)
        life = _years(df["lifetime"]) if "lifetime" in df.columns else pd.Series(math.inf, index=df.index)
        # The solve filled in the default lifetime first, for an empty or endless one.
        life = life.mask(life_is_assumed(df) & ~life.abs().lt(math.inf), years)
        end = by.fillna(0.0) + life.fillna(math.inf)
        seen = pd.Series(False, index=df.index)
        for p in periods:
            seen |= (by.fillna(0.0) <= p) & (p < end)
        by = by.where(seen, first)
        life = life.mask(~seen & (first + life <= last), last - first + 1)
        for p in periods:
            before = (by <= p) & (p < by + life)
            differs = before != in_service(df, p, first, years)
            if "active" in df.columns:
                differs &= df["active"].astype(bool)
            if differs.any():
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
    """``n`` for PyPSA's own functions (statistics, activity masks): a private copy with the solve's years
    written in where PyPSA would read others (`assume_build_years`), else ``n`` as it is. ``n`` itself is never changed."""
    if not reads_otherwise(n):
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
