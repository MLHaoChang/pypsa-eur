"""
Economics comparison: revenue, OPEX, CAPEX, LCOE per carrier, per-asset LCOH.

Moved from `routers/compare.py`. `routers.compare` re-exports every name here
under the same name — or wraps it, where the function now takes the solver
config / result lookup as keyword-only arguments instead of reading router
state — so no call site changed. See the decomposition spec, Phase 3 addendum.

math / pandas are imported locally inside functions where the router did the
same; module-level imports below are only what the bodies reference at module
scope.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from models.schemas import (
    AssetLCOHEntry,
    CarrierEconomics,
    CarrierPeriodValue,
    EconomicsComparison,
)
from services.compare.support import (
    _active_years_lookup,
    _CLS_TO_ATTR,
    _build_snapshot_weights,
    _per_period_groupby,
    _periodized_lookup,
    _safe_capital_cost,
)
from services import period_utils
from services.process_products import product_value, shortfalls
from services.results.load_frames import corrected_marginal_prices
from services.solver.process_uc import commitment_cost_t


if TYPE_CHECKING:
    import pandas as pd


def hourly_marginal_cost(n, component: str | None, name: str, sns) -> pd.Series | None:
    """The time-varying price `<component>_t.marginal_cost[name]` over `sns`, or None.

    Reports walk 01 (GK B E1) and 12: a time-varying price (the hub templates' hourly grid
    supply, an electrolyser's hourly VOM) is what the LP charges, hour by hour; the static
    column is 0 there. None for a row with no such series, which keeps the static path
    unchanged. Shared by this module and `services.results.lcoh`, so the two LCOH figures
    read the same price.
    """
    tv = getattr(getattr(n, f"{component}_t", None), "marginal_cost", None) if component else None
    if tv is None or name not in tv.columns:
        return None
    return tv[name].reindex(sns).fillna(0.0).astype(float)


def vom_t(flow: pd.Series, hourly_mc: pd.Series | None, static_mc: float, weights: pd.Series) -> pd.Series:
    """The variable O&M an asset pays each hour, in EUR: flow x price x objective weight.

    The price is the hourly series (`hourly_marginal_cost`) when the asset has one, the static
    `marginal_cost` otherwise, and it is booked as the LP charges it, negative prices included
    (GK B on #2527: the static path used to book only a price > 0). A non-finite price in an
    hour books nothing for that hour, and every other hour books as priced (GK B on #2527: one
    infinite hour used to zero the asset's whole VOM). Shared by this module's dispatch walk and
    per-asset LCOH and by `services.results.lcoh`, so every VOM figure applies the same rule.
    """
    import numpy as _np

    price = hourly_mc if hourly_mc is not None else flow * 0.0 + static_mc
    price = price.where(_np.isfinite(price), 0.0)
    return flow * price * weights


def running_cost_t(n, component: str | None, name: str, flow: pd.Series, hourly_mc: pd.Series | None,
                   static_mc: float, weights: pd.Series) -> pd.Series:
    """`vom_t` plus what a committed unit pays beside its output (`process_uc.commitment_cost_t`: stand-by,
    starts, stops), in EUR: all of what the solve paid to run it. ``component`` as in `hourly_marginal_cost`."""
    cost = vom_t(flow, hourly_mc, static_mc, weights)
    comp = {"generators": "Generator", "links": "Link"}.get(component)
    committed = commitment_cost_t(n, comp, name) if comp else None
    return cost if committed is None else cost + committed.reindex(flow.index).fillna(0.0) * weights


def link_efficiency_t(n, name: str, static_eff: float, sns) -> float | pd.Series:
    """A Link's efficiency to bus1 as the LP reads it (E1-06): its hourly series over `sns` (a heat pump's
    COP), else the single value. Validation refuses a series with gaps; a gap reads the single value here."""
    tv = n.links_t.get("efficiency")
    if tv is None or name not in tv.columns:
        return static_eff
    return tv[name].reindex(sns).fillna(static_eff).astype(float)


def link_output_t(p0: pd.Series, efficiency: float | pd.Series, energy_weights: pd.Series) -> pd.Series:
    """A conversion Link's hourly output at bus1, in weighted MWh: forward flow x efficiency x energy weight.

    Reports issue 18: the LCOH denominator. Only p0 > 0 produces (a reverse-flow hour is the
    link running backwards, not output), and output is energy, so it takes the generators
    weight (`snapshot_weights(n, "generators")`, `_build_snapshot_weights(n, "generators")` here),
    not the objective one. Shared by this
    module's per-asset LCOH and `services.results.lcoh`, so the two EUR/MWh figures agree.
    """
    return p0.clip(lower=0) * efficiency * energy_weights


def _compute_economics_summary(n, periods, is_multi, has_solve, prices_from_state: bool = True,
                               lost_load_cap: dict | None = None, *, cfg=None, result_df=None,
                               price_limit: str | None = None) -> EconomicsComparison:
    """
    Per-carrier economic summary for the Economics comparison tab.

    For each generator/storage_unit in the network, accumulate four
    quantities into a per-carrier bucket:

      * dispatch (MWh)    — Σ p × generators_weight × period_year (ENERGY basis)
      * revenue (€)       — Σ p × bus_marginal_price × objective_weight
      * opex   (€)        — Σ p × marginal_cost × objective_weight
      * capex  (€/yr)     — p_nom_opt × annuitised_capital_cost

    Energy (dispatch_mwh) is weighted by ``snapshot_weightings.generators``;
    cost quantities by ``snapshot_weightings.objective``. See the weight setup
    below — this keeps the per-carrier GWh equal to the Compare Dispatch tab and
    n.statistics(), while LCOE's numerator stays on the cost basis.

    LCOE per carrier is then computed POST-roll-up:
      ``LCOE = (Σ capex + Σ opex) / Σ dispatch_MWh``

    A few subtle choices:

      * Storage discharge counts as dispatch for the revenue line so the
        battery's arbitrage profit shows up (and matches what dispatch's
        energy-mix chart already reports). Charging is excluded — it would
        artificially deflate net revenue.
      * Capex is attributed to its build_year period (matching CAPACITY's
        rule). Pre-existing assets (build_year outside the horizon) still
        contribute to the aggregate but not to a specific period.
      * Per-period LCOE uses the period's capex + opex over the period's
        dispatch — i.e., each year stands on its own, no cross-period
        amortization.
    """
    import math as _math

    import pandas as pd
    if not has_solve:
        return EconomicsComparison()

    # COST quantities (opex, revenue, curtailment, lost-load, storage charge
    # cost) use the `objective` weighting column; ENERGY quantities
    # (dispatch_mwh — the LCOE denominator) use `generators`, matching PyPSA's
    # n.statistics() and the Compare Dispatch tab (_compute_dispatch_summary).
    # When the two columns are equal (the common single-weight case) these are
    # identical; they diverge only under representative-week weighting, where
    # energy must follow `generators` or the Economics-tab GWh disagree with the
    # Dispatch tab for the same carrier.
    weights = _build_snapshot_weights(n)                       # objective → COST
    energy_weights = _build_snapshot_weights(n, "generators")  # generators → ENERGY
    sns = n.snapshots
    # Per-snapshot bus marginal price — needed for revenue. Average across
    # buses is wrong for locational pricing; use each generator's home bus.
    # Curtailment-cost-corrected bus marginal prices — the SAME merit-order
    # correction the per-asset Results tab (asset_economics) applies, via a
    # shared helper. Without it, storage charge-cost / revenue here priced
    # against the raw (subsidy-distorted) dual, so the per-carrier LCOE diverged
    # from the per-asset LCOS by the curtailment-subsidy term (battery 148 vs
    # 153 EUR/MWh). Lazy import avoids the simulation<->projects import cycle.
    # `prices_from_state`: True for the LIVE Results endpoint (read the LP-stage
    # `_state` snapshot, matching asset_economics); False for a loaded Compare
    # bundle (read temp_n's own duals, never the live network's cached snapshot).
    try:
        bus_prices = corrected_marginal_prices(n, from_state=prices_from_state, result_df=result_df)
    except Exception:
        bus_prices = getattr(n.buses_t, "marginal_price", None) if hasattr(n, "buses_t") else None

    # Per-asset annuitised capital_cost, resolved once via the SAME
    # `periodized_capital_costs` path `asset_economics` / `cost_breakdown` /
    # `asset_costs` use — see `_periodized_lookup`'s docstring.
    pcc = _periodized_lookup(n, cfg=cfg)
    # Years each asset is charged fixed cost per period (0 where inactive);
    # None on a flat network. Same rule as cost_breakdown / asset_economics.
    _active_of = _active_years_lookup(n)

    # Investment-period weightings — years × period. Default 1.0 each. Used
    # to scale annuitised CAPEX commitment from a single-year cost to the
    # period's total commitment (annual_cost × years_in_period).
    ipw_years: dict = period_utils.period_years_map(n)

    # Same vintage_results dict that the capacity summary consumes — gives
    # us per-period p_nom_opt attribution that the collapsed dataframe row
    # loses after the solver restores vintages to their parent. Without
    # this, CAPEX bookkeeping would lump every asset's annual cost under
    # the parent's (often pre-horizon) build_year — making per-period
    # CAPEX columns zero and per-period LCOE degenerate to marginal_cost.
    vintage_root = (n.meta or {}).get("vintage_results", {})
    if not isinstance(vintage_root, dict):
        vintage_root = {}

    def _vintage_handled(cls_name: str, parent_name: str) -> bool:
        block = vintage_root.get(cls_name)
        return isinstance(block, dict) and parent_name in block

    by_carrier: dict[str, dict] = {}

    # AS-11: a split storage (tagged Store + charger/discharger Links) is booked as the equal StorageUnit, in its
    # Store's carrier: the three rows' capex under that carrier, and one AC-side storage dispatch (below). Picked
    # by the inventory's own Link names, never by carrier, so other Links stay in the generic walk.
    from services.solver.storage_inventory import results_splits, split_signed_ac_p
    _splits = results_splits(n)
    _split_carrier: dict[tuple[str, str], str] = {}
    for e in _splits:
        c = (e.carrier or "unknown").lower()
        _split_carrier.update({("Store", e.name): c, ("Link", e.charger): c, ("Link", e.discharger): c})
    _split_links = {e.charger for e in _splits} | {e.discharger for e in _splits}

    def _bucket(carrier: str) -> dict:
        if carrier not in by_carrier:
            by_carrier[carrier] = {
                "dispatch_mwh":  {"total": 0.0, "by_period": {}},
                "revenue_eur":   {"total": 0.0, "by_period": {}},
                # `opex_eur` is the headline TOTAL (gen + charge + curtailment
                # + lost_load). The split buckets below let the user see WHAT
                # the OPEX consists of per carrier.
                "opex_eur":      {"total": 0.0, "by_period": {}},
                "gen_cost_eur":            {"total": 0.0, "by_period": {}},
                "storage_charge_cost_eur": {"total": 0.0, "by_period": {}},
                "curtailment_cost_eur":    {"total": 0.0, "by_period": {}},
                "lost_load_cost_eur":      {"total": 0.0, "by_period": {}},
                "capex_eur":     {"total": 0.0, "by_period": {}},
                # Grid-to-process shortfall (ticket 04): product not delivered, at its lost-production value. Lost
                # revenue, never in opex. None until a shortfall generator is seen; "unavailable" when one has no
                # value (ADR-0001).
                "lost_production_eur": None,
                "lost_production_flag": None,
            }
        return by_carrier[carrier]

    def _accum(bucket: dict, total_val: float, pp_vals: dict[str, float]) -> None:
        bucket["total"] += total_val
        for p, v in pp_vals.items():
            bucket["by_period"][p] = bucket["by_period"].get(p, 0.0) + v

    def _capex_commitment(cc_per_mw_yr: float, p_nom: float,
                          build_year, lifetime, active: dict | None = None,
                          ) -> tuple[float, dict[str, float]]:
        """
        Annuitised CAPEX commitment across the horizon — FULL-HORIZON basis.

        Returns ``(total_horizon_eur, by_period_eur)`` where:

          * ``total``       = annual_cost × Σ ipw.years over ALL horizon periods
          * ``by_period[P]`` = annual_cost × ipw.years[P]  (every period)

        This matches PyPSA's ``n.statistics()`` / ``/results/cost_breakdown``,
        the per-asset ``/results/asset_economics`` tab, and the Compare
        Capacity tab (``_compute_total_annuitised_capex``) — so the Economics
        comparison reconciles with all of them.

        Previously this gated each period on build-year "active" years
        (``build_year ≤ P < build_year + lifetime``), which UNDER-counted capex
        for capacity built in later vintages: a battery whose 477 MW is mostly
        built in 2027-28 accrued only ~1.2 years of annuity (€49.5 M) instead
        of the authoritative full-horizon €122.9 M reported everywhere else.
        ``build_year`` / ``lifetime`` are kept as parameters (the vintage walk
        passes them) but no longer reduce the commitment.

        What DOES reduce it now is ``active``: the asset ROW's own activity
        per period (`period_utils.active_period_years` — PyPSA's
        `get_active_assets` on the static row, the rule `cost_breakdown`'s
        statistics and the LP apply). For a vintage parent that is the
        parent's activity, not each vintage's build year, so the battery case
        above still reads its full-horizon figure; what changes is that an
        asset whose own lifetime ends inside the horizon stops being charged
        for the periods after it retires.

        Flat (single-period) networks short-circuit to one annual cost on
        the total bucket; ``by_period`` is empty (matches every other
        per-period field's flat-network behaviour).
        """
        if cc_per_mw_yr <= 0 or p_nom <= 1e-9 or not _math.isfinite(p_nom):
            return 0.0, {}
        annual = cc_per_mw_yr * p_nom  # €/yr
        if not is_multi or not periods:
            return annual, {}
        total = 0.0
        pp: dict[str, float] = {}
        for P in periods:
            # `active` (period -> years charged, 0 where the asset is not
            # active) is the asset's own activity; without it every period
            # is charged, the old full-horizon behaviour.
            if active is not None:
                years_in_P = float(active.get(int(P), 0.0))
            else:
                years_in_P = period_utils.years_for_period(ipw_years, P)
            commitment = annual * years_in_P
            pp[str(P)] = commitment
            total += commitment
        return total, pp

    def _row_active(row, cls_name: str) -> dict | None:
        """Per-period years charged for this asset row (None → all periods)."""
        if _active_of is None:
            return None
        return _active_of(row, _CLS_TO_ATTR[cls_name])

    def _walk_capex_vintage(cls_name: str, df) -> None:
        """
        Per-vintage CAPEX attribution. Pulls each vintage row's
        ``p_nom_opt`` and ``build_year`` from ``n.meta["vintage_results"]``
        — the only place the per-period breakdown survives the post-solve
        collapse onto the parent.
        """
        block = vintage_root.get(cls_name)
        if not isinstance(block, dict) or df is None or df.empty:
            return
        for parent_name, payload in block.items():
            if parent_name not in df.index:
                continue
            row = df.loc[parent_name]
            carrier = _split_carrier.get((cls_name, parent_name), str(row.get("carrier", "unknown") or "unknown").lower())
            cc = _safe_capital_cost(row, pcc, _CLS_TO_ATTR[cls_name])
            if cc <= 0:
                continue
            lt = row.get("lifetime") if "lifetime" in df.columns else None
            # Pre-existing capacity that came pre-build — annuitise under
            # the parent's build_year, treated as always-active when that
            # year is outside the horizon.
            try:
                ini = float(payload.get("initial_capacity") or 0)
            except (TypeError, ValueError):
                ini = 0.0
            if _math.isfinite(ini) and ini > 0:
                total, pp = _capex_commitment(cc, ini, row.get("build_year"), lt, _row_active(row, cls_name))
                _accum(_bucket(carrier)["capex_eur"], total, pp)
            for entry in payload.get("periods") or []:
                try:
                    opt = float(entry.get("p_nom_opt") or 0)
                except (TypeError, ValueError):
                    continue
                if not _math.isfinite(opt) or opt <= 1e-9:
                    continue
                total, pp = _capex_commitment(cc, opt, entry.get("build_year"), lt, _row_active(row, cls_name))
                _accum(_bucket(carrier)["capex_eur"], total, pp)

    def _walk_capex_plain(cls_name: str, df, nom: str) -> None:
        """
        Per-asset CAPEX for assets WITHOUT a vintage_results entry —
        uses the dataframe row's full ``p_nom_opt`` (which equals
        ``p_nom`` for non-extendable assets, so commitment = annual cost
        of the existing fleet).
        """
        if df is None or df.empty:
            return
        opt_col = f"{nom}_opt"
        if opt_col not in df.columns:
            return
        for asset_name in df.index:
            if _vintage_handled(cls_name, asset_name):
                continue
            row = df.loc[asset_name]
            carrier = _split_carrier.get((cls_name, asset_name), str(row.get("carrier", "unknown") or "unknown").lower())
            cc = _safe_capital_cost(row, pcc, _CLS_TO_ATTR[cls_name])
            if cc <= 0:
                continue
            try:
                opt = float(row[opt_col])
            except (TypeError, ValueError):
                continue
            if not _math.isfinite(opt) or opt <= 1e-9:
                continue
            lt = row.get("lifetime") if "lifetime" in df.columns else None
            total, pp = _capex_commitment(cc, opt, row.get("build_year"), lt, _row_active(row, cls_name))
            _accum(_bucket(carrier)["capex_eur"], total, pp)

    def _mc_series(component, name):
        return hourly_marginal_cost(n, component, name, sns)

    def _walk_dispatch_side(df, t_p_df, storage: bool = False, component: str | None = None) -> None:
        """
        Per-asset DISPATCH + OPEX + REVENUE. CAPEX is handled separately
        above so the active-period attribution can be vintage-aware.
        """
        if df is None or df.empty or t_p_df is None or t_p_df.empty:
            return
        for asset_name in df.index:
            if asset_name not in t_p_df.columns:
                continue
            row = df.loc[asset_name]
            carrier = str(row.get("carrier", "unknown") or "unknown").lower()
            try:
                series = t_p_df[asset_name].reindex(sns).fillna(0.0).astype(float)
            except Exception:
                continue
            if df is n.generators and asset_name in shortfall_gens:
                continue            # booked from the accessor below (lost production, never an expense)
            if df is n.links and asset_name in _split_links:
                continue            # booked with its split storage (`_walk_split_storage`)
            b = _bucket(carrier)
            # Storage: split the signed series into discharge (positive) and
            # charge (negative magnitude). The dispatch + revenue series use
            # discharge only — matching the dispatch summary's choice and
            # `/results/storage_dispatch`. The CHARGE COST (= bus_price ×
            # |charge| × weight) is added to opex_eur so the per-carrier LCOE
            # reflects what the storage operator actually pays for energy.
            # Without this, LCOE for storage under-counts the round-trip cost
            # → on a network with negative bus prices during charging hours
            # (solar curtailment) the gap with per-asset LCOS reaches several
            # €/MWh (user-flagged: Battery 1 showed 19.6 €/MWh here vs 16.4
            # in asset_economics; the 3.2 difference was exactly the missing
            # charge_cost term).
            is_storage_carrier = df is n.storage_units or storage
            if is_storage_carrier:
                discharge_series = series.clip(lower=0)
                charge_series = (-series).clip(lower=0)
                weighted = discharge_series * energy_weights
            else:
                discharge_series = series
                charge_series = None
                weighted = series * energy_weights
            mwh_total = float(weighted.sum())
            if not _math.isfinite(mwh_total):
                continue
            mwh_pp = _per_period_groupby(weighted, sns, is_multi)
            _accum(b["dispatch_mwh"], mwh_total, mwh_pp)

            mc_t = _mc_series(component, asset_name)
            try:
                mc = float(row["marginal_cost"]) if "marginal_cost" in df.columns else 0.0
            except (TypeError, ValueError):
                mc = 0.0
            # p (p0, p_dispatch) x the hour's price x weight, every hour as the objective has it.
            # Both the headline opex AND the gen_cost split bucket get the VOM contribution. For
            # storage_units this is the discharge VOM only; the charge cost has its own bucket below.
            opex_t = running_cost_t(n, component, asset_name, discharge_series, mc_t, mc, weights)
            if float(opex_t.abs().sum()) > 0:
                opex_total = float(opex_t.sum())
                opex_pp = _per_period_groupby(opex_t, sns, is_multi)
                _accum(b["opex_eur"], opex_total, opex_pp)
                _accum(b["gen_cost_eur"], opex_total, opex_pp)

            is_link = df is n.links
            if is_link and bus_prices is not None and not bus_prices.empty:
                # Links carry `bus0`/`bus1`(/`bus2`…) and NO `bus` column, so
                # the generic branch below silently skipped them and every
                # pure-link carrier's Revenue rendered a fabricated 0.00 —
                # measured in the 2026-08-14 sweep: h2 showed 0.0 here against
                # asset_economics' 0.2136903 MEUR for the same electrolyzer.
                # Convention mirrors /results/asset_economics' link rows term
                # for term: NET revenue = Σ over output ports of
                # (-p{i} × price_bus{i}) minus the input cost (p0 × price_bus0),
                # all on the cost weighting basis. `series` here is links_t.p0.
                try:
                    net_t = pd.Series(0.0, index=sns)
                    for col in df.columns:
                        if not (col.startswith("bus") and col[3:].isdigit() and col != "bus0"):
                            continue
                        bus_n = row.get(col)
                        if not bus_n or bus_n not in bus_prices.columns:
                            continue
                        p_n_df = getattr(n.links_t, f"p{col[3:]}", None)
                        if p_n_df is None or asset_name not in getattr(p_n_df, "columns", []):
                            continue
                        out_n = -p_n_df[asset_name].reindex(sns).fillna(0.0).astype(float)
                        net_t = net_t + out_n * bus_prices[bus_n].reindex(sns).fillna(0.0).astype(float)
                    bus0 = row.get("bus0")
                    if bus0 and bus0 in bus_prices.columns:
                        net_t = net_t - series * bus_prices[bus0].reindex(sns).fillna(0.0).astype(float)
                    rev_t = net_t * weights
                    _accum(b["revenue_eur"], float(rev_t.sum()),
                           _per_period_groupby(rev_t, sns, is_multi))
                except Exception:
                    pass

            bus = row.get("bus") if "bus" in df.columns else None
            if bus_prices is not None and not bus_prices.empty and bus in bus_prices.columns:
                try:
                    bp_series = bus_prices[bus].reindex(sns).fillna(0.0).astype(float)
                    rev_t = discharge_series * bp_series * weights
                    rev_total = float(rev_t.sum())
                    rev_pp = _per_period_groupby(rev_t, sns, is_multi)
                    _accum(b["revenue_eur"], rev_total, rev_pp)
                    # Storage charge cost — split into its own bucket AND
                    # added to the total opex_eur so the LCOE accounting
                    # matches /api/results/asset_economics's per-asset LCOS.
                    if is_storage_carrier and charge_series is not None:
                        cc_t = charge_series * bp_series * weights
                        cc_total = float(cc_t.sum())
                        cc_pp = _per_period_groupby(cc_t, sns, is_multi)
                        _accum(b["opex_eur"], cc_total, cc_pp)
                        _accum(b["storage_charge_cost_eur"], cc_total, cc_pp)
                        b["charge_priced"] = True
                except Exception:
                    pass

    def _book_lost_production(bucket: dict, short) -> None:
        if short.p is None or short.value is None or bucket["lost_production_eur"] == "unavailable":
            bucket["lost_production_eur"] = "unavailable"
            bucket["lost_production_flag"] = short.flag if short.p is None else "lost_production_value_missing"
            return
        # A role read from the slack's name only, or a stale capture, is booked, and says so.
        bucket["lost_production_flag"] = bucket["lost_production_flag"] or short.flag
        if bucket["lost_production_eur"] is None:
            bucket["lost_production_eur"] = {"total": 0.0, "by_period": {}}
        lost_t = short.p.reindex(sns).fillna(0.0).clip(lower=0) * short.cost.reindex(sns) * weights
        _accum(bucket["lost_production_eur"], float(lost_t.sum()), _per_period_groupby(lost_t, sns, is_multi))

    # CAPEX: vintage path first, then plain path for assets without vintages.
    _walk_capex_vintage("Generator",   period_utils.in_the_run(n.generators))
    _walk_capex_vintage("StorageUnit", period_utils.in_the_run(n.storage_units))
    _walk_capex_vintage("Store",       period_utils.in_the_run(n.stores))
    _walk_capex_vintage("Link",        period_utils.in_the_run(n.links))
    # Passive branches, per the 2026-08-13 ruling that a line's capital cost
    # is part of what the system costs. These no-op unless a branch actually
    # carries a `vintage_results` entry — passive branches are not normally
    # vintage-expanded, since expansion exists for LP-sized assets — but the
    # symmetry matters: an omission here is invisible, and this walk being one
    # class short of `_compute_total_annuitised_capex` is exactly how Compare's
    # own two tabs came to disagree by 7500 MEUR on the golden fixture.
    _walk_capex_vintage("Line",        period_utils.in_the_run(n.lines))
    _walk_capex_vintage("Transformer", period_utils.in_the_run(n.transformers))
    _walk_capex_plain("Generator",   period_utils.in_the_run(n.generators),    "p_nom")
    _walk_capex_plain("StorageUnit", period_utils.in_the_run(n.storage_units), "p_nom")
    _walk_capex_plain("Store",       period_utils.in_the_run(n.stores),        "e_nom")
    _walk_capex_plain("Link",        period_utils.in_the_run(n.links),         "p_nom")
    # Sized on `s_nom` (apparent power), not `p_nom` — a walk that reached for
    # the power field would silently contribute zero here, which is the same
    # trap `test_compare_store_capex_parity.py` was written to catch on Stores.
    _walk_capex_plain("Line",        period_utils.in_the_run(n.lines),         "s_nom")
    _walk_capex_plain("Transformer", period_utils.in_the_run(n.transformers),  "s_nom")

    # DISPATCH/OPEX/REVENUE: storage uses `_t.p` (signed, grid-side) so the
    # GWh match the dispatch summary + `/results/storage_dispatch`. Stores
    # have no dispatch — capex_only above. Links use `_t.p0` (signed flow
    # bus0→bus1); their revenue calculation safely no-ops because Links
    # don't have a single "bus" column (the revenue lookup falls through).
    # Sector-coupling Links contribute CAPEX + OPEX + dispatch to their
    # carrier bucket (heat-pump-waste, H2, P2X, etc.) so the economics tab
    # surfaces them in the per-carrier rollup.
    def _walk_split_storage() -> None:
        """Each split storage as the equal StorageUnit row: signed AC-side p = discharge (-p1 of the discharger)
        minus charge (p0 of the charger), so dispatch, revenue and the charge cost follow the StorageUnit's
        convention. Its VOM is what the LP prices: each Link's marginal_cost x p0 and the Store's marginal_cost x
        its signed p (a migrated unit's marginal_cost sits on the discharger, x efficiency, so it equals the
        StorageUnit's per MWh delivered)."""
        flows = split_signed_ac_p(n, _splits)
        if not flows:
            return
        static = pd.DataFrame({"carrier": [e.carrier for e in flows], "bus": [e.bus for e in flows]},
                              index=[e.name for e in flows])
        _walk_dispatch_side(static, pd.DataFrame({e.name: p for e, p in flows.items()}, index=sns), storage=True)
        p0 = getattr(n.links_t, "p0", None)
        store_p = getattr(n.stores_t, "p", None) if hasattr(n, "stores_t") else None
        for e in flows:
            terms = [(n.links, p0, e.charger, "links"), (n.links, p0, e.discharger, "links"),
                     (n.stores, store_p, e.name, "stores")]
            group_vom = pd.Series(0.0, index=sns)
            for df, flow, name, component in terms:
                if flow is None or name not in flow.columns:
                    continue
                try:
                    mc = float(df.at[name, "marginal_cost"]) if "marginal_cost" in df.columns else 0.0
                except (TypeError, ValueError):
                    mc = 0.0
                # The shared rule (`vom_t`): a non-finite hour books only itself (GK B on #2527).
                group_vom = group_vom + running_cost_t(n, component, name,
                                                       flow[name].reindex(sns).fillna(0.0).astype(float),
                                                       _mc_series(component, name), mc, weights)
            total = float(group_vom.sum())
            if total == 0:
                continue
            b = _bucket((e.carrier or "unknown").lower())
            pp = _per_period_groupby(group_vom, sns, is_multi)
            _accum(b["opex_eur"], total, pp)
            _accum(b["gen_cost_eur"], total, pp)

    def _walk_holding_cost() -> None:
        """`marginal_cost_storage` as the LP prices it: state of charge x cost per MWh held for an hour x the cost
        weight, static or time-varying. A StorageUnit's state_of_charge, or a split storage's Store `e` (both
        store-side MWh), booked in the asset's carrier with its VOM. Other Stores are not booked, as their
        marginal_cost is not."""
        rows = []
        su_soc = getattr(n.storage_units_t, "state_of_charge", None) if hasattr(n, "storage_units_t") else None
        if "marginal_cost_storage" in n.storage_units.columns and su_soc is not None and not su_soc.empty:
            mcs = n.get_switchable_as_dense("StorageUnit", "marginal_cost_storage")
            rows += [(su_soc, mcs, name, n.storage_units.at[name, "carrier"]) for name in n.storage_units.index]
        st_e = getattr(n.stores_t, "e", None) if hasattr(n, "stores_t") else None
        if _splits and "marginal_cost_storage" in n.stores.columns and st_e is not None and not st_e.empty:
            mcs = n.get_switchable_as_dense("Store", "marginal_cost_storage")
            rows += [(st_e, mcs, e.name, e.carrier) for e in _splits]
        for level, mcs, name, carrier in rows:
            if name not in level.columns or name not in mcs.columns:
                continue
            cost_t = mcs[name].reindex(sns).astype(float)
            cost_t = cost_t.where(cost_t.map(_math.isfinite), 0.0)     # a non-finite cost is skipped, like VOM
            if not (cost_t != 0).any():
                continue
            held_t = level[name].reindex(sns).fillna(0.0).astype(float) * cost_t * weights
            total = float(held_t.sum())
            if not _math.isfinite(total) or total == 0:
                continue
            b = _bucket(str(carrier or "unknown").lower())
            pp = _per_period_groupby(held_t, sns, is_multi)
            _accum(b["opex_eur"], total, pp)
            _accum(b["gen_cost_eur"], total, pp)

    # A shortfall is product NOT delivered: lost revenue at its lost-production value, never an expense as well,
    # never dispatch and never revenue (ticket 04), from the one accessor (a role Generator, else the solve's capture,
    # ticket 08). It is booked under the product bus's carrier, as lost load is. A buy-in stays an ordinary expense.
    lost_src = shortfalls(n, lost_load_cap,
                          gen_p=getattr(n.generators_t, "p", None) if hasattr(n, "generators_t") else None)
    shortfall_gens = {x.name for x in lost_src if x.source == "generator"}
    _walk_dispatch_side(n.generators,    getattr(n.generators_t, "p", None) if hasattr(n, "generators_t") else None,
                        component="generators")
    _walk_dispatch_side(n.storage_units, getattr(n.storage_units_t, "p", None) if hasattr(n, "storage_units_t") else None,
                        component="storage_units")
    _walk_dispatch_side(n.links,         getattr(n.links_t, "p0", None) if hasattr(n, "links_t") else None,
                        component="links")
    _walk_split_storage()
    _walk_holding_cost()
    for short in lost_src:
        carrier = n.buses.at[short.bus, "carrier"] if short.bus in n.buses.index else None
        _book_lost_production(_bucket(str(carrier or "unknown").lower()), short)

    # ── Curtailment cost per carrier ────────────────────────────────────────
    # For each renewable generator with `curtailment_cost > 0`, the LP pays
    # `cost × Σ_t (p_max_pu × p_nom_opt − p) × weights` for spilled energy.
    # Accumulated into the GENERATOR'S carrier bucket (so a solar generator's
    # curtailment penalty appears under "solar" carrier OPEX). Mirrors the
    # curtailment wrapper logic in solver_service so the displayed cost
    # matches what the LP actually paid.
    if "curtailment_cost" in n.generators.columns and hasattr(n, "generators_t"):
        p_t_curt = getattr(n.generators_t, "p", None)
        p_max_pu_t = getattr(n.generators_t, "p_max_pu", None)
        if p_t_curt is not None and not p_t_curt.empty:
            for g_name in n.generators.index:
                try:
                    cc = float(n.generators.at[g_name, "curtailment_cost"] or 0.0)
                except (TypeError, ValueError):
                    cc = 0.0
                if not _math.isfinite(cc) or cc <= 0:
                    continue
                if g_name not in p_t_curt.columns:
                    continue
                try:
                    p_series = p_t_curt[g_name].reindex(sns).fillna(0.0).astype(float)
                    p_nom_opt = float(n.generators.at[g_name, "p_nom_opt"]) if "p_nom_opt" in n.generators.columns else 0.0
                    if not _math.isfinite(p_nom_opt) or p_nom_opt <= 1e-9:
                        continue
                    # Effective max per snapshot — p_max_pu × p_nom_opt.
                    if p_max_pu_t is not None and g_name in p_max_pu_t.columns:
                        pmp_series = p_max_pu_t[g_name].reindex(sns).fillna(1.0).astype(float) * p_nom_opt
                    else:
                        static_pmp = float(n.generators.at[g_name, "p_max_pu"]) if "p_max_pu" in n.generators.columns else 1.0
                        pmp_series = pd.Series(static_pmp * p_nom_opt, index=sns, dtype=float)
                    curt_amt = (pmp_series - p_series).clip(lower=0)
                    curt_cost_t = curt_amt * cc * weights
                    curt_cost_total = float(curt_cost_t.sum())
                    if not _math.isfinite(curt_cost_total) or abs(curt_cost_total) < 1e-6:
                        continue
                    curt_cost_pp = _per_period_groupby(curt_cost_t, sns, is_multi)
                    carrier_g = str(n.generators.at[g_name, "carrier"] or "unknown").lower()
                    b = _bucket(carrier_g)
                    _accum(b["opex_eur"], curt_cost_total, curt_cost_pp)
                    _accum(b["curtailment_cost_eur"], curt_cost_total, curt_cost_pp)
                except Exception:
                    continue

    # ── Lost-load cost per carrier (load-bearing bus → its carrier) ─────────
    # VOLL slack dispatch is passed in by the caller (`lost_load_cap`) — it is
    # NOT on the network. The capture is persisted to results_state.pkl by the
    # solver service, which strips the slack generators right after capturing
    # them; nothing ever writes it to `n.meta`, so the previous read from there
    # returned None on every code path and this whole block was dead (the
    # lost_load_cost_meur field was always 0.0). Callers supply it from the
    # project pickle (compare) or the live solver state (foreground results).
    # For each bus with non-zero slack, look up its carrier and accumulate
    # (slack × VOLL) into the carrier's opex bucket + the dedicated
    # lost_load_cost_eur split. Skipped when the capture is absent (network
    # solved without VOLL, or no shedding occurred).
    cap = lost_load_cap
    if isinstance(cap, dict):
        ll_df = cap.get("lost_load_t")
        ll_total_mwh = float(cap.get("lost_load_total_mwh", 0.0) or 0.0)
        ll_total_cost = float(cap.get("lost_load_cost_eur", 0.0) or 0.0)
        voll = (ll_total_cost / ll_total_mwh) if ll_total_mwh > 1e-9 else 0.0
        if voll > 0 and ll_df is not None and not getattr(ll_df, "empty", True):
            try:
                ll_aligned = ll_df.reindex(sns).fillna(0.0).astype(float)
                ll_weighted = ll_aligned.mul(weights, axis=0)
                # Bus → carrier lookup.
                bus_carrier_map: dict = {}
                if "carrier" in n.buses.columns:
                    for b_name in n.buses.index:
                        bus_carrier_map[b_name] = str(n.buses.at[b_name, "carrier"] or "unknown").lower()
                for bus_name in ll_weighted.columns:
                    bus_mwh = float(ll_weighted[bus_name].sum())
                    if not _math.isfinite(bus_mwh) or abs(bus_mwh) < 1e-6:
                        continue
                    bus_cost = bus_mwh * voll
                    bus_cost_pp = _per_period_groupby(ll_weighted[bus_name] * voll, sns, is_multi)
                    carrier_b = bus_carrier_map.get(bus_name, "unknown")
                    b = _bucket(carrier_b)
                    _accum(b["opex_eur"], bus_cost, bus_cost_pp)
                    _accum(b["lost_load_cost_eur"], bus_cost, bus_cost_pp)
            except Exception:
                pass

    # The cells' wear the sizing charged by use: in the LCOE as in the per-asset LCOS, never in the opex paid.
    from services.solver.battery_wear import by_asset

    for unit, by_p in by_asset(n).items():
        if unit in n.storage_units.index:
            b = _bucket(str(n.storage_units.at[unit, "carrier"] or "unknown").lower())
            _accum(b.setdefault("wear_eur", {"total": 0.0, "by_period": {}}), sum(by_p.values()),
                   {str(p): v for p, v in by_p.items() if p is not None})

    # Convert €→M€ and MWh→GWh, then derive LCOE.
    def _to_meur(d):  return {"total": d["total"] / 1e6, "by_period": {k: v / 1e6 for k, v in d["by_period"].items()}}
    def _to_gwh(d):   return {"total": d["total"] / 1000.0, "by_period": {k: v / 1000.0 for k, v in d["by_period"].items()}}

    out: dict[str, CarrierEconomics] = {}
    for c, agg in by_carrier.items():
        rev_m = _to_meur(agg["revenue_eur"])
        opex_m = _to_meur(agg["opex_eur"])
        capex_m = _to_meur(agg["capex_eur"])
        disp_g = _to_gwh(agg["dispatch_mwh"])
        # New per-cost-type buckets — split of opex_eur so the frontend can
        # show users WHAT they paid for. Missing buckets fall through to a
        # zero CarrierPeriodValue.
        gen_cost_m = _to_meur(agg.get("gen_cost_eur") or {"total": 0.0, "by_period": {}})
        storage_charge_m = _to_meur(agg.get("storage_charge_cost_eur") or {"total": 0.0, "by_period": {}})
        curtailment_m = _to_meur(agg.get("curtailment_cost_eur") or {"total": 0.0, "by_period": {}})
        lost_load_m = _to_meur(agg.get("lost_load_cost_eur") or {"total": 0.0, "by_period": {}})
        # LCOE €/MWh = (capex_eur + CASH opex_eur) / dispatch_MWh, where CASH
        # opex EXCLUDES the curtailment + lost-load PENALTIES. Those are
        # non-cash modelling soft-constraints (curtailment_cost discourages
        # spilling renewables; VOLL prices unserved demand) — not real operating
        # expenses — so they don't belong in a levelised generation cost. This
        # matches the per-asset Results LCOE/LCOS (asset_economics uses
        # fixed + vom [+ charge] only), so e.g. "solar LCOE" reads identically
        # on the Results and Compare tabs. The penalties stay visible in
        # opex_meur (total) and their own split buckets — just not in the ratio.
        # Without output there is no cost per MWh: None, never 0.0 (E5-14: a paid plant that never ran read as
        # the cheapest). A period without output has no entry in `by_period`.
        def _lcoe(capex_eur: float, opex_eur: float, dispatch_mwh: float) -> float | None:
            return (capex_eur + opex_eur) / dispatch_mwh if dispatch_mwh > 1e-9 else None
        _curt_b = agg.get("curtailment_cost_eur") or {"total": 0.0, "by_period": {}}
        _ll_b = agg.get("lost_load_cost_eur") or {"total": 0.0, "by_period": {}}
        cash_opex_total = agg["opex_eur"]["total"] - _curt_b["total"] - _ll_b["total"]
        wear_b = agg.get("wear_eur") or {"total": 0.0, "by_period": {}}
        lcoe_total = _lcoe(agg["capex_eur"]["total"] + wear_b["total"], cash_opex_total, agg["dispatch_mwh"]["total"])
        lcoe_pp: dict[str, float] = {}
        for p, mwh in agg["dispatch_mwh"]["by_period"].items():
            capex_pp = agg["capex_eur"]["by_period"].get(p, 0.0)
            cash_opex_pp = (agg["opex_eur"]["by_period"].get(p, 0.0)
                            - _curt_b["by_period"].get(p, 0.0)
                            - _ll_b["by_period"].get(p, 0.0))
            lcoe_p = _lcoe(capex_pp + wear_b["by_period"].get(p, 0.0), cash_opex_pp, mwh)
            if lcoe_p is not None:
                lcoe_pp[p] = lcoe_p

        lost_prod = agg.get("lost_production_eur")
        # assistant-assurance 17: on an integer (MIP) solve the bus duals are not prices, so every figure
        # priced at them is withheld (None), never shown as 0: revenue, the storage charge cost, and the
        # opex and LCOE of a carrier whose opex holds a charge cost priced at them.
        priced_opex = bool(price_limit) and bool(agg.get("charge_priced"))
        out[c] = CarrierEconomics(
            lost_production_meur=CarrierPeriodValue(**_to_meur(lost_prod)) if isinstance(lost_prod, dict) else None,
            lost_production_flag=agg.get("lost_production_flag"),
            revenue_meur=None if price_limit else CarrierPeriodValue(**rev_m),
            opex_meur=None if priced_opex else CarrierPeriodValue(**opex_m),
            gen_cost_meur=CarrierPeriodValue(**gen_cost_m),
            storage_charge_cost_meur=None if price_limit else CarrierPeriodValue(**storage_charge_m),
            curtailment_cost_meur=CarrierPeriodValue(**curtailment_m),
            lost_load_cost_meur=CarrierPeriodValue(**lost_load_m),
            capex_meur=CarrierPeriodValue(**capex_m),
            wear_cost_meur=CarrierPeriodValue(**_to_meur(wear_b)),
            dispatch_gwh=CarrierPeriodValue(**disp_g),
            lcoe_eur_per_mwh=None if priced_opex or lcoe_total is None else CarrierPeriodValue(total=lcoe_total, by_period=lcoe_pp),
        )

    # Per-Link levelised cost. Closes BLOCKER from Compare View audit
    # 2026-05-25: users couldn't compare H2 plant / heat pump economics
    # across scenarios because only fleet rollup was exposed. For each
    # extendable Link with non-trivial dispatch, compute LCOH-style metric
    # = (CAPEX horizon-total + OPEX + input-electricity cost at bus0) /
    # (p0>0 × efficiency × generators weight, `link_output_t`). The denominator is bus1's
    # output only. Ports above bus1 (ticket 04): an input port is priced into
    # the input cost at its bus's price, and every output port is valued at
    # its product value in `output_value_meur`, which never enters the LCOH.
    per_asset_lcoh: list[AssetLCOHEntry] = []
    # Its input electricity is priced at bus0's dual: withheld on a MIP (assistant-assurance 17).
    if not price_limit and n.links is not None and not n.links.empty:
        links_p0 = getattr(n.links_t, "p0", None) if hasattr(n, "links_t") else None
        if links_p0 is not None and not links_p0.empty:
            for link_name in n.links.index:
                if link_name not in links_p0.columns:
                    continue
                row = n.links.loc[link_name]
                try:
                    p_nom_opt = float(row.get("p_nom_opt", 0) or 0)
                except (TypeError, ValueError):
                    continue
                if not _math.isfinite(p_nom_opt) or p_nom_opt <= 1e-9:
                    continue
                try:
                    p0_series = links_p0[link_name].reindex(sns).fillna(0.0).astype(float)
                except Exception:
                    continue
                try:
                    eff = float(row.get("efficiency", 1.0) or 1.0)
                except (TypeError, ValueError):
                    eff = 1.0
                if not _math.isfinite(eff) or eff <= 0:
                    eff = 1.0               # as services.results.lcoh does, so the two counts agree
                output_t = link_output_t(p0_series, link_efficiency_t(n, link_name, eff, sns), energy_weights)
                output_mwh_total = float(output_t.sum())
                if output_mwh_total <= 1e-6:
                    continue
                output_mwh_pp = _per_period_groupby(output_t, sns, is_multi)

                try:
                    mc = float(row.get("marginal_cost", 0) or 0)
                except (TypeError, ValueError):
                    mc = 0.0
                # Reports 12: an hourly VOM prices each hour as the LP does (`hourly_marginal_cost`).
                mc_t = _mc_series("links", link_name)
                opex_eur_total = 0.0
                opex_eur_pp: dict[str, float] = {}
                opex_t = running_cost_t(n, "links", link_name, p0_series.abs(), mc_t, mc, weights)
                if float(opex_t.abs().sum()) > 0:
                    opex_eur_total = float(opex_t.sum())
                    opex_eur_pp = _per_period_groupby(opex_t, sns, is_multi)

                # Input-electricity cost at bus0 (only positive-direction flow
                # counts as input). For energy-flow Links bus0 is the source.
                input_eur_total = 0.0
                input_eur_pp: dict[str, float] = {}
                try:
                    bus0 = row.get("bus0")
                except Exception:
                    bus0 = None
                if (bus_prices is not None and not bus_prices.empty
                        and bus0 is not None and bus0 in bus_prices.columns):
                    try:
                        bp = bus_prices[bus0].reindex(sns).fillna(0.0).astype(float)
                        input_t = p0_series.clip(lower=0) * bp * weights
                        input_eur_total = float(input_t.sum())
                        input_eur_pp = _per_period_groupby(input_t, sns, is_multi)
                    except Exception:
                        pass

                # Ports above bus1 (ticket 04). A port with positive p withdraws from its bus: an input (a process
                # unit's feed, efficiency_i < 0), priced at that bus's price as bus0 is. A port with negative p
                # injects: an output, valued below. Neither enters the LCOH denominator, which stays bus1's output,
                # so a CHP's heat port leaves its LCOH as it was.
                ports: list[tuple[str, object]] = [(str(row.get("bus1") or ""), getattr(n.links_t, "p1", None))]
                for i in (2, 3, 4):
                    bus_i = row.get(f"bus{i}") if f"bus{i}" in n.links.columns else None
                    if isinstance(bus_i, str) and bus_i.strip():
                        ports.append((bus_i, getattr(n.links_t, f"p{i}", None)))
                port_flows: list[tuple[str, object]] = []
                for bus_i, p_df in ports:
                    if p_df is None or link_name not in getattr(p_df, "columns", []):
                        continue
                    port_flows.append((bus_i, p_df[link_name].reindex(sns).fillna(0.0).astype(float)))
                for bus_i, p_i in port_flows[1:]:
                    if (bus_prices is None or bus_prices.empty or bus_i not in bus_prices.columns
                            or float(p_i.clip(lower=0).abs().sum()) <= 1e-9):
                        continue
                    in_t = p_i.clip(lower=0) * bus_prices[bus_i].reindex(sns).fillna(0.0).astype(float) * weights
                    input_eur_total += float(in_t.sum())
                    for k, v in _per_period_groupby(in_t, sns, is_multi).items():
                        input_eur_pp[k] = input_eur_pp.get(k, 0.0) + v

                # Output value: every output port's product at its product value (the bus's `product_value`).
                # One output with no value makes the figure Unavailable (ADR-0001): a partial sum would read as
                # the whole.
                value_eur: dict | None = {"total": 0.0, "by_period": {}}
                for bus_i, p_i in port_flows:
                    out_i = (-p_i).clip(lower=0)
                    if float(out_i.sum()) <= 1e-9:
                        continue
                    v_i = product_value(n, bus_i)
                    if v_i is None:
                        value_eur = None
                        break
                    val_t = out_i * v_i * weights
                    _accum(value_eur, float(val_t.sum()), _per_period_groupby(val_t, sns, is_multi))

                # CAPEX: prefer vintage breakdown when present, else plain.
                cc = _safe_capital_cost(row, pcc, "links")
                lt_val = row.get("lifetime") if "lifetime" in n.links.columns else None
                capex_eur_total = 0.0
                capex_eur_pp: dict[str, float] = {}
                link_vintages = vintage_root.get("Link", {}).get(link_name) if isinstance(vintage_root.get("Link"), dict) else None
                if link_vintages and cc > 0:
                    try:
                        ini = float(link_vintages.get("initial_capacity") or 0)
                    except (TypeError, ValueError):
                        ini = 0.0
                    if _math.isfinite(ini) and ini > 0:
                        t, pp = _capex_commitment(cc, ini, row.get("build_year"), lt_val, _row_active(row, "Link"))
                        capex_eur_total += t
                        for k, v in pp.items():
                            capex_eur_pp[k] = capex_eur_pp.get(k, 0.0) + v
                    for entry in link_vintages.get("periods") or []:
                        try:
                            opt = float(entry.get("p_nom_opt") or 0)
                        except (TypeError, ValueError):
                            continue
                        if not _math.isfinite(opt) or opt <= 1e-9:
                            continue
                        t, pp = _capex_commitment(cc, opt, entry.get("build_year"), lt_val, _row_active(row, "Link"))
                        capex_eur_total += t
                        for k, v in pp.items():
                            capex_eur_pp[k] = capex_eur_pp.get(k, 0.0) + v
                elif cc > 0:
                    t, pp = _capex_commitment(cc, p_nom_opt, row.get("build_year"), lt_val, _row_active(row, "Link"))
                    capex_eur_total = t
                    capex_eur_pp = pp

                # LCOH = (CAPEX + OPEX + input_cost) / output_MWh
                total_cost_eur = capex_eur_total + opex_eur_total + input_eur_total
                lcoh_total = total_cost_eur / output_mwh_total if output_mwh_total > 1e-9 else 0.0
                lcoh_pp: dict[str, float] = {}
                for p_key, out_mwh in output_mwh_pp.items():
                    cx = capex_eur_pp.get(p_key, 0.0)
                    ox = opex_eur_pp.get(p_key, 0.0)
                    ix = input_eur_pp.get(p_key, 0.0)
                    if out_mwh > 1e-9:          # no output, no cost per MWh: no entry
                        lcoh_pp[p_key] = (cx + ox + ix) / out_mwh

                carrier_str = None
                try:
                    raw_c = row.get("carrier")
                    if raw_c not in (None, ""):
                        carrier_str = str(raw_c)
                except Exception:
                    pass

                per_asset_lcoh.append(AssetLCOHEntry(
                    name=str(link_name),
                    carrier=carrier_str,
                    p_nom_opt=p_nom_opt,
                    capex_meur=CarrierPeriodValue(
                        total=capex_eur_total / 1e6,
                        by_period={k: v / 1e6 for k, v in capex_eur_pp.items()},
                    ),
                    opex_meur=CarrierPeriodValue(
                        total=opex_eur_total / 1e6,
                        by_period={k: v / 1e6 for k, v in opex_eur_pp.items()},
                    ),
                    input_cost_meur=CarrierPeriodValue(
                        total=input_eur_total / 1e6,
                        by_period={k: v / 1e6 for k, v in input_eur_pp.items()},
                    ),
                    output_gwh=CarrierPeriodValue(
                        total=output_mwh_total / 1000.0,
                        by_period={k: v / 1000.0 for k, v in output_mwh_pp.items()},
                    ),
                    lcoh_eur_per_mwh=CarrierPeriodValue(total=lcoh_total, by_period=lcoh_pp),
                    output_value_meur=CarrierPeriodValue(**_to_meur(value_eur)) if value_eur is not None else None,
                    output_value_flag=None if value_eur is not None else "product_value_missing",
                ))

        # Cheapest LCOH first — surface the most competitive Link on top.
        per_asset_lcoh.sort(key=lambda e: e.lcoh_eur_per_mwh.total)

    return EconomicsComparison(available=True, unavailable_reason=price_limit or None,
                               by_carrier=out, per_asset_lcoh=per_asset_lcoh)
