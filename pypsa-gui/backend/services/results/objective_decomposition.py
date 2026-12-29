"""
Objective decomposition for `/results/objective_decomposition`.

Lifted from `routers.results` in the Phase 3 follow-up. Phase 2 deferred this
handler because its body CALLED the `get_cost_breakdown` route function and
inspected the result for a 204 `Response`. The router still makes that call —
so the gate, the 204 and the `_state` read all stay there — and passes the
result in as `cost_breakdown`. The `isinstance(cb, dict)` check is unchanged
and covers every shape the router can hand over: a payload dict, a `Response`,
or `None`.
"""
from __future__ import annotations

import logging

logger = logging.getLogger("pypsa_gui.results")

# (component class, nominal attribute) for every capacity-bearing class.
_NOMINAL = (
    ("Generator", "p_nom"), ("StorageUnit", "p_nom"), ("Store", "e_nom"),
    ("Link", "p_nom"), ("Line", "s_nom"), ("Transformer", "s_nom"),
)


def _fixed_cost_by_period(n, cfg) -> dict:
    """
    Per investment period (``None`` on a flat network), the fixed cost the
    LP charged and the fixed cost it never saw, both UNWEIGHTED (one period's
    worth, before any years or objective weighting):

      * ``extendable``     — Σ (capital_cost + fom_cost) × nom_opt over
                             extendable assets active in the period. This is
                             exactly the LP's capacity term (PyPSA charges
                             `periodized_cost` on the full optimised capacity
                             of every active extendable; measured on flat and
                             multi-period networks, see
                             tests/test_fom_reconciliation.py).
      * ``nonextendable``  — the same over NON-extendable active assets.
                             `n.statistics()` counts these, the LP does not:
                             their capacity is fixed, so their cost is a
                             constant the optimiser never carries.

    Computed inside the same periodized-cost fill the solve and every report
    use, so `capital_cost` is annuitised with the configured defaults and
    `fom_cost` is on the per-horizon basis the LP charged.
    """
    import pandas as pd

    from services.period_utils import in_the_run
    from services.solver_service import SolverConfig
    from services.solver.periodized_costs import periodized_cost_view

    cfg = cfg if cfg is not None else SolverConfig()
    is_mp = isinstance(n.snapshots, pd.MultiIndex)
    periods = list(n.investment_periods) if is_mp else [None]
    out = {p: {"extendable": 0.0, "nonextendable": 0.0} for p in periods}
    with periodized_cost_view(n, cfg) as view:
        for cls, nom in _NOMINAL:
            comp = view.c[cls]
            df = comp.static
            if df.empty or f"{nom}_opt" not in df.columns:
                continue
            rate = comp.capital_cost.reindex(df.index).fillna(0.0)
            if "fom_cost" in df.columns:
                rate = rate + df["fom_cost"].fillna(0.0)
            cost = rate * df[f"{nom}_opt"].fillna(df[nom]).fillna(0.0)
            ext_col = f"{nom}_extendable"
            ext = (df[ext_col].fillna(False).astype(bool) if ext_col in df.columns
                   else pd.Series(False, index=df.index))
            for p in periods:
                if p is None:
                    active = pd.Series(df.index.isin(in_the_run(df).index), index=df.index)
                else:
                    active = view.get_active_assets(cls, p).reindex(df.index).fillna(False).astype(bool)
                out[p]["extendable"] += float(cost[ext & active].sum())
                out[p]["nonextendable"] += float(cost[~ext & active].sum())
    return out


def _bridge(n, cost_breakdown, cfg) -> dict:
    """
    Explain `lp_total − cost_breakdown.total` with named terms:

        lp_total = cost_breakdown_total
                   − nonextendable_fixed_cost_eur
                   + period_weighting_adjustment_eur
                   − reserve_revenue_eur      (DC 06; present only with reserves)
                   + battery_wear_eur         (REAL-RATE issue 05; present only where charged)
                   + residual_gap_eur

      * ``nonextendable_fixed_cost_eur`` — fixed cost of assets the LP could
        not size (years-weighted, the reporting basis). The golden fixture's
        non-extendable Line alone is EUR 7.5 bn of it.
      * ``period_weighting_adjustment_eur`` — reporting weights each period
        by `investment_period_weightings.years` (undiscounted money actually
        spent); the LP weights it by `.objective` (1.0 by default, PV × years
        under auto-discount). Applied to what the LP charges: OPEX and the
        extendable fixed cost.
      * ``residual_gap_eur`` — whatever those do not explain: custom LP terms
        (the curtailment-subsidy wrapper, VOLL slacks, the DSR slack
        generators the `dsr_price_eur_per_mwh` tier adds — price × Σ w·p of
        the shed load; a design solve records it per bus in
        `buses_t["ic_dsr_p"]` — and an objective scale not yet reverted).
        Zero on a plain solve.

    `lp_basis_total` is the reported cost re-expressed on the LP's basis, so
    `residual_gap_eur = lp_total − lp_basis_total`.
    """
    import pandas as pd

    from services.period_utils import period_years_map, years_for_period

    fixed = _fixed_cost_by_period(n, cfg)
    is_mp = isinstance(n.snapshots, pd.MultiIndex)
    years_map = period_years_map(n)
    by_period = {}
    for e in cost_breakdown.get("by_period") or []:
        try:
            by_period[int(e["period"])] = e
        except (TypeError, ValueError, KeyError):
            continue
    # The weights the LP priced each period with: `auto_discount_periods` sets
    # PV × years for the solve and restores the network's own afterwards
    # (template-e2e 18), so the restored `ipw.objective` is not what it charged.
    # Read from the solve's stamp, never from today's config (the rate or the
    # toggle may have changed since). No stamp: "unknown", priced as before.
    from services.solver.assumptions import UNKNOWN, solve_discount

    stamp = solve_discount(n)
    disc = stamp if isinstance(stamp, dict) else None
    if disc is not None and any(p is not None and int(p) not in disc["factors"] for p in fixed):
        # A period the stamp does not price (the network's periods changed since the solve):
        # the weights the LP used are not known, so the discount reads unknown (GK B F5).
        stamp, disc = UNKNOWN, None

    def lp_weight(p) -> float:
        if p is None:
            return 1.0
        return (disc["factors"][int(p)] if disc is not None
                else float(n.investment_period_weightings.at[p, "objective"]))

    lp_basis = 0.0
    nonext_reported = 0.0
    for p, f in fixed.items():
        if p is None:
            years = 1.0
            opex_raw = float(cost_breakdown.get("opex", 0.0) or 0.0)
        else:
            years = years_for_period(years_map, p)
            entry = by_period.get(int(p))
            # by_period OPEX is already × years; one period's worth is / years.
            opex_raw = (float(entry["opex"]) / years) if entry and years else 0.0
        lp_basis += lp_weight(p) * (opex_raw + f["extendable"])
        nonext_reported += years * f["nonextendable"]
    # AS-12: the PCS/STATCOM capital cost is in the objective and in `cost_breakdown`, but in no component.
    from services.solver.pcs_statcom import cost_terms

    lp_basis += sum(cost_terms(n, lp_weight).values())
    # DC 06: reserve capacity revenue is in the objective (negative), in no component.
    from services.solver.reserve_products import objective_revenue

    reserve = objective_revenue(n)
    # The cells' cost above their stated life at the use they get: in the objective, no payment, in no component.
    from services.solver.battery_wear import charged

    worn = charged(n)
    wear = sum(w["objective_eur"] for w in worn)
    cb_total = float(cost_breakdown["total"])
    # U2 WP10 removed the decision study's `demand_charge_eur` term (F1-B4):
    # a site demand charge is an Investment Case commercial term, which
    # reaches `cost_breakdown` as the "Commercial" component
    # (`cost_rows.commercial_cost_terms`, from what the solve COMMITTED). A
    # network solved before U2 may still carry F1-B4's
    # `n.meta["pypsa_gui_solve_demand_charge"]`; it is ignored.
    return {
        "nonextendable_fixed_cost_eur": nonext_reported,
        "period_weighting_adjustment_eur": lp_basis - (cb_total - nonext_reported),
        "lp_basis_total": lp_basis - reserve + wear,
        "is_multi_period": is_mp,
        "discount": (UNKNOWN if stamp == UNKNOWN else None if disc is None
                     else {"ref_year": disc["ref_year"], "real_rate": disc["real_rate"]}),
        **({"reserve_revenue_eur": reserve} if reserve else {}),
        **({"battery_wear_eur": wear} if wear else {}),
    }


def _existing_asset_constant(n, constant):
    """The part of the objective constant that is existing assets' fixed cost, or None when it cannot be told.

    The curtailment-cost wrapper (``services/solver/objective.py`` ``_wrap_with_curtailment_cost``) adds an
    implied capacity term for each fixed-size generator with a curtailment cost on top of PyPSA's own
    constant, so the constant is then ``baseline + implied`` and only the baseline is the assets' fixed cost
    (GK B3 on #2140). With no such generator the whole constant is. With one, the baseline is known only
    when this process captured it before the solve; it does not survive a reload.
    """
    if constant is None:
        return None
    try:
        gens = n.generators
        if "curtailment_cost" not in gens.columns:
            return float(constant)
        fixed = ~gens["p_nom_extendable"].astype(bool)
        if not bool(((gens["curtailment_cost"].fillna(0.0) > 0.0) & fixed).any()):
            return float(constant)
    except Exception:
        return None
    baseline = getattr(n, "_baseline_objective_constant", None)
    return float(baseline) if baseline is not None else None


def compute_objective_decomposition(n, cost_breakdown, cfg=None):
    """
    Decompose ``n.objective + n.objective_constant`` into its LP-side
    components and reconcile it with ``cost_breakdown.total``. Always returns
    a dict; every field degrades to ``None`` rather than raising, and
    non-finite floats are nulled for JSON safety.

    ``gap_eur`` / ``gap_pct`` keep their meaning (LP total minus reported
    total). The bridge fields say where that gap comes from — see `_bridge`.
    A plain solve reconciles to a ``residual_gap_eur`` of ~0; anything left
    there is an LP term the reporting surfaces do not model. ``cfg`` is the
    solver config the network was priced under (``None`` → defaults).
    """
    import math as _math
    out: dict = {
        "n_objective": None,
        "n_objective_constant": None,
        "lp_total": None,
        "baseline_objective_constant": None,
        "pypsa_gui_objective_scale": None,
        "cost_breakdown_total": None,
        "gap_eur": None,
        "gap_pct": None,
        # What `lp_total` covers: "horizon" (one LP priced the whole run),
        # "last_period" (myopic: the final period's LP only) or "last_window"
        # (rolling: the final window's LP only). Only "horizon" is the run's cost.
        "lp_total_scope": "horizon",
        # Multi-period myopic mode only: per-period (variable, constant) captured
        # by _run_myopic_foresight. Their sum is NOT the horizon cost: capacity
        # frozen by an earlier period carries no capex in later LPs (see
        # routers/simulation._compute_run_objective), so it is named for what it is.
        "myopic_period_objectives": None,
        "myopic_lp_sum": None,
        # Reconciliation bridge: gap_eur = −nonextendable_fixed_cost_eur
        #   + period_weighting_adjustment_eur + residual_gap_eur.
        "nonextendable_fixed_cost_eur": None,
        "period_weighting_adjustment_eur": None,
        "lp_basis_total": None,
        "residual_gap_eur": None,
        "residual_gap_pct": None,
        "discount": None,
    }
    if getattr(cfg, "solve_strategy", "full") == "rolling":
        out["lp_total_scope"] = "last_window"
    # Per-period myopic objectives, if present.
    me = getattr(n, "_myopic_period_objectives", None)
    if isinstance(me, list) and me:
        try:
            out["myopic_period_objectives"] = [
                {"period": int(p), "variable": float(v), "constant": float(c), "total": float(v + c)}
                for (p, v, c) in me
            ]
            out["myopic_lp_sum"] = sum(v + c for (_, v, c) in me)
            out["lp_total_scope"] = "last_period"
        except Exception:
            pass
    try:
        out["n_objective"] = float(n.objective) if getattr(n, "objective", None) is not None else None
    except Exception:
        pass
    try:
        out["n_objective_constant"] = float(getattr(n, "objective_constant", 0.0) or 0.0)
    except Exception:
        out["n_objective_constant"] = float(getattr(n, "_objective_constant", 0.0) or 0.0)
    try:
        out["baseline_objective_constant"] = float(getattr(n, "_baseline_objective_constant", 0.0) or 0.0)
    except Exception:
        pass
    out["existing_asset_constant"] = _existing_asset_constant(n, out["n_objective_constant"])
    try:
        out["pypsa_gui_objective_scale"] = float(getattr(n, "_pypsa_gui_objective_scale", 1.0) or 1.0)
    except Exception:
        pass
    if out["n_objective"] is not None and out["n_objective_constant"] is not None:
        out["lp_total"] = out["n_objective"] + out["n_objective_constant"]
    # Try cost_breakdown.total — call the function directly to avoid an HTTP round-trip.
    try:
        cb = cost_breakdown
        if isinstance(cb, dict) and "total" in cb:
            out["cost_breakdown_total"] = float(cb["total"])
            if out["lp_total"] is not None:
                gap = out["lp_total"] - out["cost_breakdown_total"]
                out["gap_eur"] = gap
                if abs(out["cost_breakdown_total"]) > 1e-9:
                    out["gap_pct"] = gap / out["cost_breakdown_total"] * 100.0
    except Exception:
        pass
    # Bridge the gap. Skipped under myopic foresight and rolling horizon:
    # `n.objective` is then only the last period's or window's LP (see
    # `lp_total_scope`), so there is no single LP total to reconcile against —
    # see services/cost_totals.py.
    if (isinstance(cost_breakdown, dict) and "total" in cost_breakdown
            and out["lp_total"] is not None and out["lp_total_scope"] == "horizon"):
        try:
            b = _bridge(n, cost_breakdown, cfg)
            out["nonextendable_fixed_cost_eur"] = b["nonextendable_fixed_cost_eur"]
            out["period_weighting_adjustment_eur"] = b["period_weighting_adjustment_eur"]
            out["lp_basis_total"] = b["lp_basis_total"]
            out["discount"] = b["discount"]
            if "reserve_revenue_eur" in b:
                out["reserve_revenue_eur"] = b["reserve_revenue_eur"]
            if "battery_wear_eur" in b:
                out["battery_wear_eur"] = b["battery_wear_eur"]
            residual = out["lp_total"] - b["lp_basis_total"]
            out["residual_gap_eur"] = residual
            if abs(b["lp_basis_total"]) > 1e-9:
                out["residual_gap_pct"] = residual / b["lp_basis_total"] * 100.0
        except Exception:
            logger.exception(
                "objective_decomposition bridge failed; gap_eur is reported "
                "without its breakdown",
            )
    # Per battery: the life the sizing charged its cells for. Also where there is no single LP total.
    from services.solver.battery_wear import by_asset, charged, not_charged, out_of_range, unreadable

    if worn := charged(n):
        out["battery_wear"] = worn
        # On the cost totals' basis (undiscounted, over each period's years), unlike `battery_wear_eur`.
        out["battery_wear_total_eur"] = sum(v for years in by_asset(n).values() for v in years.values())
    if unreadable(n):
        out["battery_wear_unreadable"] = True
    if missing := not_charged(n, cfg):
        out["battery_wear_not_charged"] = missing
        if impossible := out_of_range(n, cfg):
            out["battery_wear_out_of_range"] = impossible
    # Sanity: replace NaN/Inf with None for JSON safety.
    for k, v in list(out.items()):
        if isinstance(v, float) and not _math.isfinite(v):
            out[k] = None
    return out
