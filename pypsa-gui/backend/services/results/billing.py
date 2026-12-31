"""
`/results/billing`: the site bill, the contract settlement and the
billing-vs-LP gap of the last solve (Edge Investment Case P2 WP2.5).

`compute_billing(n, cfg, *, state=None, result_df)` is the network-level
driver the commercial services leave to the results layer:

  * the site bill — `services.commercial.billing.bill_site` (per period, the
    engine's per-item amounts, `per_item_sampled`, total or None, flags);
  * the settlement — every contract settled per investment period by
    `services.commercial.contracts.settle`, on inputs built from the physical
    seam (`physical_quantities` intervals: generators, loads, storage
    discharge, `links_p1_output`), the commercial meter's export, the
    settlement readers (reference prices, the DSR activation) and
    `lp_bindings.site_generators`. A `changes_dispatch` PPA settles at the
    price the LP COMMITTED (`generators_t["ic_ppa_price"]`), so its line equals
    its cost row by construction (WP2.2d review #6);
  * the gap — `services.commercial.gap.billing_vs_lp_gap` on that bill and
    those lines;
  * provenance — the bill's, plus `contracts`: the settled contracts' record
    (`settlement_inputs.contracts_record`), which a stored settlement is
    compared with (`contracts_state`).

The compact billing frames (WP2.1b) go to `state` (`store_billing_frames`).
The payload is JSON: periods keyed "_" (a flat axis) or the period as a
string; NaN is None. Interval lines are in the stored frames, not the payload.

Returns None (the route's 204) without a commercial config or before a solve.
Pure service: imports neither routers nor `solver_service`.
"""
from __future__ import annotations

import math
from dataclasses import asdict, replace
from typing import Any, Callable

import numpy as np
import pandas as pd

from services.commercial import billing as _billing
from services.commercial import contracts as _K
from services.commercial import gap as _gap
from services.commercial import lp_bindings as _lp
from services.commercial import settlement_inputs as _SI
from services.results.physical_quantities import physical_quantities


def _key(period) -> str:
    return "_" if period is None else str(int(period))


def _num(v):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return v
    return None if not math.isfinite(f) else f


def _json(x: Any) -> Any:
    """Plain JSON: dict keys as strings, NaN / inf as None, numpy as Python."""
    if isinstance(x, dict):
        return {("_" if k is None else str(k)): _json(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [_json(v) for v in x]
    if isinstance(x, (bool, np.bool_)):
        return bool(x)
    if isinstance(x, (int, np.integer)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return _num(x)
    if isinstance(x, pd.Timestamp):
        return x.isoformat()
    return x


def _solved(n) -> bool:
    p = getattr(n.generators_t, "p", None)
    return p is not None and not p.empty


def _site_index(n, cfg, sel) -> pd.DatetimeIndex:
    ts = n.snapshots[sel]
    ts = ts.get_level_values(-1) if isinstance(ts, pd.MultiIndex) else ts
    return pd.DatetimeIndex(_lp._local_clock(pd.DatetimeIndex(ts), cfg.timezone))


def _rows(frame, sel, index) -> pd.DataFrame | None:
    if frame is None:
        return None
    out = frame.loc[sel] if not isinstance(sel, slice) else frame
    out = pd.DataFrame(np.asarray(out, dtype=float), columns=frame.columns, index=index)
    return out


def _raw_frames(n, result_df) -> dict:
    """Generator output, StorageUnit discharge and Link output at bus1 as
    SOLVED — NaN kept (the seam's intervals zero-fill, which would settle an
    unknown hour confidently; review F5). A plain Store is not an EaaS asset
    (F4: no name collisions); a split storage (AS-11) is, under its Store's
    name, so a StorageUnit's contract settles the same after migration: its
    discharge is the discharger Link's output at the AC bus. `split_dischargers`
    maps each such Store to that Link."""
    from services.solver.storage_inventory import results_splits

    sns = n.snapshots

    def frame(attr, col, names):
        df = result_df(n, attr, col, "lopf")
        cols = set(getattr(df, "columns", []))
        return pd.DataFrame({str(c): (df[c].reindex(sns).astype(float) if c in cols
                                      else pd.Series(np.nan, index=sns)) for c in names},
                            index=sns)

    gens = frame("generators_t", "p", list(n.generators.index))
    su = frame("storage_units_t", "p", list(n.storage_units.index))
    p1 = result_df(n, "links_t", "p1", "lopf")
    p0 = result_df(n, "links_t", "p0", "lopf")
    eff = n.links["efficiency"].fillna(1.0) if "efficiency" in n.links.columns else None
    link_out = {}
    for c in n.links.index:
        if p1 is not None and c in p1.columns:
            link_out[str(c)] = -p1[c].reindex(sns).astype(float)
        elif p0 is not None and c in p0.columns:
            link_out[str(c)] = p0[c].reindex(sns).astype(float) * float(
                1.0 if eff is None else eff.get(c, 1.0))
        else:
            link_out[str(c)] = pd.Series(np.nan, index=sns)
    splits = {e.name: e.discharger for e in results_splits(n)}
    split_dis = pd.DataFrame({name: (-p1[d].reindex(sns).astype(float) if p1 is not None and d in p1.columns
                                     else pd.Series(np.nan, index=sns)) for name, d in splits.items()},
                             index=sns)
    return {"generators": gens, "storage_discharge": pd.concat([su, split_dis], axis=1).clip(lower=0.0),
            "link_output": pd.DataFrame(link_out, index=sns), "split_dischargers": splits}


def _refuse_double_count(contract, split_dischargers: dict) -> None:
    """A contract naming both a split storage's Store and its discharger Link would settle the same MWh twice."""
    ids = set(getattr(contract, "asset_ids", None) or ())
    both = sorted(s for s, d in split_dischargers.items() if s in ids and d in ids)
    if both:
        raise _K.ContractError(f"contract {contract.id!r}: names both split storage {both[0]!r} and its "
                               f"discharger {split_dischargers[both[0]]!r}; name one")


def market_premium_years(n, cfg, *, result_df, years, base_year: int, market_growth: float
                         ) -> dict[tuple[str, int | None], dict[int, float]]:
    """{(contract, period): {year: amount}} of each market-plus-premium PPA's energy line, the
    period's hours settled again (`contracts.settle`) for each of `years`: the reference price
    grown at `market_growth` from `base_year`, as the export price is; the premium at the
    contract's indexation; the floor and cap as typed (they are not indexed). A contract that
    cannot be settled is left out. `cfg` is the solver config, whose `commercial` names the
    site's meter: an `as_consumed_btm` contract pays for what does not pass it."""
    commercial = _lp._parse(cfg.commercial)
    wanted = [c for c in commercial.contracts if c.type == "ppa" and c.pricing == "market_plus_premium"]
    if not wanted or not years:
        return {}
    pq = physical_quantities(n, cfg, result_df=result_df)
    pq["result_df"] = result_df
    out: dict[tuple[str, int | None], dict[int, float]] = {}
    for p, _sel, inputs, at_site in _settlement_periods(n, commercial, pq):
        modelled = _K.modelled_year(inputs)
        for c in wanted:
            series, flags = inputs.references.get(c.id, (None, []))
            if series is None:
                continue
            premium = _K.indexed(c.premium_eur_per_mwh, c.indexation_pct_per_year, c.base_year, modelled)
            got = {}
            for y in years:
                grown = {**inputs.references,
                         c.id: (series * (1.0 + market_growth) ** (y - base_year), flags)}
                terms = c.model_copy(update={
                    "indexation_pct_per_year": 0.0,
                    "premium_eur_per_mwh": _K.indexed(premium, c.indexation_pct_per_year, modelled, y)})
                try:
                    lines = _K.settle(terms, replace(_inputs_of(c, inputs, at_site), references=grown))
                except _K.ContractError:
                    break
                amount = next((ln.amount for ln in lines if ln.value_stream == "ppa_energy"), None)
                if amount is None:
                    break
                got[int(y)] = float(amount)
            else:
                out[c.id, p] = got
    return out


def exported_under_contract(n, cfg, *, contracts, price: np.ndarray, result_df, years,
                            in_force, outside: set[str], sellers: dict[str, tuple[str, np.ndarray]]
                            ) -> tuple[dict, dict]:
    """The market revenue of the MWh that `contracts` sell and that also leave through the export
    Link in the same interval (E5-09): the plant earns the contract's price on them, so the case
    takes this off. `price` is what the site earns per MWh exported, per snapshot; `sellers` gives
    each contract's seller and the part of each interval's export whose revenue that seller
    receives (`value_flows.export_share`): it gives up no more than that.

    ({(contract, period): {year: amount in the price's money}}, {(contract, period): MWh the
    contract sells that did not leave in that interval, in its worst year}). A seller's export goes to its
    contracts with a buyer `outside` the site first, whose energy has to leave it, then to the
    others; contracts of one group share it by the MWh they settle. `in_force(contract, year)` says
    which of them count in a year, so when one ends the others get its part. Both are NaN where the output or the
    export of an interval is unknown. `cfg` is the solver config (`market_premium_years`)."""
    pq = physical_quantities(n, cfg, result_df=result_df)
    pq["result_df"] = result_df
    amounts: dict[tuple[str, int | None], dict[int, float]] = {}
    unmatched: dict[tuple[str, int | None], float] = {}
    for p, sel, inputs, at_site in _settlement_periods(n, _lp._parse(cfg.commercial), pq):
        exported = np.clip(np.asarray(inputs.export_mw, dtype=float), 0.0, None) * inputs.weights
        mwh = {c.id: _K.physical_mwh(c, at_site) for c in contracts}
        by_group: dict[frozenset[str], dict[str, float]] = {}
        for y in years:
            ids = frozenset(c.id for c in contracts if in_force(c, y))
            if ids and ids not in by_group:
                left, by_group[ids] = {who: exported * np.asarray(part)[sel] for who, part in sellers.values()}, {}
                for who, group in ((who, {i for i in side if sellers[i][0] == who})
                                   for side in (ids & outside, ids - outside) for who in left):
                    if not group:
                        continue
                    total = np.sum([mwh[i] for i in group], axis=0)
                    part = np.divide(np.minimum(total, left[who]), total,
                                     out=np.zeros_like(total), where=total > 0)
                    left[who] = left[who] - total * part
                    for i in group:
                        by_group[ids][i] = float((mwh[i] * part * price[sel]).sum())
                        gap = float((mwh[i] * (1.0 - part)).sum())
                        unmatched[i, p] = float(np.maximum(gap, unmatched.get((i, p), 0.0)))
            for i in ids:
                amounts.setdefault((i, p), {})[int(y)] = by_group[ids][i]
    return amounts, unmatched


def _settlement_periods(n, cfg, pq: dict):
    """`(period, its snapshots, its settlement inputs, those inputs with only what stands behind the meter in it)` for
    each modelled period."""
    iv = pq["intervals"]
    multi = isinstance(n.snapshots, pd.MultiIndex)
    periods = list(n.snapshots.get_level_values(0).unique()) if multi else [None]
    w_all = n.snapshot_weightings.objective.to_numpy(dtype=float)
    meter = pq.get("commercial_meter") or {}
    # No export Link: the site cannot export, so export is KNOWN to be 0
    # (review F6); a Link without its flow stays unknown.
    exp_all = meter.get("export_mw") if cfg.export_link else \
        pd.Series(0.0, index=n.snapshots)
    raw = _raw_frames(n, pq["result_df"])
    dsr = _SI.dsr_activation(n)
    refs = {c.id: _SI.reference_price(n, c) for c in cfg.contracts}
    site_links = _lp.site_link_generation(
        n, cfg, lambda k: pq["result_df"](n, "links_t", f"p{k}", "lopf"))
    behind = _lp.hours_behind(n, cfg, n.generators["bus"].astype(str).to_dict())
    load_bus = n.loads["bus"].astype(str).to_dict() if not n.loads.empty else {}
    for p in periods:
        sel = (np.asarray(n.snapshots.get_level_values(0)) == p) if multi \
            else np.ones(len(n.snapshots), bool)
        index = _site_index(n, cfg, sel)

        def cut(series):
            """A seam or reader series on this period's site-clock index."""
            if series is None:
                return None
            s = pd.Series(np.asarray(series, dtype=float)[sel], index=index)
            return s

        def cut_frame(frame):
            return None if frame is None else _rows(frame, sel, index)

        dsr_frame, dsr_flags = dsr
        inputs = _K.SettlementInputs(
            period=None if p is None else int(p), index=index, weights=w_all[sel],
            generators=cut_frame(raw["generators"]),
            export_mw=cut(exp_all), references={
                cid: ((None if s is None else pd.Series(np.asarray(s, dtype=float)[sel],
                                                        index=index)), f)
                for cid, (s, f) in refs.items()},
            modelled_year=None if p is None else int(p),
            loads=cut_frame(iv.get("loads")), load_bus=load_bus,
            dsr=(cut_frame(dsr_frame), dsr_flags),
            storage_discharge=cut_frame(raw["storage_discharge"]),
            link_output=cut_frame(raw["link_output"]),
            site_party=cfg.site_party, site_generators=_lp.site_generators(n, cfg, p),
            site_link_generation=cut_frame(site_links) if not site_links.empty else None)
        # What the site makes in this period: 0 for a plant that is not behind the meter.
        gone = {g for g, there in behind.items() if not there[sel].any()}
        away = [g for g in inputs.generators.columns if g in gone]
        at_site = replace(inputs, generators=inputs.generators.assign(**dict.fromkeys(away, 0.0)),
                          site_generators=inputs.site_generators or away)
        yield (None if p is None else int(p)), sel, inputs, at_site


def _inputs_of(contract, inputs, at_site):
    """The inputs `contract` settles on: the site uses nothing of a plant that is not behind the meter, so an
    `as_consumed_btm` PPA pays 0 for it."""
    return at_site if getattr(contract, "kind", None) == "as_consumed_btm" else inputs


def settlement_lines(n, cfg, pq: dict) -> tuple[list[_K.Line], list[str]]:
    """Every contract's lines, per investment period, and the flags of the
    contracts that could not settle (`contract_not_settled:<id>:<reason>`)."""
    if not cfg.contracts:
        return [], []
    w_all = n.snapshot_weightings.objective.to_numpy(dtype=float)
    split_dischargers = _raw_frames(n, pq["result_df"])["split_dischargers"]
    ppa_rec = n.meta.get(_lp.META_PPA) or {}
    ppa_frame = n.generators_t.get(_lp.PPA_PRICE_ATTR) if hasattr(n.generators_t, "get") \
        else None
    # The committed price stands for a PPA only while it is still a dispatch
    # PPA AND the record's hash is the config's (review F3).
    from services.commercial import hashing as _H

    current = {c.id for c in _lp.dispatch_ppas(cfg)}
    committed_ids = current if ppa_rec and ppa_rec.get("hash") == _lp.ppa_dispatch_hash(
        cfg, _H.version_of(ppa_rec)) else set()
    old_share = _lp.ppa_priced_without_share(cfg, _lp.links_record(n))
    lines: list[_K.Line] = []
    flags: list[str] = []
    for _p, sel, inputs, at_site in _settlement_periods(n, cfg, pq):
        for c in cfg.contracts:
            try:
                _refuse_double_count(c, split_dischargers)
                got = _K.settle(c, _inputs_of(c, inputs, at_site))
            except _K.ContractError as exc:
                flags.append(f"contract_not_settled:{c.id}:{str(exc)[:160]}")
                continue
            if c.id in committed_ids and old_share and c.share != 1.0:
                # The solve charged the plant's whole output, the contract covers a part: its
                # dispatch answers a wrong price, so no amount stands on it (E5-10).
                got = [_K.Line(**{**asdict(ln), "amount": None,
                                  "flags": sorted(set(ln.flags) | {"ppa_recipe_changed"})})
                       for ln in got]
            elif c.id in committed_ids:
                got = _committed_ppa(n, c, got, sel, w_all, ppa_frame)
            elif c.id in (ppa_rec.get("contracts") or []):
                # Bound at the solve, changed since (review F3): settled on the
                # current terms, and said so.
                got = [_K.Line(**{**asdict(ln), "flags": sorted(set(ln.flags)
                                                              | {"ppa_changed_since_solve"})})
                       for ln in got]
            lines.extend(got)
    return lines, flags


#: The settlement stream of a reserve product's capacity payment (DC 06); the
#: ledger books it as `ancillary`.
RESERVE_STREAM = "reserve_capacity"
#: What a reserve line does not value (GK B L7).
RESERVE_NOT_MODELLED = ("activation energy and its price, cycling wear and non-delivery "
                        "penalties are not modelled: capacity payments only")


def reserve_lines(n, cfg, site_party: str = "site", *,
                  backup: tuple[dict, frozenset] | None = None,
                  read=None) -> tuple[list[_K.Line], list[str]]:
    """One capacity-payment line per reserve product and period (DC 06):
    Σ hours × price × committed MW over that period's snapshots, hours from
    `reserve_weights` (the LP's), never the period weight (the investment case
    applies the years). The counterparty pays the site. A missing or stale
    solve (the products or floors changed since) is an amount of None flagged
    `reserve_not_solved`, never 0; a directional product is flagged
    `activation_not_valued`. ``backup`` defaults to the project's floors.
    ``read`` (`reserve_products.solved_read`) is the caller's read of the
    commitments, when it has one; the lines price its frame at the hours read
    in the same bracket, never at a later reweighting (PG-13). No products: no
    lines."""
    from services.solver import reserve_products as RP

    products = RP.products_of(cfg)
    if not products:
        return [], []
    floors, _strings = RP.project_backup(n, cfg) if backup is None else backup
    if read is None or (not read.flags and read.inputs != _digest_or_none(RP, products, floors)):
        # A read taken for other products or floors is never priced here: read again (GK B P1).
        read = RP.solved_read(n, lambda: RP.inputs_digest(products, floors))
    frame, flags, hours, _inputs = read
    if hours is None or not hours.index.equals(n.snapshots):
        # No hours for these snapshots: no price, never 0 or a partial one (GK B P3).
        frame, hours = None, None
        flags = sorted({*flags, "reserve_not_solved"})
    h = np.full(len(n.snapshots), np.nan) if hours is None else hours.to_numpy(dtype=float)
    multi = isinstance(n.snapshots, pd.MultiIndex)
    periods = list(n.snapshots.get_level_values(0).unique()) if multi else [None]
    lines: list[_K.Line] = []
    for prod in products:
        price, price_flags = RP.bound_price(n, prod)
        mw = None
        if frame is not None:
            cols = [c for c in frame.columns if c.rpartition(RP.SEP)[2] == prod.id]
            mw = frame[cols].sum(axis=1).to_numpy(dtype=float) if cols else np.zeros(len(h))
        base = [] if prod.direction == "symmetric" else ["activation_not_valued"]
        for p in periods:
            sel = (np.asarray(n.snapshots.get_level_values(0)) == p) if multi \
                else np.ones(len(h), bool)
            why = list(flags)
            if mw is not None and price is None:
                why += ["reserve_price_not_bound", *price_flags]
            amount = None
            if not why:
                pr = price.to_numpy(dtype=float)[sel]
                r = mw[sel]
                if np.isfinite(pr).all() and np.isfinite(r).all():
                    amount = float((h[sel] * pr * r).sum())
                else:
                    why.append("reserve_not_solved")
            lines.append(_K.Line(period=None if p is None else int(p),
                                 contract_id=f"reserve:{prod.id}", payer=prod.counterparty,
                                 payee=site_party, value_stream=RESERVE_STREAM,
                                 quantity_mwh=None, amount=amount,
                                 flags=sorted(set(base + why))))
    return lines, sorted(set(flags))


def _digest_or_none(RP, products, floors) -> str | None:
    """The current reserve inputs digest, or None when it cannot be read (then no handed read matches)."""
    try:
        return RP.inputs_digest(products, floors)
    except Exception:  # noqa: BLE001 — unreadable reads again, and that read is stale
        return None


def _committed_ppa(n, c, got, sel, w_all, frame) -> list[_K.Line]:
    """A dispatch PPA's energy line at the price the LP committed: Σ w × p_gen
    × `ic_ppa_price` over the period (the cost row's formula)."""
    gens = list(c.asset_ids)
    p = n.generators_t.p
    if frame is None or any(g not in frame.columns or g not in p.columns for g in gens):
        return [_K.Line(**{**asdict(ln), "amount": None,
                           "flags": sorted(set(ln.flags) | {"ppa_price_not_committed"})})
                for ln in got]
    mw = p[gens].to_numpy(dtype=float)[sel]
    price = frame[gens].to_numpy(dtype=float)[sel]
    if np.isnan(mw).any() or np.isnan(price).any():
        amount = None
    else:
        amount = float((w_all[sel][:, None] * mw * price).sum())
    out = []
    for ln in got:
        if ln.value_stream == "ppa_energy" and ln.amount is not None:
            out.append(_K.Line(**{**asdict(ln), "amount": amount,
                                  "flags": sorted(set(ln.flags) | {"ppa_price_committed"})}))
        else:
            out.append(ln)
    return out


def _period_payload(res) -> dict | None:
    if res is None:
        return None
    monthly = {str(m): {str(k): _num(v) for k, v in row.items()}
               for m, row in res.monthly.iterrows()} if not res.monthly.empty else {}
    demand = res.demand_lines.copy()
    for c in demand.columns:
        demand[c] = demand[c].astype(object)
    return {
        "per_item": {k: _num(v) for k, v in res.per_item.items()},
        "per_item_sampled": {k: _num(v) for k, v in res.per_item_sampled.items()},
        "total": _num(res.total), "total_supported": _num(res.total_supported),
        "complete": bool(res.complete),
        "flags": {k: list(v) for k, v in res.flags.items() if v},
        "notes": {k: list(v) for k, v in res.notes.items() if v},
        "unsupported_items": list(res.unsupported_items),
        "monthly": monthly,
        "demand_lines": _json(demand.to_dict(orient="records")),
        "fixed_lines": _json(res.fixed_lines.astype(object).to_dict(orient="records")),
    }


def _retail(parsed) -> tuple[dict, list[str]]:
    out, flags = {}, []
    for c in parsed.contracts:
        if c.type != "retail":
            continue
        try:
            out[c.id] = _K.retail_parties(c, parsed.import_tariff)
        except (_K.ContractError, TypeError, ValueError) as exc:     # review F1
            out[c.id] = None
            flags.append(f"contract_not_settled:{c.id}:{str(exc)[:160]}")
    return out, flags


def _gap_summary(gap: dict) -> dict:
    """What the chat must see first (review F7): the gates, and per period and
    kind the LP, billed and unattributed amounts."""
    return {"gates": gap.get("gates") or [],
            "periods": {p: {k: {"lp": v.get("lp"), "billed": v.get("billed"),
                                "unattributed_pct": v.get("unattributed_pct")}
                            for k, v in per.items()}
                        for p, per in (gap.get("periods") or {}).items()}}


def compute_billing(n, cfg, *, state: dict | None = None,
                    result_df: Callable[..., Any]) -> dict | None:
    commercial = getattr(cfg, "commercial", None)
    if not commercial or not _solved(n):
        return None
    parsed = _lp._parse(commercial)
    if parsed.import_tariff is None and not parsed.contracts:
        return None                                   # nothing to bill (review F13)
    bill = _billing.bill_site(n, commercial)
    if "not_solved" in bill.flags:
        return None
    flags = list(bill.flags)
    if parsed.import_tariff is None:
        # No bill, so `bill_site` compared no records: the contracts' drift
        # (a dispatch PPA edited since the solve) is still stated (F3).
        drift, solve = _billing._drift_flags(n, parsed)
        flags += [f for f in drift if f != "solve_provenance_unknown"]
        # …and the gap sees it too, so an edited dispatch PPA is the change's,
        # not an unexplained gap (round 2 R2-1).
        bill.flags = sorted(set(bill.flags) | set(flags))
        bill.provenance = {**bill.provenance, "drift": solve["drift"],
                           "recipe_changed": solve["recipe_changed"]}
    pq = physical_quantities(n, cfg, result_df=result_df)
    pq["result_df"] = result_df
    lines, contract_flags = settlement_lines(n, parsed, pq)
    retail, retail_flags = _retail(parsed)
    gap = _gap.billing_vs_lp_gap(n, commercial, bill,
                                 settlement_lines=lines if parsed.contracts else None)
    if state is not None:
        from services.finance.report import store_billing_frames

        store_billing_frames(state, _billing.compact_frames(bill))
    record = _SI.contracts_record(parsed)
    per_period = {_key(p): _period_payload(r) for p, r in bill.per_period.items()}
    reserve, reserve_flags = reserve_lines(n, cfg, parsed.site_party)
    # Summary first, detail last: a chat reads the head of the payload (F7).
    _peaks, demand_info, demand_readable = _lp.demand_record(n)
    demand_note = _lp.demand_bill_note(demand_info) if demand_readable else _lp.DEMAND_RECORD_UNREADABLE_BILL
    return _json({
        "summary": {k: (None if v is None else {"total": v["total"],
                                                "total_supported": v["total_supported"],
                                                "per_item": v["per_item"]})
                    for k, v in per_period.items()},
        "flags": sorted(set(flags)),
        **({"demand_charge_note": demand_note} if demand_note else {}),
        "contracts": {"lines": [asdict(ln) for ln in lines],
                      "flags": sorted(set(contract_flags + retail_flags)),
                      "retail": retail},
        "gap_summary": _gap_summary(gap),
        "per_period": per_period,
        "export": _export(n, commercial),
        "gap": gap,
        "provenance": {**bill.provenance, "contracts": record},
        # Reserve capacity payments (DC 06): only when the config has products.
        **({"reserve": {"lines": [asdict(ln) for ln in reserve],
                        "flags": reserve_flags, "not_modelled": RESERVE_NOT_MODELLED}}
           if reserve else {}),
    })


def _export(n, commercial) -> dict:
    """Per period: the export's volume (MWh), revenue and average price; {} when the
    config prices no export (guided-results 08)."""
    from services.results.value_flows import export_block

    return export_block(n, commercial)


# ── the bill preview of a draft tariff (IC P3 WP3.7b) ──────────────────────

PREVIEW_FLAG = "preview_dispatch_not_optimised_for_draft"


def compute_billing_preview(n, cfg, tariff) -> dict | None:
    """What the last solve's dispatch would be billed under a DRAFT import
    tariff (plan WP3.7b). The draft replaces the stored tariff (and its Library
    ref) in a copy of the commercial config, is checked with
    `lp_bindings.validate_for_network` — never `bind_commercial`, which writes
    series and the FCA registry — and rated by `bill_site`. Nothing is stored.
    The drift flags compare the solve with the CONFIG, which the draft is not:
    they are replaced by `preview_dispatch_not_optimised_for_draft` (the
    dispatch was optimised for the attached tariff). No settlement and no gap
    are computed (stated in the payload). None before a solve. Raises
    `ValueError` (pydantic) / `CommercialBindingError` for a draft that does not
    validate or bind on this network — the route's 422."""
    commercial = getattr(cfg, "commercial", None)
    if not commercial or not _solved(n):
        return None
    draft = {**commercial, "import_tariff": tariff}
    for key in ("import_tariff_ref", "import_tariff_id", "value_flows"):
        draft.pop(key, None)
    parsed = _lp._parse(draft)
    _lp.validate_for_network(n, parsed)
    bill = _billing.bill_site(n, parsed)
    if "not_solved" in bill.flags:
        return None
    drift, _solve = _billing._drift_flags(n, parsed)
    flags = {f for f in bill.flags if f not in set(drift)} | {PREVIEW_FLAG}
    # A contract the SAVE would refuse with this tariff (a retail contract
    # naming another tariff id) is said here, not only at save (review #9).
    flags |= {f"preview_contract_problem:{code}"
              for code, _msg, _dispatch in _lp.contract_problems(n, parsed)}
    flags = sorted(flags)
    per_period = {_key(p): _period_payload(r) for p, r in bill.per_period.items()}
    provenance = {k: v for k, v in bill.provenance.items()
                  if k not in ("drift", "recipe_changed")}
    return _json({
        "summary": {k: (None if v is None else {"total": v["total"],
                                                "total_supported": v["total_supported"],
                                                "per_item": v["per_item"]})
                    for k, v in per_period.items()},
        "flags": flags,
        "contracts": {"lines": [], "flags": ["contracts_not_settled_in_preview"], "retail": {}},
        "gap_summary": {"gates": [], "periods": {}},
        "per_period": per_period,
        "gap": None,
        "provenance": {**provenance, "preview": True, "gap": "not_computed_for_preview"},
    })
