"""
Site billing adapter (Edge Investment Case P2 WP2.1b).

`bill_site(n, commercial)` rates the solved network's point-of-connection meter
with `tariff_engine.rate`, exactly as the LP charged it:

  * import = Σ `import_links(cfg)` `p0` (a group contract is metered on its
    members' combined import), export = the export Link's `p0`;
  * one `RatingResult` per investment period (a flat network: key None);
  * the site clock: naive snapshots are UTC when `cfg.timezone` is set;
  * the step from the axis (gaps between sampled stretches excluded);
  * representative weeks: `represents_hours` from the objective weights, and
    the represented calendar year as the `billing_period` when a period's
    weights sum to a year (the P1 rule of `lp_bindings._demand_spec`);
  * capacity items on the PoC's `p_nom_opt` (kW) in the periods the PoC is
    ACTIVE (0 otherwise), the LP fee's rule (WP2.1a-i review #12);
  * meter history seeds the FIRST period only (the site's past; P1 rule);
  * solver round-off below 0 on a one-way Link (≥ −1e-6 MW) is 0; a larger
    negative flow is flagged `negative_flow:<link>:<n>` and rated unknown (NaN);
  * a period whose sampled rows' weights stand for something other than a
    calendar year has no billing period the engine can state: it is `None`,
    flagged `period_not_billed:<period>:billing_period_unknown` — the results
    path never raises;
  * the solve's recorded energy / demand / tier hashes are compared with the
    current config, each with its record's recipe: `config_changed_since_solve`
    when the bill rates the old dispatch against a changed tariff.

An unsolved network (or no import tariff) gives `per_period={}` flagged
`not_solved` (`no_import_tariff`).

`rate_meter(n, commercial, import_mw, export_mw, *, meter_history)` is the
rating half of `bill_site`, factored out for any meter series on the axis (IC
P4 WP4.6a: the counterfactual meter, plan C13): `bill_site` reads the solved
PoC flows and calls it, then adds the drift flags and the tariff hash.

`compact_frames(bill)` flattens a bill into the store's frames: per period
`"{period}:lines"` / `":quantities"` (wide, one float32 column per item, index
= interval), `":monthly"` and `":demand_lines"` — the restricted results
unpickler admits them (no Categorical, the zone kept as a string by
`services.finance.report.store_billing_frames`).

Pure service: imports neither routers nor `solver_service`.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from models.commercial import CommercialConfig
from services.commercial import hashing as _H
from services.commercial import lp_bindings as _lp
from services.commercial.tariff_engine import RatingResult, rate
from services.period_utils import active_assets

_KW_PER_MW = 1000.0
_GAP_H = 24.0  # steps longer than this are gaps between sampled stretches, not the step
_NEG_TOL_MW = 1e-6  # solver round-off below a one-way Link's 0 bound


@dataclass
class SiteBill:
    per_period: dict                       # {period | None: RatingResult}
    flags: list[str] = field(default_factory=list)
    provenance: dict = field(default_factory=dict)


def count_months(bill: SiteBill, shares: dict, items) -> SiteBill:
    """`bill` with each month of the monthly-billed `items` counted as often as
    `shares` ({period: {month: factor}}, `lp_bindings.month_shares`) say, in what
    the value-flow ledger reads: the sampled sums and the demand lines. The
    totals and `per_item` stay as billed."""
    out = {}
    for p, res in bill.per_period.items():
        by_month = shares.get(p)
        if res is not None and by_month:
            sums = {i: None if res.per_item_sampled.get(i) is None else months_sum(res, i, by_month)
                    for i in items if i in res.per_item_sampled}
            lines = res.demand_lines.copy()
            mine = lines["tariff_item"].isin(list(items))
            lines["amount"] = lines["amount"].where(
                ~mine, lines["amount"] * lines["month"].astype(str).map(by_month))
            res = replace(res, per_item_sampled={**res.per_item_sampled, **sums},
                          demand_lines=lines)
        out[p] = res
    return replace(bill, per_period=out)


def months_sum(res, item: str, by_month: dict[str, float]) -> float:
    """One item's billed months, each times its factor. A month without a row
    of the item (NaN in the join) billed nothing."""
    return float(sum(v * by_month.get(m, 1.0) for m, v in res.monthly[item].dropna().items()))


def _step_hours(ts: pd.DatetimeIndex) -> float | np.ndarray:
    """Per-row interval length in hours. A regular axis gives a scalar; the
    last row and the rows before a gap take the axis step (median)."""
    if len(ts) < 2:
        return 1.0
    d = np.diff(ts.asi8) / 3.6e12  # ns → h: a unit
    inside = d[(d > 0) & (d <= _GAP_H)]
    if len(inside):
        step, bound = float(np.median(inside)), _GAP_H
    else:
        # Every step is longer than the gap bound: that IS the axis, as
        # `preflight._max_step_h` reads it (WP2.1b review #7).
        step = float(d[d > 0].min()) if (d > 0).any() else 1.0
        bound = step
    per_row = np.append(d, step)
    per_row = np.where((per_row > 0) & (per_row <= bound + 1e-9), per_row, step)
    return step if np.allclose(per_row, step) else per_row


def _represented(ts: pd.DatetimeIndex, weights: np.ndarray, step) -> tuple:
    """(represents_hours or None, billing_period or None) for one period."""
    step_arr = np.broadcast_to(np.asarray(step, dtype=float), weights.shape)
    represents = None if np.allclose(weights, step_arr) else weights
    total = float(weights.sum())
    billing_period = None
    if abs(total - 8760.0) <= 0.01 * 8760.0:
        years = pd.Series(weights).groupby(np.asarray(ts.year)).sum()
        y = int(years.idxmax())
        billing_period = (f"{y}-01-01", f"{y + 1}-01-01")
    return represents, billing_period


def _solved(n, links: list[str]) -> bool:
    p0 = getattr(n.links_t, "p0", None)
    return (p0 is not None and not p0.empty and all(link in p0.columns for link in links))


def _flow(p0: pd.DataFrame, link: str, flags: list[str]) -> np.ndarray:
    """A one-way Link's flow with the solver's round-off below 0 (within
    `_NEG_TOL_MW`) set to 0; anything more negative is flagged, and NaN is
    returned for those rows so the bill is unknown there, never guessed
    (WP2.1b review #3)."""
    v = p0[link].to_numpy(dtype=float).copy()
    small = (v < 0) & (v >= -_NEG_TOL_MW)
    v[small] = 0.0
    bad = v < -_NEG_TOL_MW
    if bad.any():
        flags.append(f"negative_flow:{link}:{int(bad.sum())}")
        v[bad] = np.nan
    return v


def _drift_flags(n, cfg: CommercialConfig) -> tuple[list[str], dict]:
    """Compare the solve's recorded hashes with the current config, each with
    the recipe its record was made with (WP2.1b review #5, as `cost_rows`):
    a bill of the old dispatch against a changed tariff says so — also when an
    LP-carried term (demand, convex tiers) was ADDED after the solve, since the
    dispatch never saw it (round 2 #1).

    Items the LP does not carry (fixed, per-day, per-kVA capacity, …) do
    not shape the dispatch: editing them changes the bill but not what it
    rates, so it is not flagged here; the bill uses their current values."""
    flags: list[str] = []
    # Which record drifted, and which kind's recipe changed (WP2.3 review M2):
    # the billing gap scopes `config_changed_since_solve` to those kinds.
    drift = {"energy": False, "demand": False, "tiers": False, "capacity": False, "ppa": False}
    recipes: dict[str, list[str]] = {}

    def recipe(kind: str, flag: str) -> None:
        flags.append(flag)
        recipes.setdefault(kind, []).append(flag)

    rec = _lp.links_record(n) or {}
    _peaks, info, readable = _lp.demand_record(n)
    tiers = n.meta.get(_lp.META_TIERS) or {}
    solve = {"energy_hash": rec.get("energy_hash"), "energy_hash_version": _H.version_of(rec),
             "demand_hash": info.get("items_hash"), "demand_hash_version": _H.version_of(info)}
    state = _lp.energy_record_state(n, cfg, rec)
    if state == "config":
        drift["energy"] = True
    elif state == "recipe":
        recipe("energy", "energy_recipe_changed")  # re-solve: windowed tiers bound since
        recipes.setdefault("tiers", []).append("energy_recipe_changed")
    items = _lp.demand_lp_items(cfg)
    if not readable:
        recipe("demand", "demand_recipe_changed")  # a record that cannot be read: solve again
    elif info:
        if sorted(info.get("items", [])) != sorted(i.id for i in items) or (
                info.get("items_hash") is not None and items
                and info["items_hash"] != _lp.demand_hash(n, cfg, items, _H.version_of(info))):
            if _lp.demand_only_newly_bound(n, info, items, cfg):
                # The config is unchanged; WP2.1c-i's recipe binds more of it
                # (as `cost_rows`): re-solve.
                recipe("demand", "demand_recipe_changed")
            else:
                drift["demand"] = True
        elif _lp.demand_year_unscaled(n, info, cfg):
            recipe("demand", "demand_recipe_changed")  # one month for the year (E1-07)
    elif items:
        if _lp.demand_all_newly_bound(rec, items):
            recipe("demand", "demand_recipe_changed")  # the old recipe bound none of them
        else:
            drift["demand"] = True  # demand terms added after the solve
    tier_rec = next(iter(tiers.values()), None)
    solve["tier_hash"] = (tier_rec or {}).get("items_hash")
    solve["tier_hash_version"] = _H.version_of(tier_rec)
    lp_recipe = _lp.energy_recipe_of(rec)
    if tier_rec is not None:
        if tier_rec.get("items_hash") is not None and tier_rec["items_hash"] != \
                _lp.tier_items_hash(cfg, _H.version_of(tier_rec), recipe=lp_recipe):
            drift["tiers"] = True
    elif _lp.tier_items_hash(cfg, recipe=lp_recipe) is not None:
        drift["tiers"] = True  # convex tiers added after the solve
    # Tariff capacity items (WP2.1c-iii) size the PoC / shave the annual peak.
    cap_rec = n.meta.get(_lp.META_CAPACITY)
    solve["capacity_hash"] = (cap_rec or {}).get("items_hash")
    solve["capacity_hash_version"] = _H.version_of(cap_rec)
    if cap_rec is not None:
        if cap_rec.get("items_hash") != _lp.capacity_items_hash(cfg, _H.version_of(cap_rec)):
            drift["capacity"] = True
    elif _lp.capacity_items_hash(cfg) is not None:
        if _lp.capacity_all_newly_bound(rec):
            recipe("capacity", "capacity_recipe_changed")  # the old recipe bound none
        else:
            # This recipe binds them, yet the solve wrote no record (an
            # unreadable peak): not established, as in the rows (review #5).
            flags.append("tariff_capacity_not_established")
    # changes_dispatch PPAs (WP2.2d) shape the dispatch too.
    ppa_rec = n.meta.get(_lp.META_PPA)
    if ppa_rec is not None:
        if ppa_rec.get("hash") != _lp.ppa_dispatch_hash(cfg, _H.version_of(ppa_rec)):
            drift["ppa"] = True
        elif _lp.ppa_priced_without_share(cfg, rec):
            recipe("contracts", "ppa_recipe_changed")  # the old recipe charged the whole output
    elif _lp.ppa_dispatch_hash(cfg) is not None:
        if rec and _lp.energy_recipe_of(rec) < _lp.PPA_DISPATCH_RECIPE:
            recipe("contracts", "ppa_recipe_changed")
        else:
            drift["ppa"] = True
    if not rec:
        flags.append("solve_provenance_unknown")
    if any(drift.values()):
        flags.append("config_changed_since_solve")
    solve["drift"] = drift
    solve["recipe_changed"] = recipes
    return flags, solve


def _poc_capacity_mw(n, cfg: CommercialConfig) -> float:
    """The PoC Link's size (MW) the capacity items bill: `p_nom_opt`, else `p_nom`."""
    poc = cfg.poc_link
    pn = n.links.at[poc, "p_nom_opt"] if "p_nom_opt" in n.links.columns else np.nan
    return float(pn) if np.isfinite(pn) else float(n.links.at[poc, "p_nom"])


def rate_meter(n, commercial, import_mw, export_mw, *,
               meter_history: dict | None = None) -> SiteBill:
    """Rate a meter series on the network's axis with the site's import tariff,
    exactly as `bill_site` rates the solved PoC meter (IC P4 plan C13, WP4.6a):
    per period the site clock, the step, `_represented` → `represents_hours` /
    `billing_period`, capacity items on the PoC's `p_nom_opt` in the periods
    the PoC is active, the power factor, and `meter_history` (default
    `meter_history_peaks_kw`) seeding the first period only.

    `import_mw` / `export_mw` are MW per snapshot (length `len(n.snapshots)`).
    No import tariff → `per_period={}` flagged `no_import_tariff`. A period the
    engine cannot rate is None, flagged `period_not_billed:<period>:<why>`.
    The drift checks and the tariff hash are `bill_site`'s (a synthetic meter
    has no solve to drift from)."""
    cfg: CommercialConfig = _lp._parse(commercial)
    tariff = cfg.import_tariff
    if tariff is None:
        return SiteBill(per_period={}, flags=["no_import_tariff"])
    flags: list[str] = []
    history = meter_history if meter_history is not None else (cfg.meter_history_peaks_kw or None)
    imp_all = np.asarray(import_mw, dtype=float)
    exp_all = np.asarray(export_mw, dtype=float)
    w_all = n.snapshot_weightings.objective.to_numpy(dtype=float)
    multi = isinstance(n.snapshots, pd.MultiIndex)
    periods = list(n.snapshots.get_level_values(0).unique()) if multi else [None]
    poc = cfg.poc_link
    p_nom_mw = _poc_capacity_mw(n, cfg)
    years_w = (n.investment_period_weightings["years"] if multi else None)

    cap_rec = n.meta.get(_lp.META_CAPACITY) or {}
    cap_periods = None
    if cap_rec.get("contracted") or cap_rec.get("fixed"):
        cap_periods = set()
        for c in (cap_rec.get("contracted") or {}).values():
            cap_periods |= set(c.get("eur_per_mw_by_period") or {})
        for c in (cap_rec.get("fixed") or {}).values():
            cap_periods |= set(c.get("eur_by_period") or {})
    per_period: dict = {}
    calendar: dict = {}
    errors: dict = {}
    for i, p in enumerate(periods):
        key = None if p is None else int(p)
        sel = (n.snapshots.get_level_values(0) == p) if multi else np.ones(len(n.snapshots), bool)
        ts = pd.DatetimeIndex(n.snapshots[sel].get_level_values(-1) if multi
                              else n.snapshots[sel])
        idx = ts.tz_localize("UTC") if cfg.timezone and ts.tz is None else ts
        step = _step_hours(ts)
        represents, billing_period = _represented(ts, w_all[sel], step)
        calendar[key] = billing_period
        active = True
        if multi:
            active = bool(active_assets(n, "Link", p).get(poc, False))
            if cap_periods is not None:
                # The periods the solve charged (a connection's available_from
                # moves the PoC's build_year for the solve only; review #1).
                active = str(key) in cap_periods
        dispatch = pd.DataFrame({"import_mw": imp_all[sel], "export_mw": exp_all[sel]},
                                index=idx)
        try:
            per_period[key] = rate(
                dispatch, tariff, step_hours=step, timezone=cfg.timezone,
                billing_period=billing_period, represents_hours=represents,
                meter_history=history if i == 0 else None,
                capacity_kw=p_nom_mw * _KW_PER_MW if active else 0.0,
                power_factor=cfg.power_factor)
        except ValueError as exc:
            # Sampled stretches whose weights stand for something other than a
            # calendar year have no billing period the engine can state
            # (review #2); the results path never raises — the period is
            # unknown and says why.
            per_period[key] = None
            flags.append(f"period_not_billed:{'_' if key is None else key}:"
                         f"{'billing_period_unknown' if 'billing_period' in str(exc) else 'invalid_dispatch'}")
            errors[key] = str(exc)[:300]  # what the engine refused (round 2 #3)

    for res in per_period.values():
        for f in (res.flags.get("_tariff") if res is not None else None) or []:
            if f not in flags:
                flags.append(f)   # a partial URDB import (WP2.4b-i review L4)
    provenance = {
        "period_years": ({int(p): float(years_w.loc[p]) for p in periods} if multi else None),
        # The calendar each period is billed on: with `set_investment_periods`
        # reusing one weather year, every period bills that year's calendar
        # (review #8), as the LP's demand months do.
        "billing_calendar": calendar,
        # Capacity items bill the PoC Link's size, as the LP fee does — also
        # for a group contract, whose DSO may bill `group_cap_mw` (review #8).
        "capacity_basis": {"link": poc, "p_nom_mw": p_nom_mw},
        "timezone": cfg.timezone,
        "period_errors": errors,
    }
    return SiteBill(per_period=per_period, flags=flags, provenance=provenance)


def bill_site(n, commercial, *, meter_history: dict | None = None) -> SiteBill:
    cfg: CommercialConfig = _lp._parse(commercial)
    tariff = cfg.import_tariff
    links = _lp.import_links(cfg)
    needed = links + ([cfg.export_link] if cfg.export_link else [])
    if tariff is None or not _solved(n, needed):
        return SiteBill(per_period={}, flags=["not_solved"] if tariff is not None
                        else ["no_import_tariff"])
    flags: list[str] = []
    p0 = n.links_t.p0
    imp_all = np.sum([_flow(p0, link, flags) for link in links], axis=0)
    exp_all = (_flow(p0, cfg.export_link, flags) if cfg.export_link
               else np.zeros(len(n.snapshots)))
    metered = rate_meter(n, cfg, imp_all, exp_all, meter_history=meter_history)
    flags += metered.flags
    drift, solve = _drift_flags(n, cfg)
    flags += drift
    provenance = {
        "tariff_hash": _H.digest(tariff), "tariff_hash_version": _H.HASH_VERSION,
        **solve,
        **metered.provenance,
    }
    return SiteBill(per_period=metered.per_period, flags=flags, provenance=provenance)


def compact_frames(bill: SiteBill) -> dict[str, pd.DataFrame]:
    """The store's compact billing frames (see module docstring).

    The wide `lines` / `quantities` are float32 for size: they are for display
    and inspection. Totals come from the bill's `per_item` / `monthly` (float64)
    — a float32 sum over a 15-min year can miss the cent (WP2.1b review #6)."""
    out: dict[str, pd.DataFrame] = {}
    for p, res in bill.per_period.items():
        if res is None:
            continue  # a period not billed (flagged on the bill)
        key = "_" if p is None else str(p)
        lines: RatingResult = res
        if not lines.lines.empty:
            # (interval, item) is unique; `min_count=1` keeps an unrated or
            # unknown cell NaN — never a confident 0 (review #1, ADR-0001).
            wide = (lines.lines.groupby(["interval", "tariff_item"], observed=True)
                    [["amount", "quantity_kwh"]].sum(min_count=1).unstack("tariff_item"))
            amount = wide["amount"].astype(np.float32)
            qty = wide["quantity_kwh"].astype(np.float32)
            amount.columns.name = qty.columns.name = None
            out[f"{key}:lines"] = amount
            out[f"{key}:quantities"] = qty
        out[f"{key}:monthly"] = lines.monthly
        dl = lines.demand_lines.copy()
        for c in ("month", "tariff_item", "period"):
            if c in dl.columns:
                dl[c] = dl[c].astype(str).astype(object)
        out[f"{key}:demand_lines"] = dl
    return out
