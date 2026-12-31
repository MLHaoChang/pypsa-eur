"""
Lifted from `routers.results` (get_cost_breakdown).

The handler keeps the network lookup, the `_dispatch_ready` gate and every
`_state` read; this module gets the arithmetic and returns the payload, or
`None` where the endpoint answers 204. Result frames arrive through the
injected `result_df` callable where one is needed, so this runs on any
network with no router state — see `tests/test_results_seam.py`.

pandas / numpy / math are imported locally inside each function, the pattern
the router already used, so they are intentionally absent from this header.
"""
from __future__ import annotations

from services.solver_service import (
    upfront_cost_series as _upfront_cost_series,
)

import logging

from services.period_utils import (
    is_period_only as _is_period_only,
    in_the_run,
    period_years_map,
    years_for_period,
)
from services import fuel_curve
from services.economics import statistics_fom_lookup
from services.serialization import safe_float as _safe_float
from services.solver_service import (
    upfront_cost_series as _upfront_cost_series,
    _pv_factor_series,
    _reference_build_year,
)
from services.solver.periodized_costs import periodized_cost_view
from typing import Any

# The SAME logger the router uses, not a child of it: `logger.exception(...)`
# text inside the lifted bodies must produce byte-identical log records.
logger = logging.getLogger("pypsa_gui.results")



# Moved here in the 2026-09-10 merge: `compute_cost_breakdown` is the only
# caller, and a service reaching back into a router for them is the wrong
# import direction. `routers/results.py` imports them back, so anything
# that referenced them there still resolves.
# ── Lifetime CAPEX: unavailable is a value, 0.00 is a claim ───────────────
# Three helpers shared by `get_cost_breakdown`'s lifetime-CAPEX walk and its
# emission. They exist to keep ONE rule in one place: a lifetime CAPEX that
# could not be computed is `None` on the wire, and a `None` anywhere in a sum
# makes the sum `None` too. The alternative — dropping the unknown term — is
# the reported bug: a horizon total of EUR 1.37 bn published under a
# whole-system label while the component worth EUR 8.07 bn was missing from it.
# Same decision, naming and response shape as `capital_costs_available` /
# `_capital_derived` in `get_asset_economics` (commit d11d4ee1).

def _lifetime_total(series, cost_unresolved: bool) -> float | None:
    """
    Sum one component class's (upfront cost x capacity) column, or None.

    `cost_unresolved` is the caller's verdict on the COST side — a NaN upfront
    cost means the figure is unknown, and `.fillna(0)` would otherwise bury it
    inside a total that still looks like an answer. A NaN capacity is a
    different thing (an asset with no `p_nom_opt` genuinely contributes
    nothing) and is still filled with zero.
    """
    import math as _math

    if cost_unresolved:
        return None
    value = float(series.fillna(0).sum())
    return None if not _math.isfinite(value) else value


def _sum_lifetime(values) -> float | None:
    """Sum per-class lifetime CAPEX; None if ANY class is unknown."""
    materialised = list(values)
    if any(v is None for v in materialised):
        return None
    return float(sum(materialised))


def _class_lifetime(by_class: dict[str, float | None], comp_class: str) -> float | None:
    """
    One class's lifetime CAPEX for the emission.

    A class the walk never visited (no cost-bearing columns — `Load` and
    friends can still appear in `n.statistics()`) keeps the historical 0.0:
    nothing to compute is not the same as failed to compute. Only classes the
    walk visited AND could not resolve carry `None`.
    """
    return by_class.get(comp_class, 0.0)


#: The component a CO2 price's cost is listed under.
CO2_COMPONENT = "CO₂ price"
#: The component of what the CO2 price pays for removed CO2 (below 0), never netted with the cost.
CO2_REMOVAL_COMPONENT = "CO₂ removal credit"


def compute_cost_breakdown(n, cfg):
    """
    CAPEX + OPEX broken out per component class, carrier and period.

    Lifted from `routers.results.get_cost_breakdown`, which keeps the network
    lookup, the `_dispatch_ready` gate and the `_state` reads. Returns the
    payload dict, or `None` where there is nothing to show; an internal
    exception is logged and raised (the route answers 204).

    PyPSA's `n.statistics()` returns a DataFrame indexed by (component, carrier)
    with columns including 'Capital Expenditure' and 'Operational Expenditure'.
    We pivot that into:
      - per-component-class totals,
      - per-carrier breakdown,
      - and a grand total.

    The grand total here is the right thing to call "Total system cost": it
    holds what a CO2 price costs, and leaves out the penalty for unserved
    energy, which the LOPF objective includes and nobody pays.

    Two CAPEX bases, and they are not interchangeable:

      • `capex` / `capex_expansion` — ANNUALISED fixed cost: PyPSA's
        `n.statistics()` "Capital Expenditure" (annuitised investment) PLUS
        `n.statistics.fom()` (fixed O&M), each cell scaled by the period's
        years. Always a number. The sum is what the LP objective paid —
        `periodized_cost = capital_cost + fom_cost` per unit of capacity —
        so `total` reconciles with `n.objective` and
        `/results/objective_decomposition` reads a zero gap. PyPSA's
        `statistics.capex` is investment-only (its docstring says otherwise;
        measured, see `services.economics.statistics_fom_lookup`), and
        before 2026-09-26 this payload inherited that omission: every asset
        with FOM under-reported by `fom_cost × capacity × years`. `fom`
        (top level, per component, per carrier, per period) breaks the O&M
        share back out.
      • `capex_lifetime` / `capex_expansion_lifetime` /
        `storage_capex_expansion_lifetime` — the present value of the UPFRONT
        (overnight) investment, `number | null`. `null` means PyPSA could not
        resolve an upfront cost for at least one component class, and the
        top-level `capex_lifetime_available` flag says so in one place. Nulls
        propagate into every total that contains an unknown class: a horizon
        figure that silently omits a component is the defect this contract
        exists to prevent, not a smaller version of the right answer.

    Most networks never see a null, because the upfront cost is DERIVED where
    it can be: PyPSA back-calculates `capital_cost / (annuity x nyears)` for
    assets priced without an `overnight_cost`, and the
    `for_back_calculation=True` fill below supplies the `discount_rate` that
    back-calculation needs from the solver config. A real number beats a null;
    the null is for when there is genuinely nothing to compute from.
    """
    # `*_lifetime_by_class` is built inside the same `with` block as the
    # statistics call so the lifetime fill is still in place when we read
    # per-asset `lifetime`. Used to back the "Total over lifetime" toggle
    # on the CapacityExpansion tab — sum of (periodized capex × asset
    # lifetime) per component class. We keep the annualised numbers
    # PyPSA already returns and ADD a lifetime variant; the toggle picks
    # one or the other in the UI.
    #
    # `None` in either dict means "this class's lifetime CAPEX could not be
    # computed" — NOT zero. See `capex_lifetime_available` at the bottom of
    # this function for the contract, and the walk below for the three ways a
    # class can land there.
    import math as _math
    capex_lifetime_by_class: dict[str, float | None] = {}
    capex_expansion_lifetime_by_class: dict[str, float | None] = {}
    NOM_PAIRS = [
        ("generators",    "Generator",    "p_nom"),
        ("storage_units", "StorageUnit",  "p_nom"),
        ("stores",        "Store",        "e_nom"),
        ("links",         "Link",         "p_nom"),
        ("lines",         "Line",         "s_nom"),
        ("transformers",  "Transformer",  "s_nom"),
    ]
    try:
        # `for_back_calculation=True` fills discount_rate — and deliberately
        # NOT lifetime, which would retire assets; see the fill's docstring —
        # for assets priced through `capital_cost` alone, so
        # `_upfront_cost_series` below can recover their upfront cost instead
        # of raising. Without it every Line in a PyPSA-Eur network took the
        # unavailable path (see the `except` inside the loop). It cannot move
        # `n.statistics()`: an asset with no `overnight_cost` keeps its raw
        # `capital_cost` whatever the discount rate says
        # (`pypsa.costs.periodized_cost`).
        with periodized_cost_view(n, cfg, for_back_calculation=True) as view:
            stats = view.statistics()
            # Fixed O&M per (component, carrier, period) — added to every
            # "Capital Expenditure" cell below. See the docstring.
            fom_lookup = statistics_fom_lookup(view)
            # Per-asset lifetime-weighted CAPEX. Build inside the same block
            # so that lifetime fills (from solver config) are in place.
            reference_year = _reference_build_year(view)
            for comp_attr, comp_class, nom in NOM_PAIRS:
                df = getattr(view, comp_attr, None)
                if df is None or df.empty:
                    continue
                # Upfront (overnight) cost per unit of capacity. PyPSA's
                # `comp.overnight_cost` returns the user-typed
                # `overnight_cost` directly, and back-calculates from
                # `capital_cost / annuity / nyears` for assets that left
                # it blank. Then we apply a per-asset PV factor so future-
                # year investments are discounted back to year-0 (= min
                # build_year). For single-instant runs the factor is 1.
                try:
                    upfront_series = _upfront_cost_series(view, comp_class)
                except Exception:
                    # PyPSA refuses the whole class when it cannot recover an
                    # upfront cost for even one asset. `continue` used to be
                    # here, which silently left the class out of the dicts and
                    # let the emission's `.get(..., 0.0)` publish a confident
                    # zero — for Lines that was 95.8% of the system's CAPEX
                    # reported as 0.00, with nothing logged. Mark it unknown.
                    logger.exception(
                        "could not resolve the upfront (overnight) cost for "
                        "component class %s in /results/cost_breakdown; its "
                        "lifetime CAPEX is reported as unavailable, not zero",
                        comp_class,
                    )
                    capex_lifetime_by_class[comp_class] = None
                    capex_expansion_lifetime_by_class[comp_class] = None
                    continue
                pv_series = _pv_factor_series(df, cfg, reference_year)
                # A switched-off part is not in the run, nor in its CAPEX.
                upfront_pv = (upfront_series * pv_series).reindex(in_the_run(df).index)
                nom_col = df[nom] if nom in df.columns else None
                opt_col = df[f"{nom}_opt"] if f"{nom}_opt" in df.columns else nom_col
                if opt_col is None:
                    # No capacity column at all — the product is undefined, not
                    # zero. Same reasoning as the resolve failure above.
                    capex_lifetime_by_class[comp_class] = None
                    capex_expansion_lifetime_by_class[comp_class] = None
                    continue
                # A NaN upfront cost is an unresolved cost, and `.fillna(0)`
                # below would bury it inside an otherwise-plausible total. A
                # NaN CAPACITY is different — an asset with no `p_nom_opt`
                # genuinely contributes nothing — so only the cost side gates.
                cost_unresolved = bool(upfront_pv.isna().any())
                # Installed: PV-upfront × p_nom_opt across all assets.
                capex_lifetime_sum = _lifetime_total(
                    upfront_pv * opt_col.reindex(upfront_pv.index), cost_unresolved)
                # Expansion only: PV-upfront × positive delta.
                if nom_col is not None:
                    delta = (opt_col - nom_col).where(lambda s: s > 0, 0)
                    exp_lifetime_sum = _lifetime_total(
                        upfront_pv * delta.reindex(upfront_pv.index), cost_unresolved)
                else:
                    exp_lifetime_sum = None if cost_unresolved else 0.0
                if capex_lifetime_sum is None or exp_lifetime_sum is None:
                    logger.warning(
                        "lifetime CAPEX for component class %s is not a finite "
                        "number (unresolved upfront cost or non-finite total); "
                        "reporting it as unavailable rather than 0.00",
                        comp_class,
                    )
                capex_lifetime_by_class[comp_class] = capex_lifetime_sum
                capex_expansion_lifetime_by_class[comp_class] = exp_lifetime_sum
    except Exception:
        logger.exception("results endpoint failed (see traceback)")
        raise
    if stats is None or stats.empty:
        return None

    # Multi-period networks return `n.statistics()` with MultiIndex columns
    # — typically `(metric, period)` tuples like `('Capital Expenditure', 2025)`.
    # Some PyPSA versions instead put the period in the row index as the
    # outermost level. We support both. Whichever shape we see, we iterate
    # cells WITHOUT flattening (the old "groupby(level=metric).sum().T" path
    # lost per-period info and didn't apply years weighting → users saw
    # numbers that didn't add up across the Aggregated/Per-period views).
    import pandas as _pd
    cols_are_multi = isinstance(stats.columns, _pd.MultiIndex)
    idx_is_multi   = isinstance(stats.index,   _pd.MultiIndex)

    # Detect which level (column or row) carries the metric name vs period.
    def _detect_metric_period_levels(midx: _pd.MultiIndex) -> tuple[int, int]:
        """
        Return (metric_level, period_level). The metric level holds strings
        like 'Capital Expenditure'; the period level holds ints/years.
        """
        metric_l = None
        period_l = None
        for i in range(midx.nlevels):
            vals = midx.get_level_values(i)
            if len(vals) == 0: continue
            sample = vals[0]
            if isinstance(sample, str):
                if metric_l is None: metric_l = i
            else:
                if period_l is None: period_l = i
        if metric_l is None: metric_l = 0
        if period_l is None: period_l = 1 if metric_l == 0 else 0
        return metric_l, period_l

    col_metric_level: int | None = None
    col_period_level: int | None = None
    capex_col: Any = None
    opex_col: Any  = None
    if cols_are_multi:
        col_metric_level, col_period_level = _detect_metric_period_levels(stats.columns)
    else:
        # Flat columns — PyPSA versions slightly differ on column names.
        capex_col = next((c for c in stats.columns if isinstance(c, str) and "capital" in c.lower()), None)
        opex_col  = next((c for c in stats.columns if isinstance(c, str) and "operational" in c.lower()), None)
        if not capex_col or not opex_col:
            return None

    # `n.statistics()` for multi-period returns per-period values weighted by
    # `snapshot_weightings.objective` but NOT by `investment_period_weightings.years`.
    # To produce a horizon total (the user-facing "total OPEX" / "total CAPEX"
    # they see in the Aggregated view), multiply each cell's value by that
    # period's `years` BEFORE summing — otherwise a multi-period horizon with
    # years=4+5 each shows numbers ~4× too small.
    period_years = period_years_map(n)

    def _years_for_period(p) -> float:
        return years_for_period(period_years, p)

    def _normalize_period_key(p) -> Any:
        """
        Coerce a period value to int when possible so the response dict
        sorts numerically and matches the frontend's selectedPeriod (int).
        """
        try:
            return int(p)
        except (TypeError, ValueError):
            return p

    # `_is_period_only` (skip the bare-year period-total rows PyPSA emits) is
    # imported from services.period_utils.
    by_class: dict[str, dict[str, float]] = {}
    by_carrier: list[dict[str, Any]] = []
    # Per-period totals — keyed by the period level (year int).
    # Each entry: {capex: number, opex: number, by_component: {Class: {capex, opex}}}
    # Already multiplied by investment_period_weightings.years so each entry is
    # the period's full LP-objective contribution. Per-period view consumers
    # (the Dispatch tab when a specific period is selected) read directly from
    # this — avoids the bug where the horizon total `cost.opex` was being
    # shown verbatim in per-period view and double-counted across periods.
    by_period: dict[Any, dict[str, Any]] = {}
    by_carrier_dict: dict[tuple[str, str], dict[str, float]] = {}
    capex_total = 0.0
    opex_total = 0.0
    fom_total = 0.0

    def _accumulate(comp: str, carrier: str, period: Any, capex_v: float, opex_v: float,
                    fom_v: float = 0.0) -> None:
        """
        Add one (component, carrier, period) row to all accumulators. period
        may be None for single-period or when stats has no period dimension.
        `fom_v` is the fixed-O&M share ALREADY INCLUDED in `capex_v`; it is
        accumulated separately so consumers can break it back out.
        """
        nonlocal capex_total, opex_total, fom_total
        capex_total += capex_v
        opex_total  += opex_v
        fom_total   += fom_v
        bucket = by_class.setdefault(comp, {"capex": 0.0, "opex": 0.0, "fom": 0.0, "capex_expansion": 0.0})
        bucket["capex"] += capex_v
        bucket["opex"]  += opex_v
        bucket["fom"]   += fom_v
        cb = by_carrier_dict.setdefault((comp, carrier), {"capex": 0.0, "opex": 0.0, "fom": 0.0})
        cb["capex"] += capex_v
        cb["opex"]  += opex_v
        cb["fom"]   += fom_v
        if period is None:
            return
        pkey = _normalize_period_key(period)
        # by_period now carries BOTH a per-component and a per-carrier
        # breakdown for the period. Per-carrier is the cross-product of
        # `by_period` and `by_carrier` so the frontend can show
        # "OPEX by carrier for period 2026" without re-aggregating client-side.
        p_entry = by_period.setdefault(
            pkey, {"capex": 0.0, "opex": 0.0, "fom": 0.0, "by_component": {}, "by_carrier": {}},
        )
        p_entry["capex"] += capex_v
        p_entry["opex"]  += opex_v
        p_entry["fom"]   += fom_v
        p_bucket = p_entry["by_component"].setdefault(comp, {"capex": 0.0, "opex": 0.0, "fom": 0.0})
        p_bucket["capex"] += capex_v
        p_bucket["opex"]  += opex_v
        p_bucket["fom"]   += fom_v
        # Group by carrier alone within the period — collapses Generator/gas
        # + Link/gas (rare but possible) into a single "gas" row. The
        # frontend already does the same flattening on `cost.by_carrier` for
        # the horizon-wide view.
        # What the CO2 price pays for removal keeps a row of its own: it never nets the carrier's cost.
        row = f"{carrier} ({CO2_REMOVAL_COMPONENT})" if comp == CO2_REMOVAL_COMPONENT else carrier or ""
        c_bucket = p_entry["by_carrier"].setdefault(row, {"capex": 0.0, "opex": 0.0, "fom": 0.0})
        c_bucket["capex"] += capex_v
        c_bucket["opex"]  += opex_v
        c_bucket["fom"]   += fom_v


    for idx, row in stats.iterrows():
        # Row identity. Index may be (period, comp, carrier), (comp, carrier),
        # or just a string. We pick off the period only when it's the FIRST
        # level of a MultiIndex row AND the value is a year-shaped int.
        row_period: Any = None
        if idx_is_multi and isinstance(idx, tuple) and len(idx) >= 1:
            first = idx[0]
            try:
                _p = int(first)
                if 1900 <= _p <= 2200:
                    row_period = _p
            except (TypeError, ValueError):
                pass
        if isinstance(idx, tuple):
            levels = idx[1:] if row_period is not None else idx
            comp = str(levels[0]) if len(levels) >= 1 else ""
            carrier = str(levels[1]) if len(levels) >= 2 else ""
        else:
            comp, carrier = str(idx), ""
        # The statistics table's own carrier spelling — `statistics_fom_lookup`
        # is keyed by it, so look FOM up before the lowercasing below.
        carrier_raw = carrier
        # Normalise carrier to lowercase for cross-endpoint matching with
        # emissions / carrier_kpis. PyPSA's statistics index sometimes
        # uses title-cased values from nice_name; emissions uses the raw
        # key. Lowercasing both surfaces a single canonical id the frontend
        # can join on across tabs.
        carrier = carrier.lower() if carrier else ""
        if not comp or _is_period_only(comp):
            continue

        def _fom_for(period) -> float:
            """Fixed O&M for this row in `period` (None on a flat network)."""
            key_period = _normalize_period_key(period) if period is not None else None
            return fom_lookup.get((comp, carrier_raw, key_period), 0.0)

        if cols_are_multi:
            # Iterate (metric, period) cells. row.items() yields (col_tuple, val).
            for col, val in row.items():
                if not isinstance(col, tuple) or len(col) < 2: continue
                metric = col[col_metric_level]
                period = col[col_period_level] if row_period is None else row_period
                if not isinstance(metric, str): continue
                ml = metric.lower()
                if "capital" not in ml and "operational" not in ml: continue
                years = _years_for_period(period)
                v = _safe_float(val) * years
                if "capital" in ml:
                    fom_v = _fom_for(period) * years
                    _accumulate(comp, carrier, period, v + fom_v, 0.0, fom_v)
                else:
                    _accumulate(comp, carrier, period, 0.0, v)
        else:
            cx = _safe_float(row[capex_col])
            ox = _safe_float(row[opex_col])
            # Flat columns means stats has already been aggregated across
            # periods by PyPSA. If the row index carries a period, scale by
            # years; otherwise the row is horizon-total already.
            years = _years_for_period(row_period) if row_period is not None else 1.0
            fom_v = _fom_for(row_period) * years
            cx = cx * years + fom_v
            ox *= years
            _accumulate(comp, carrier, row_period, cx, ox, fom_v)

    # Edge Investment Case (spec §5.1, WP1.3/WP1.4a): the commercial terms the
    # last solve charged. They were applied for the solve and undone, so they
    # are not in `n.statistics()`; `commercial_cost_terms` recomputes them from
    # what the solve committed (identical after a reload), and they fold in
    # as the component "Commercial" so Σ by_component == totals, per period
    # too. Same years weighting as the statistics rows.
    from services.commercial.cost_rows import commercial_cost_terms
    _commercial = commercial_cost_terms(n, getattr(cfg, "commercial", None),
                                        years=_years_for_period)
    for _label, _period, _cx, _ox in _commercial["items"]:
        _yrs = _years_for_period(_period) if _period is not None else 1.0
        _accumulate("Commercial", _label, _period, _cx * _yrs, _ox * _yrs)

    # The CO2 price is taken off the marginal costs after the solve, so `n.statistics()` misses it too
    # (owner decision CO2-TOTAL-1): its own component, by the carrier that emits.
    from services.co2_override import co2_cost_items, co2_removal_items, solved_removal
    _removing, _removal_paid = solved_removal(n, cfg)
    _co2_totals = {}
    for _component, _items in ((CO2_COMPONENT, co2_cost_items(n, cfg)),
                               (CO2_REMOVAL_COMPONENT, co2_removal_items(n, cfg))):
        # None: the kept price can't be read, so the cost is unknown and missing from the total.
        _co2_totals[_component] = None if _items is None else 0.0
        for _carrier, _period, _v in _items or ():
            _v *= _years_for_period(_period) if _period is not None else 1.0
            _co2_totals[_component] += _v
            _accumulate(_component, _carrier.lower(), _period, 0.0, _v)

    # AS-12: the PCS oversize and STATCOM capital costs are LP-only terms (the sizes are not components), so
    # `n.statistics()` misses them. `cost_items` reads the persisted sizes, already x `fom_horizon_factor(n)` and,
    # for one solve over investment periods, x the period's years, so no years weighting here. Each carries the
    # period it is booked in (AS-14), so it reaches `by_period` on a multi-period network.
    from services.solver.pcs_statcom import cost_items as _pcs_statcom_cost_items
    for _label, _period, _cx in _pcs_statcom_cost_items(n):
        _accumulate("PCS/STATCOM", _label, _period, _cx, 0.0)
    # What those rows leave out (a tagged row with no solved size) or cover in part (rolling/myopic).
    from services.solver.pcs_statcom import cost_notes as _pcs_statcom_cost_notes
    _pcs_statcom_notes = _pcs_statcom_cost_notes(n)
    from services.solver.built_rings import notes as _ring_notes
    from services.request_text import sendable

    # Materialise by_carrier as a flat list now that all rows have been folded.
    for (comp, carrier), v in by_carrier_dict.items():
        by_carrier.append({
            "component": comp, "carrier": carrier,
            "capex": v["capex"], "opex": v["opex"], "fom": v["fom"],
            "total": v["capex"] + v["opex"],
        })

    # ── Expansion CAPEX (new investments only) ──────────────────────────────
    # Distinct from the "Capital Expenditure" column above, which is the
    # annualised cost of ALL installed capacity — the source of the
    # user-confusing €3 B on networks with non-extendable lines that carry a
    # capital_cost.
    #
    # Fixed cost of capacity NEWLY built this run: Σ over periods of
    # years[p] × Σ over assets ACTIVE in p of (capital_cost + fom_cost) ×
    # max(0, nom_opt − nom). Same basis as `capex` above, which is
    # `n.statistics()` (activity-masked per period by PyPSA) × years + FOM, so
    # `capex − capex_expansion` is genuinely the cost of the existing fleet.
    #
    # This used to read `n.statistics.expanded_capex()` and iterate it as a
    # Series. On a multi-period network PyPSA returns a DataFrame with one
    # column per period, so the loop walked the COLUMNS, every "row" was a
    # bare year, and all of it was skipped as period-only. The manual fallback
    # below the old loop then fired with no years weighting and no activity
    # check: measured on a two-period, 10-years-each network, new-capacity
    # investment of EUR 3.8 M reported as 0.38 M. Computing it here directly
    # covers flat and multi-period networks alike, and the vintage case the
    # fallback existed for (vintage_service flips parents to non-extendable
    # during the solve, so PyPSA's helper sees no expansion, while the
    # parent's nom_opt already carries every vintage build).
    #
    # FOM rides along on the per-horizon basis the LP charged (`fom_cost` is
    # scaled inside the fill), so new capacity's O&M is not silently booked
    # as existing-fleet cost.
    capex_expansion_total = 0.0
    try:
        with periodized_cost_view(n, cfg) as view:
            is_mp_exp = isinstance(view.snapshots, _pd.MultiIndex)
            exp_periods = list(view.investment_periods) if is_mp_exp else [None]
            for comp_attr, comp_class, nom in NOM_PAIRS:
                df = getattr(view, comp_attr, None)
                if df is None or df.empty or f"{nom}_opt" not in df.columns or nom not in df.columns:
                    continue
                try:
                    rate = view.c[comp_class].capital_cost.reindex(df.index).fillna(0.0)
                except Exception:
                    continue
                if "fom_cost" in df.columns:
                    rate = rate + df["fom_cost"].fillna(0.0)
                nom_col = df[nom].fillna(0.0)
                opt_col = df[f"{nom}_opt"].fillna(nom_col)
                delta = (opt_col - nom_col).clip(lower=0)
                per_unit = (rate * delta).fillna(0.0)
                if not (per_unit != 0).any():
                    continue
                comp_sum = 0.0
                for period in exp_periods:
                    if period is None:
                        comp_sum += float(per_unit.sum())
                        continue
                    active = (view.get_active_assets(comp_class, period)
                              .reindex(df.index).fillna(False).astype(bool))
                    comp_sum += float(per_unit[active].sum()) * _years_for_period(period)
                if not _math.isfinite(comp_sum) or comp_sum <= 0:
                    continue
                capex_expansion_total += comp_sum
                bucket = by_class.setdefault(comp_class, {"capex": 0.0, "opex": 0.0, "fom": 0.0, "capex_expansion": 0.0})
                bucket["capex_expansion"] = bucket.get("capex_expansion", 0.0) + comp_sum
    except Exception:
        # Not a zero: an unknown new-build figure must read "unavailable"
        # (ui-modern 06). The loop may have filled some buckets before it
        # raised, so every per-class figure is unknown too, not a partial.
        logger.exception(
            "could not compute expansion CAPEX in /results/cost_breakdown; "
            "capex_expansion is reported as unavailable (null)",
        )
        capex_expansion_total = None
        for bucket in by_class.values():
            bucket["capex_expansion"] = None

    # Null-propagating totals. One unknown class makes the horizon figure
    # unknown — see `_sum_lifetime`. `capex_lifetime_available` is the summary
    # of the same fact, for a UI that would rather show one banner than work it
    # out from the nulls.
    capex_lifetime_total = _sum_lifetime(capex_lifetime_by_class.values())
    capex_expansion_lifetime_total = _sum_lifetime(
        capex_expansion_lifetime_by_class.values())
    capex_lifetime_available = (
        capex_lifetime_total is not None
        and capex_expansion_lifetime_total is not None
    )

    # Curtailment penalty: Σ curtailment_t × curtailment_cost over renewables
    # that opted in (curtailment_cost > 0). PyPSA's n.statistics() doesn't
    # include this charge — it's a custom extra_functionality term — so we
    # compute it here and surface it alongside OPEX. Weighting basis matches
    # the LP objective (snapshot_weightings.objective × period years).
    curtailment_cost_total = 0.0
    try:
        gens_df = getattr(n, "generators", None)
        gens_t_p = getattr(n.generators_t, "p", None) if hasattr(n, "generators_t") else None
        if (
            gens_df is not None and not gens_df.empty
            and "curtailment_cost" in gens_df.columns
            and gens_t_p is not None and not gens_t_p.empty
        ):
            cc_series = gens_df["curtailment_cost"].fillna(0)
            charged = cc_series[cc_series > 0]
            if not charged.empty:
                p_max_pu_t = getattr(n.generators_t, "p_max_pu", None)
                p_max_static = gens_df["p_max_pu"] if "p_max_pu" in gens_df.columns else None
                p_nom_opt = gens_df.get("p_nom_opt", gens_df.get("p_nom"))
                # Snapshot weight per row × period years.
                sw = getattr(n, "snapshot_weightings", None)
                if sw is not None and "objective" in sw.columns:
                    obj_w = sw["objective"].astype(float)
                else:
                    obj_w = None
                period_years = period_years_map(n)  # NaN years → 1.0 (was unguarded)
                is_mp_local = isinstance(n.snapshots, _pd.MultiIndex)
                # Iterate per generator → cheaper than full matrix when only a
                # handful of generators carry curtailment_cost.
                for gname in charged.index:
                    if gname not in gens_t_p.columns:
                        continue
                    p_series = gens_t_p[gname]
                    # Profile shape: time-varying if column present in
                    # p_max_pu_t, else scalar from static table.
                    if p_max_pu_t is not None and gname in p_max_pu_t.columns:
                        prof = p_max_pu_t[gname]
                    elif p_max_static is not None:
                        prof = _pd.Series(p_max_static.get(gname, 1.0), index=p_series.index)
                    else:
                        prof = _pd.Series(1.0, index=p_series.index)
                    p_nom_val = float(p_nom_opt.get(gname, 0) or 0)
                    avail = prof * p_nom_val
                    # Multi-period effective capacity via vintage_results.
                    # vintage_service aggregates vintages into the parent
                    # post-solve, so p_nom_opt is the horizon-end total. For
                    # earlier snapshots, the effective capacity is smaller
                    # because some vintages weren't yet built. Walk
                    # n.meta["vintage_results"] to rebuild the time-varying
                    # effective capacity per snapshot. See /curtailment
                    # endpoint for the same fix.
                    if is_mp_local:
                        try:
                            vr = (n.meta or {}).get("vintage_results", {}) if hasattr(n, "meta") else {}
                            gen_vr = vr.get("Generator", {}) if isinstance(vr, dict) else {}
                            meta = gen_vr.get(gname)
                            if meta:
                                initial = float(meta.get("initial_capacity", 0.0) or 0.0)
                                periods_meta = meta.get("periods", []) or []
                                periods_arr = p_series.index.get_level_values(0).astype(int)
                                eff = _pd.Series(initial, index=p_series.index, dtype=float)
                                for entry in periods_meta:
                                    try:
                                        by = int(entry.get("build_year"))
                                        pn = float(entry.get("p_nom_opt", 0.0) or 0.0)
                                    except (TypeError, ValueError):
                                        continue
                                    if pn <= 0:
                                        continue
                                    eff.values[periods_arr >= by] += pn
                                avail = prof * eff
                        except Exception:
                            pass
                    curt = (avail - p_series).clip(lower=0)
                    if obj_w is not None:
                        weights = obj_w.reindex(p_series.index).fillna(1.0)
                    else:
                        weights = _pd.Series(1.0, index=p_series.index)
                    if is_mp_local and period_years:
                        try:
                            periods_lvl = p_series.index.get_level_values(0)
                            year_mul = _pd.Series(
                                [period_years.get(int(p), 1.0) for p in periods_lvl],
                                index=p_series.index,
                            )
                            weights = weights * year_mul
                        except Exception:
                            pass
                    contrib = float((curt * weights).sum()) * float(charged.at[gname])
                    if _math.isfinite(contrib):
                        curtailment_cost_total += contrib
    except Exception:
        curtailment_cost_total = 0.0

    # Storage-only CAPEX-expansion: sum of by_component['capex_expansion']
    # for StorageUnit + Store, plus the lifetime variant. Exposed so the UI
    # can show "how much money goes into storage vs everything else" at a
    # glance without re-summing the per-component list client-side.
    storage_capex_expansion = None if capex_expansion_total is None else float(
        by_class.get("StorageUnit", {}).get("capex_expansion", 0.0)
        + by_class.get("Store", {}).get("capex_expansion", 0.0)
    )
    # Null when either storage class is unknown — a "storage CAPEX" that
    # silently counts Stores and drops StorageUnits is the same partial-total
    # defect as the horizon figure, just at a smaller scale.
    storage_capex_expansion_lifetime = _sum_lifetime((
        _class_lifetime(capex_expansion_lifetime_by_class, "StorageUnit"),
        _class_lifetime(capex_expansion_lifetime_by_class, "Store"),
    ))
    # Sorted list of per-period entries — same fields as the top-level totals
    # but scoped to one period. Each entry's capex/opex are already multiplied
    # by `investment_period_weightings.years[period]` so that
    # `sum(p.opex for p in by_period) == opex_total` and likewise for capex.
    def _sort_key_period(k: Any) -> tuple:
        if isinstance(k, int):
            return (0, k)
        try:
            return (0, int(k))
        except (TypeError, ValueError):
            return (1, str(k))
    by_period_list = []
    for p in sorted(by_period.keys(), key=_sort_key_period):
        entry = by_period[p]
        by_period_list.append({
            "period": p,
            "capex": entry["capex"],
            "opex": entry["opex"],
            "fom": entry["fom"],
            "total": entry["capex"] + entry["opex"],
            **{key: None if _co2_totals[comp] is None else entry["by_component"].get(comp, {}).get("opex", 0.0)
               for key, comp in (("co2_cost", CO2_COMPONENT), ("co2_removal_credit", CO2_REMOVAL_COMPONENT))},
            "by_component": [
                {"component": c, "capex": v["capex"], "opex": v["opex"], "fom": v["fom"]}
                for c, v in sorted(entry["by_component"].items())
            ],
            # Per-carrier breakdown WITHIN the period — sorted by total
            # (capex+opex) desc so the dominant carriers surface first.
            # Frontend uses this when the user has picked a specific period
            # for the OPEX-by-carrier view; falls back to the horizon-wide
            # `by_carrier` otherwise.
            "by_carrier": sorted(
                [
                    {"carrier": c, "capex": v["capex"], "opex": v["opex"], "fom": v["fom"]}
                    for c, v in entry.get("by_carrier", {}).items()
                ],
                key=lambda r: -(r["capex"] + r["opex"]),
            ),
        })
    return {
        "commercial": _commercial["block"],
        # Both quote what the project file stored.
        "pcs_statcom_notes": sendable(_pcs_statcom_notes),
        "ring_notes": sendable(_ring_notes(n)),
        "capex": capex_total,
        "capex_lifetime": capex_lifetime_total,
        "capex_expansion": capex_expansion_total,
        "capex_expansion_lifetime": capex_expansion_lifetime_total,
        "opex": opex_total,
        # Fixed O&M share of `capex` (already included in it and in `total`),
        # broken out so the annuitised-investment part is recoverable as
        # `capex − fom`. The `*_lifetime` figures are upfront investment and
        # never contain FOM.
        "fom": fom_total,
        "total": capex_total + opex_total,
        # What the CO2 price costs, already inside `opex` and `total`. The penalty for unserved energy is in
        # neither: it is no money paid, and `/results/lost_load` carries it.
        "co2_cost": _co2_totals[CO2_COMPONENT],
        # What the price pays for removed CO2, 0 or below, inside `opex` and `total` too.
        "co2_removal_credit": _co2_totals[CO2_REMOVAL_COMPONENT],
        # The plants that remove CO2 and earned nothing for it, though the solve had a CO2 price.
        "co2_removal_unpaid": [] if _removal_paid else _removing,
        # Renewable-curtailment penalty (Σ curtailment_t × curtailment_cost).
        # Zero unless the user set curtailment_cost > 0 on at least one
        # renewable generator. Already weighted by snapshot × period years.
        "curtailment_cost": curtailment_cost_total,
        # Fuel burnt by each generator with a fuel curve (homer-parity 02a, `services.fuel_curve`): no-load
        # intercept × p_nom × on-hours + slope × energy, weighted like the LP objective. Its cost is already
        # inside `opex` (PyPSA's marginal and stand-by costs); this splits it out. Empty without a curve.
        "fuel": fuel_curve.fuel_use(n, period_years),
        # Hours run and O&M per running hour (homer-parity 02b), for each generator with an O&M per running hour
        # or a lifetime in running hours. The O&M is already inside `opex` (the stand-by cost). Empty without one.
        "run_hours": fuel_curve.run_hours(n),
        # CAPEX going into storage (StorageUnit + Store), expansion only.
        # Useful as a quick "how much of the investment is storage?" KPI.
        "storage_capex_expansion": storage_capex_expansion,
        "storage_capex_expansion_lifetime": storage_capex_expansion_lifetime,
        # False when ANY component class's upfront cost could not be resolved.
        # Every `*_lifetime` field above and in `by_component` below is then
        # `null` for the affected class AND for the totals that contain it.
        # The flag is the summary, the nulls are the wire signal: consumers
        # need both, the flag so one banner can explain a blank KPI, the nulls
        # so a consumer that ignores the flag still cannot format a zero.
        # Annualised CAPEX, OPEX and the grand total are unaffected — they come
        # from `n.statistics()` and owe nothing to the upfront-cost resolve.
        "capex_lifetime_available": capex_lifetime_available,
        "by_component": [
            {
                "component": c,
                "capex": v["capex"],
                "capex_lifetime": _class_lifetime(capex_lifetime_by_class, c),
                "capex_expansion": v.get("capex_expansion", 0.0),
                "capex_expansion_lifetime": _class_lifetime(
                    capex_expansion_lifetime_by_class, c),
                "opex": v["opex"],
                "fom": v.get("fom", 0.0),
                "total": v["capex"] + v["opex"],
            }
            for c, v in sorted(by_class.items())
        ],
        "by_carrier": sorted(by_carrier, key=lambda r: r["total"], reverse=True),
        # Empty list on single-period networks. Frontend uses this only when
        # `selectedPeriod != null` to render period-scoped CAPEX/OPEX.
        "by_period": by_period_list,
    }
