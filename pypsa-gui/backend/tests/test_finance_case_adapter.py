"""
The finance adapter: a solved network and its P3 ledger → a `FinanceCase`
(Edge Investment Case P4, plan C1, C3, C5, C6, C13, C14; WP4.6a).

- `rate_meter` factored out of `bill_site`: every P2 bill unchanged (a copy
  of the pre-refactor body is the oracle).
- F6: the counterfactual on a toy site by hand (1 MW load, 2 MW PV, TOU +
  demand charge, a grid-side supply generator at 50/MWh).
- The integration fixture (`build_edge_hourly_year`): the template is the
  ledger's owner net to the cent, the year-1 incremental EBITDA identity, a
  finite equity IRR (pinned); the BESS cycles and the site exports.
- C3 on the 7-day fixture (`template_not_annual:168`, `annualise`), a load-free
  site (incremental = total), the shed exclusion, the commodity cross-check
  refusals, the connection / supply flags, a lossy PoC, staged builds, owner
  resolution, contract lines and overnight costs.
"""
from __future__ import annotations

import copy
import dataclasses
import time
from datetime import date

import numpy as np
import pandas as pd
import pytest

from models.finance import ESCALATION_CLASSES, FinanceInputs
from services.commercial.lp_bindings import same_party
from services.finance.case import CONTRACT_CLASS, FinanceRefused
from tests.test_value_flow_reconciliation import (
    DEMAND, FEE, FEED_IN, FIXED, LEASE, LEVY, PPA, REF, TOU, VF, _commercial, _ledger, _network,
    _solve,
)

OWNED = {**copy.deepcopy(VF),
         "asset_owners": [{"asset_id": "pv", "component": "Generator", "owner": "site"},
                          {"asset_id": "bess", "component": "StorageUnit", "owner": "site"}]}
COD = date(2030, 1, 1)


def _fin(**over) -> FinanceInputs:
    kw = dict(financial_close=date(2029, 1, 1), cod_by_asset={"pv": COD, "bess": COD},
              analysis_years=15, contingency_share=0.0,
              escalation={c: 0.02 for c in ESCALATION_CLASSES},
              degradation_by_asset={"pv": 0.005}, tax_losses="offset_other_income",
              financing_fee_tax="not_deducted", wacc_nominal=0.07, cost_of_equity=0.10,
              inflation=0.02)
    kw.update(over)
    return FinanceInputs(**kw)


def _case(n, cfg, fin=None, **kw):
    import routers.results as R
    from services.results.finance_case import build_finance_case

    return build_finance_case(n, cfg, fin or _fin(), result_df=R._result_df, **kw)


def _refused(n, cfg, fin=None, **kw) -> FinanceRefused:
    with pytest.raises(FinanceRefused) as exc:
        _case(n, cfg, fin, **kw)
    return exc.value


def _edge7(**_):
    """The 7-day P1 edge site of the P3 fixtures, its grid supply made
    supply-only and export absorbed by an uncosted sink (WP4.0 review B1)."""
    n = _network()
    n.generators.loc["grid_supply", "p_min_pu"] = 0.0
    n.add("Generator", "grid_sink", bus="grid", carrier="grid", p_nom=200.0, p_max_pu=0.0,
          p_min_pu=-1.0, marginal_cost=0.0)
    n.links.loc["export", "marginal_cost"] = 0.0
    return n


def _owner_net(ledger, p, owner="site") -> float:
    total = 0.0
    for ln in ledger.periods[p]:
        if ln.basis != "cash":
            continue
        if same_party(ln.payee, owner):
            total += ln.amount
        elif same_party(ln.payer, owner):
            total -= ln.amount
    return total


def _lines(t) -> dict:
    return {ln.key: ln for ln in t.lines}


def _net(t) -> float:
    return sum(ln.amount for ln in t.lines)


def _flag_num(flags, prefix) -> float:
    got = [f for f in flags if f.startswith(prefix)]
    assert len(got) == 1, flags
    return float(got[0][len(prefix):])


# ── the rate_meter refactor pins every P2 bill ──────────────────────────────


def _legacy_bill_site(n, commercial, *, meter_history=None):
    """`bill_site` as it was before `rate_meter` was factored out (50cd1b5^),
    verbatim but for the module prefix: the oracle of the refactor."""
    from services.commercial import billing as B
    from services.commercial import hashing as _H
    from services.commercial import lp_bindings as _lp
    from services.commercial.tariff_engine import rate

    cfg = _lp._parse(commercial)
    tariff = cfg.import_tariff
    links = _lp.import_links(cfg)
    needed = links + ([cfg.export_link] if cfg.export_link else [])
    if tariff is None or not B._solved(n, needed):
        return B.SiteBill(per_period={}, flags=["not_solved"] if tariff is not None
                          else ["no_import_tariff"])
    flags: list[str] = []
    history = meter_history if meter_history is not None else (cfg.meter_history_peaks_kw or None)
    p0 = n.links_t.p0
    imp_all = np.sum([B._flow(p0, link, flags) for link in links], axis=0)
    exp_all = (B._flow(p0, cfg.export_link, flags) if cfg.export_link
               else np.zeros(len(n.snapshots)))
    w_all = n.snapshot_weightings.objective.to_numpy(dtype=float)
    multi = isinstance(n.snapshots, pd.MultiIndex)
    periods = list(n.snapshots.get_level_values(0).unique()) if multi else [None]
    poc = cfg.poc_link
    pn = n.links.at[poc, "p_nom_opt"] if "p_nom_opt" in n.links.columns else np.nan
    p_nom_mw = float(pn) if np.isfinite(pn) else float(n.links.at[poc, "p_nom"])
    years_w = (n.investment_period_weightings["years"] if multi else None)
    cap_rec = n.meta.get(_lp.META_CAPACITY) or {}
    cap_periods = None
    if cap_rec.get("contracted") or cap_rec.get("fixed"):
        cap_periods = set()
        for c in (cap_rec.get("contracted") or {}).values():
            cap_periods |= set(c.get("eur_per_mw_by_period") or {})
        for c in (cap_rec.get("fixed") or {}).values():
            cap_periods |= set(c.get("eur_by_period") or {})
    per_period, calendar, errors = {}, {}, {}
    for i, p in enumerate(periods):
        key = None if p is None else int(p)
        sel = (n.snapshots.get_level_values(0) == p) if multi else np.ones(len(n.snapshots), bool)
        ts = pd.DatetimeIndex(n.snapshots[sel].get_level_values(-1) if multi
                              else n.snapshots[sel])
        idx = ts.tz_localize("UTC") if cfg.timezone and ts.tz is None else ts
        step = B._step_hours(ts)
        represents, billing_period = B._represented(ts, w_all[sel], step)
        calendar[key] = billing_period
        active = True
        if multi:
            active = bool(n.get_active_assets("Link", p).reindex([poc]).fillna(False).iloc[0])
            if cap_periods is not None:
                active = str(key) in cap_periods
        dispatch = pd.DataFrame({"import_mw": imp_all[sel], "export_mw": exp_all[sel]},
                                index=idx)
        try:
            per_period[key] = rate(
                dispatch, tariff, step_hours=step, timezone=cfg.timezone,
                billing_period=billing_period, represents_hours=represents,
                meter_history=history if i == 0 else None,
                capacity_kw=p_nom_mw * B._KW_PER_MW if active else 0.0,
                power_factor=cfg.power_factor)
        except ValueError as exc:
            per_period[key] = None
            flags.append(f"period_not_billed:{'_' if key is None else key}:"
                         f"{'billing_period_unknown' if 'billing_period' in str(exc) else 'invalid_dispatch'}")
            errors[key] = str(exc)[:300]
    for res in per_period.values():
        for f in (res.flags.get("_tariff") if res is not None else None) or []:
            if f not in flags:
                flags.append(f)
    drift, solve = B._drift_flags(n, cfg)
    flags += drift
    provenance = {
        "tariff_hash": _H.digest(tariff), "tariff_hash_version": _H.HASH_VERSION, **solve,
        "period_years": ({int(p): float(years_w.loc[p]) for p in periods} if multi else None),
        "billing_calendar": calendar, "capacity_basis": {"link": poc, "p_nom_mw": p_nom_mw},
        "timezone": cfg.timezone, "period_errors": errors,
    }
    return B.SiteBill(per_period=per_period, flags=flags, provenance=provenance)


def _same_bill(a, b):
    assert a.flags == b.flags
    assert a.provenance == b.provenance
    assert set(a.per_period) == set(b.per_period)
    for k, ra in a.per_period.items():
        rb = b.per_period[k]
        assert (ra is None) == (rb is None)
        if ra is None:
            continue
        assert ra.per_item == rb.per_item and ra.per_item_sampled == rb.per_item_sampled
        assert ra.total == rb.total and ra.flags == rb.flags
        pd.testing.assert_frame_equal(ra.lines, rb.lines)
        pd.testing.assert_frame_equal(ra.monthly, rb.monthly)
        pd.testing.assert_frame_equal(ra.demand_lines, rb.demand_lines)


@pytest.mark.live_solve
@pytest.mark.parametrize("multi", [False, True], ids=["flat", "multi"])
def test_rate_meter_leaves_every_p2_bill_unchanged(reset_backend, multi):
    from services.commercial import billing as B
    from services.commercial import lp_bindings as _lp

    n, cfg = _solve(_network(multi=multi), _commercial(), multi=multi)
    _same_bill(B.bill_site(n, cfg.commercial), _legacy_bill_site(n, cfg.commercial))
    hist = {"2029-12": 30_000.0}
    _same_bill(B.bill_site(n, cfg.commercial, meter_history=hist),
               _legacy_bill_site(n, cfg.commercial, meter_history=hist))
    # rate_meter on the solved meter IS the site bill.
    parsed = _lp._parse(cfg.commercial)
    imp = n.links_t.p0["import"].clip(lower=0.0).to_numpy(float)
    exp = n.links_t.p0["export"].clip(lower=0.0).to_numpy(float)
    metered = B.rate_meter(n, parsed, imp, exp)
    site = B.bill_site(n, cfg.commercial)
    for k, res in site.per_period.items():
        assert metered.per_period[k].per_item_sampled == pytest.approx(res.per_item_sampled,
                                                                       abs=1e-6)
    no_tariff = {**cfg.commercial, "import_tariff": None}
    assert B.rate_meter(n, no_tariff, imp, exp).flags == ["no_import_tariff"]


# ── F6: the counterfactual on a toy site, by hand ───────────────────────────


def _f6_network():
    import pypsa

    n = pypsa.Network()
    idx = pd.date_range("2030-01-01", periods=8760, freq="h")
    n.set_snapshots(idx)
    for b in ("grid", "poc", "site"):
        n.add("Bus", b, carrier="AC")
    hour = np.asarray(idx.hour)
    midday = (hour >= 10) & (hour < 14)
    n.add("Generator", "grid_supply", bus="grid", p_nom=10.0, marginal_cost=50.0)
    n.add("Link", "import", bus0="grid", bus1="poc", p_nom=5.0, eh_role="grid_import")
    n.add("Link", "poc_site", bus0="poc", bus1="site", p_nom=10.0, p_min_pu=-1.0)
    n.add("Generator", "pv", bus="site", carrier="solar", p_nom=2.0,
          p_max_pu=midday.astype(float), marginal_cost=0.0, overnight_cost=1_000_000.0,
          discount_rate=0.07, lifetime=25.0)
    n.add("Load", "load", bus="site", p_set=1.0 + 0.5 * midday)
    return n


F6_VF = {**copy.deepcopy(VF),
         "asset_owners": [{"asset_id": "pv", "component": "Generator", "owner": "site"}]}


@pytest.mark.live_solve
def test_f6_the_counterfactual_on_a_toy_site_by_hand(reset_backend):
    """1 MW load (+0.5 MW 10–14 h), 2 MW PV (10–14 h, curtailed to the load:
    no export), TOU 60 / 180 $/MWh (night 0–6 h), 9 $/kW-month demand, supply
    at 50 $/MWh. Per day: counterfactual energy 6·60 + 14·180 + 4·1.5·180 =
    3,960, actual 6·60 + 14·180 = 2,880; demand 1,500 vs 1,000 kW a month;
    commodity 50 × 26 vs 50 × 20 MWh a day."""
    from services.finance.engine import run_case
    from services.finance.tax import DepreciationClass, TaxLayer, sl_half_year

    com = {"poc_link": "import", "value_flows": F6_VF,
           "import_tariff": {"id": "t", "name": "t", "jurisdiction": "US",
                             "valid_from": "2029-01-01", "items": [TOU, DEMAND]}}
    n, cfg = _solve(_f6_network(), com)
    case = _case(n, cfg, _fin(cod_by_asset={"pv": COD}))
    (t,), (cf,) = case.templates, case.counterfactual
    act, cfl = _lines(t), _lines(cf)
    assert act["bill:energy"].amount == pytest.approx(-2_880.0 * 365, abs=0.01)
    assert cfl["bill:energy"].amount == pytest.approx(-3_960.0 * 365, abs=0.01)
    assert act["bill:demand"].amount == pytest.approx(-1_000 * 9.0 * 12, abs=0.01)
    assert cfl["bill:demand"].amount == pytest.approx(-1_500 * 9.0 * 12, abs=0.01)
    assert act["asset:opex:Generator:grid_supply"].amount == pytest.approx(-50.0 * 20 * 365,
                                                                           abs=0.01)
    # The counterfactual commodity is keyed like the actual one (review B1):
    # a shared key stays netted as a saving, never an "asset cost" of the PV.
    commodity = "asset:opex:Generator:grid_supply"
    assert cfl[commodity].amount == pytest.approx(-50.0 * 26 * 365, abs=0.01)
    assert (cfl[commodity].source, cfl[commodity].source_id) == ("counterfactual", "commodity")
    assert "counterfactual:commodity" not in cfl
    incremental = (3_960 - 2_880) * 365 + 500 * 9.0 * 12 + 50.0 * 6 * 365      # 557,700
    assert _net(t) - _net(cf) == pytest.approx(incremental, abs=0.01)
    # C5 first order: S = the avoided ENERGY-volume value (energy items +
    # commodity; the demand charge saving is not degraded — plan C5 review),
    # g = 1 (the only generator): 557,700 − 500 × 9 × 12 = 503,700.
    s_energy = incremental - 500 * 9.0 * 12
    assert act["bill_degradation:pv"].amount == pytest.approx(s_energy, abs=0.01)
    assert act["bill_degradation:pv"].degrades_with == "pv"
    assert act["bill_degradation_base:pv"].amount == pytest.approx(-s_energy, abs=0.01)
    assert act["bill_degradation_base:pv"].degrades_with is None
    assert {act[k].source for k in ("bill_degradation:pv", "bill_degradation_base:pv")} == \
        {"degradation"}
    assert t.energy_mwh == pytest.approx({"pv": 1.5 * 4 * 365})
    assert "degradation_bill_first_order" in case.flags
    assert not any(f.startswith("counterfactual_exceeds") for f in case.flags)
    assert case.assets[0].overnight_cost == pytest.approx(2_000_000.0)
    layer = (TaxLayer(name="corp", rate=0.25,
                      depreciation=(DepreciationClass("all", 1.0, sl_half_year(10)),)),)
    r = run_case(case, layers=layer)
    assert r.op_incremental["net"][1] == pytest.approx(incremental, abs=0.01)      # COD year
    # Year 2: the PV's energy-volume bill value degraded by 0.5 %, everything
    # escalated 2 % (the demand saving does not degrade).
    assert r.op_incremental["net"][2] == pytest.approx(
        incremental * 1.02 - s_energy * 0.005 * 1.02, abs=0.01)
    # LCOE (review B1): the PV's own costs are 0 (no fom / vom), so the value
    # is the incremental cash and LCOE = (PV capex + PV tax) / PV energy at the
    # cost of equity (10 %), all equity, offset losses:
    #   inc_k = 1.02^(k−1) · (557,700 − 503,700 · (1 − 0.995^(k−1))), k = 1…15
    #   tax_k = 0.25 · (inc_k − 2,000,000 · SL-10 half-year_k)
    #   LCOE = (paid + Σ tax_k / 1.1^k) / Σ 2,190 · 0.995^(k−1) / 1.1^k, with
    #   paid = 2,000,000 / 1.02, a year before the case's year (E5-24; tax_k on it too)
    #        = 174.12 $/MWh (176.18 before E5-24, 629.79 with the key mismatch).
    from services.finance.tax import sl_half_year as _sl

    dep = list(_sl(10)) + [0.0] * 5
    paid = 2_000_000.0 / 1.02
    num, den = paid, 0.0
    for k in range(1, 16):
        inc_k = 1.02 ** (k - 1) * (incremental - s_energy * (1.0 - 0.995 ** (k - 1)))
        num += 0.25 * (inc_k - paid * dep[k - 1]) / 1.1 ** k
        den += 2_190.0 * 0.995 ** (k - 1) / 1.1 ** k
    assert num / den == pytest.approx(174.116, abs=1e-3)
    assert r.metrics["lcoe_nominal_per_mwh"] == pytest.approx(num / den, rel=1e-9)


# ── the integration fixture ─────────────────────────────────────────────────


def _hourly_year(**vf_over):
    from tests.fixtures.investment_case.edge_hourly_year import build_edge_hourly_year

    n = build_edge_hourly_year()
    h = np.arange(len(n.snapshots))
    n.links_t["ic_export_price"] = pd.DataFrame(
        {"export": 30.0 + 20.0 * np.sin(h / 24 * 2 * np.pi)}, index=n.snapshots)
    vf = {**copy.deepcopy(OWNED), "export_revenue_to": "asset_owner", **vf_over}
    com = {"poc_link": "import", "export_link": "export", "export_price_ref": REF,
           "import_tariff": {"id": "t", "name": "t", "jurisdiction": "US",
                             "valid_from": "2029-01-01", "items": [TOU, DEMAND, FIXED]},
           "connection": FEE, "value_flows": vf}
    return n, com


# Pinned (HiGHS 1.x): 15 operating years, all equity, one 25 % layer on SL-10,
# every class escalating 2 %, PV degrading 0.5 %/yr. The LP's optimum is
# degenerate in dispatch (money can move between lines that degrade
# differently), hence 1e-5.
EQUITY_IRR_POST_TAX = 0.36893450      # energy-item S (plan C5 review); 0.36207517 before E5-24


@pytest.mark.live_solve
def test_the_integration_fixture_end_to_end(reset_backend):
    from services.commercial import billing as B
    from services.finance.engine import run_case
    from services.finance.tax import DepreciationClass, TaxLayer, sl_half_year
    from services.results.finance_case import finance_case_hash

    n, com = _hourly_year()
    n, cfg = _solve(n, com)
    # The demand-charge commercial solve cycles the BESS and exports.
    w = n.snapshot_weightings.objective.to_numpy(float)
    assert float((w * n.storage_units_t.p_dispatch["bess"]).sum()) > 0
    export = n.links_t.p0["export"].to_numpy(float)
    assert float((w * export).sum()) > 0
    inputs, vf, ledger, _res = _ledger(n, cfg)
    # The BESS keeps its capacity here: the identity below is the year's as solved (its wear:
    # `test_battery_fade.py`).
    case = _case(n, cfg, _fin(degradation_by_asset={"pv": 0.005, "bess": [0.0]}))
    (t,), (cf,) = case.templates, case.counterfactual
    assert (t.first_year, t.money_year, case.base_year, case.cod) == (2030, 2030, 2030, COD)
    # The template is the ledger's owner net to the cent (the C5 pair nets 0).
    assert _net(t) == pytest.approx(_owner_net(ledger, "_"), abs=0.005)
    lines = _lines(t)
    assert lines["export_price:export_price:pv"].degrades_with == "pv"
    assert lines["bill_degradation:pv"].degrades_with == "pv"
    assert set(t.energy_mwh) == {"pv"}                     # generators only, never storage
    assert _lines(cf)["connection:fee"] == lines["connection:fee"]       # identical: they cancel
    assert t.energy_mwh["pv"] == pytest.approx(float((w * n.generators_t.p["pv"]).sum()))
    # The uncosted grid_sink passes the commodity check; the BESS shaved the peak.
    assert not any("commodity_not_established" in f for f in case.flags)
    assert "counterfactual_exceeds_connection" in case.flags
    assert "counterfactual_exceeds_supply" not in case.flags

    # Year-1 incremental EBITDA identity, each term from its own source.
    bill = B.bill_site(n, cfg.commercial).per_period[None].per_item_sampled
    load = n.loads_t.p_set["site_load"].to_numpy(float)
    imp = n.links_t.p0["import"].clip(lower=0.0).to_numpy(float)
    cf_bill = B.rate_meter(n, cfg.commercial, load, np.zeros(len(load))).per_period[None]
    price = n.links_t["ic_export_price"]["export"].to_numpy(float)
    export_value = float((w * export * price).sum())
    asset_opex = float((w * n.storage_units_t.p_dispatch["bess"]).sum()) * 0.5
    identity = ((sum(cf_bill.per_item_sampled.values()) + 60.0 * float((w * load).sum()))
                - (sum(bill.values()) + 60.0 * float((w * imp).sum()))
                + export_value - asset_opex)
    layer = (TaxLayer(name="corp", rate=0.25,
                      depreciation=(DepreciationClass("all", 1.0, sl_half_year(10)),)),)
    r = run_case(case, layers=layer)
    assert r.op_incremental["net"][1] == pytest.approx(identity, abs=0.01)
    assert r.op_incremental["net"][1] > 0
    irr = r.metrics["equity_post_tax_irr"]
    assert irr is not None and np.isfinite(irr)
    assert irr == pytest.approx(EQUITY_IRR_POST_TAX, abs=1e-5)
    # LCOE (review B1): the PV + BESS's own costs are the BESS's vom only (the
    # commodity and the C5 pair are no longer "asset costs"): 141.87 $/MWh (143.23 before E5-24),
    # was 609.46 with the key mismatch.
    assert r.metrics["lcoe_nominal_per_mwh"] == pytest.approx(141.87, abs=0.01)

    # C6 / C10 inputs and the hash.
    assets = {a.name: a for a in case.assets}
    assert assets["pv"].overnight_cost == pytest.approx(700_000.0 * 40)
    assert assets["bess"].overnight_cost == pytest.approx(1_000_000.0 * 10)
    assert (assets["pv"].carrier, assets["bess"].lifetime_years) == ("solar", 15.0)
    assert case.lp_basis.discount_rate == pytest.approx(0.07)
    assert case.lp_basis.asset_discount_rates == {"pv": 0.07, "bess": 0.07}
    # A later COD on a single-period network has no period of its own to start
    # in (P5c rule P5-a; was `cod_mismatch` before staged builds).
    assert _refused(n, cfg, _fin(cod_by_asset={"pv": COD, "bess": date(2031, 1, 1)})).code == \
        "staged_cod_not_active_period:bess"
    # Two CODs in one year are still one too many: the engine is annual.
    assert _refused(n, cfg, _fin(cod_by_asset={"pv": COD, "bess": date(2030, 7, 1)})).code == \
        "cod_mismatch"
    h = finance_case_hash(case)
    assert len(h) == 16
    assert finance_case_hash(_case(n, cfg)) == finance_case_hash(_case(n, cfg)) != h
    assert h != finance_case_hash(_case(n, cfg, _fin(wacc_nominal=0.08)))


# ── C3: the template must be a year ─────────────────────────────────────────


@pytest.mark.live_solve
def test_a_seven_day_template_is_refused_or_annualised(reset_backend):
    from services.commercial import billing as B

    n, cfg = _solve(_edge7(), _commercial(OWNED, contracts=[]))
    assert _refused(n, cfg).code == "template_not_annual:168"
    # The bill is established on the partial year (demand items with no
    # billing period, not `period_not_billed`; plan round 2 R6).
    bill = B.bill_site(n, cfg.commercial)
    assert bill.per_period[None] is not None and bill.provenance["billing_calendar"][None] is None
    assert not any(f.startswith("period_not_billed") for f in bill.flags)
    inputs, _vf, ledger, _ = _ledger(n, cfg)
    case = _case(n, cfg, _fin(annualise=True))
    assert "template_annualised:52.14" in case.flags
    (t,), (cf,) = case.templates, case.counterfactual
    f = 8760.0 / 168.0
    assert _net(t) == pytest.approx(_owner_net(ledger, "_") * f
                                    - inputs.bill["_"]["demand"] * (12.0 - f), abs=0.01)
    # A monthly-billed item (the demand charge) scales by 12 / the months
    # present (one January week: 12), not 8,760 / 168 (review B5); the rest by f.
    assert _lines(t)["bill:demand"].amount == pytest.approx(
        -inputs.bill["_"]["demand"] * 12.0, abs=1e-6)
    assert "template_annualised_monthly:demand:12" in case.flags
    w = n.snapshot_weightings.objective.to_numpy(float)
    assert t.energy_mwh["pv"] == pytest.approx(float((w * n.generators_t.p["pv"]).sum()) * f)
    # The commodity is established on the meter basis, annualised too.
    served = n.loads_t.p_set["site_load"].to_numpy(float)
    assert _lines(cf)["asset:opex:Generator:grid_supply"].amount == pytest.approx(
        -50.0 * float((w * served).sum()) * f, abs=0.01)
    peak_cf = float(served.max()) * 1000.0
    assert _lines(cf)["bill:demand"].amount == pytest.approx(-9.0 * peak_cf * 12.0, rel=1e-9)


def test_the_period_year_and_the_leap_year_hours():
    import pypsa

    from services.results.finance_case import _period_year_and_hours

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2032-01-01", periods=8784, freq="h"))
    assert _period_year_and_hours(n, None) == (2032, 8784.0, 2032)
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-12-31 12:00", periods=48, freq="h"))
    n.snapshot_weightings["objective"] = [1.0] * 12 + [3.0] * 36
    assert _period_year_and_hours(n, None) == (2031, 120.0, 2031)       # the weight majority


# ── C13: the counterfactual's edges ─────────────────────────────────────────


@pytest.mark.live_solve
def test_a_load_free_generator_site_is_incremental_equals_total(reset_backend):
    from services.finance.engine import run_case
    from services.finance.tax import DepreciationClass, TaxLayer, sl_half_year

    n = _edge7()
    n.remove("Load", "site_load")
    n.remove("StorageUnit", "bess")
    n.generators.loc["pv", "p_nom_extendable"] = False
    n.generators.loc["pv", "p_nom"] = 30.0
    vf = {**copy.deepcopy(VF), "asset_owners": [{"asset_id": "pv", "component": "Generator",
                                                 "owner": "site"}]}
    com = _commercial(vf, contracts=[])
    com.pop("connection")
    com["import_tariff"]["items"] = [TOU, DEMAND, FEED_IN]
    n, cfg = _solve(n, com)
    case = _case(n, cfg, _fin(annualise=True, cod_by_asset={"pv": COD}))
    (cf,) = case.counterfactual
    assert cf.lines and all(ln.amount == pytest.approx(0.0, abs=1e-9) for ln in cf.lines)
    assert not any(f.startswith("load_shed_excluded") for f in case.flags)
    layer = (TaxLayer(name="corp", rate=0.25,
                      depreciation=(DepreciationClass("all", 1.0, sl_half_year(10)),)),)
    r = run_case(case, layers=layer)
    total = r.op.revenue - r.op.costs
    assert np.allclose(r.op_incremental["counterfactual"], 0.0)
    assert np.allclose(r.op_incremental["net"], total)
    assert total[1] > 0                                     # it earns the export


@pytest.mark.live_solve
def test_shed_load_is_excluded_on_both_sides_and_disclosed(reset_backend):
    """The served load = demand − the DSR shed (per bus) − the VoLL shed (per
    load): the counterfactual is rated on it, and the actual meter carries the
    same shed (it never served it). Never valued (the P2 carry-in)."""
    from services.commercial import billing as B

    n = _edge7()
    n.links.loc["import", "p_nom_extendable"] = False
    n.links.loc["import", "p_nom"] = 1.0                   # scarce enough to shed
    n.generators.loc["pv", "p_nom_extendable"] = False
    n.generators.loc["pv", "p_nom"] = 5.0
    com = _commercial(OWNED, contracts=[])
    com.pop("connection")
    state: dict = {}
    n, cfg = _solve(n, com, state=state, dsr_price_eur_per_mwh=40.0, dsr_share_of_load=0.1,
                    dsr_buses=["site"], voll=1000.0)
    ll = state["last_lost_load"]
    w = n.snapshot_weightings.objective.to_numpy(float)
    dsr = n.buses_t["ic_dsr_p"]["site"].to_numpy(float)
    voll = ll["lost_load_t"]["site_load"].reindex(n.snapshots).fillna(0.0).to_numpy(float)
    assert (w * dsr).sum() > 0 and (w * voll).sum() > 0
    demand = n.loads_t.p_set["site_load"].to_numpy(float)
    served = demand - dsr - voll
    # The actual side carries the same shed: its supply balances the served load.
    supply = (n.links_t.p0["import"] - n.links_t.p0["export"] + n.generators_t.p["pv"]
              + n.storage_units_t.p["bess"]).to_numpy(float)
    assert float((w * supply).sum()) == pytest.approx(float((w * served).sum()), rel=1e-6)
    case = _case(n, cfg, _fin(annualise=True), lost_load=ll)
    assert _flag_num(case.flags, "load_shed_excluded:") == pytest.approx(
        float((w * (dsr + voll)).sum()), abs=0.01)
    (cf,) = case.counterfactual
    f = 8760.0 / 168.0
    # The site without the owner's assets imports at most the 1 MW connection:
    # it is billed on that, and the served load above it is shed at the VoLL
    # (owner decision 2026-10-15). The actual side's own shed stays excluded.
    carried = np.minimum(served, 1.0)
    want = B.rate_meter(n, cfg.commercial, carried, np.zeros(len(served))).per_period[None]
    assert _lines(cf)["bill:energy"].amount == pytest.approx(
        -want.per_item_sampled["energy"] * f, abs=1e-6)
    above = float((w * np.clip(served - 1.0, 0.0, None)).sum())
    assert _flag_num(case.flags, "counterfactual_shed_at_voll:") == pytest.approx(above, abs=0.01)
    assert _lines(cf)["counterfactual:shed_at_voll"].amount == pytest.approx(
        -1000.0 * above * f, rel=1e-6)
    (t,) = case.templates
    assert not any("dsr" in k or "voll" in k for k in _lines(t))      # disclosed, never cash


@pytest.mark.live_solve
@pytest.mark.parametrize("extra, reason", [
    ("peaker", "several_priced_generators"),
    ("grid_load", "ledger_cross_check"),
], ids=["several_grid_side_generators", "grid_side_load"])
def test_the_commodity_is_not_established_off_the_meter_basis(reset_backend, extra, reason):
    n = _edge7()
    if extra == "peaker":
        n.add("Generator", "grid_peaker", bus="grid", carrier="grid", p_nom=10.0,
              marginal_cost=90.0)
    else:
        n.add("Load", "grid_load", bus="grid", p_set=5.0)
    n, cfg = _solve(n, _commercial(OWNED, contracts=[]))
    case = _case(n, cfg, _fin(annualise=True))
    assert "counterfactual_commodity_not_established" in case.flags
    assert f"counterfactual_commodity_not_established:{reason}" in case.flags
    (cf,) = case.counterfactual
    assert _lines(cf)["asset:opex:Generator:grid_supply"].amount is None
    (t,) = case.templates
    assert all(ln.amount is not None for ln in t.lines if ln.source == "asset")


@pytest.mark.live_solve
def test_a_counterfactual_above_the_poc_and_the_supply_is_flagged(reset_backend):
    n = _edge7()
    n.links.loc["import", "p_nom_extendable"] = False
    n.links.loc["import", "p_nom"] = 42.0          # the BESS shaves the 45 MW evening peak
    n.generators.loc["grid_supply", "p_nom"] = 43.0
    com = _commercial(OWNED, contracts=[])
    com.pop("connection")
    n, cfg = _solve(n, com)
    case = _case(n, cfg, _fin(annualise=True))
    assert {"counterfactual_exceeds_connection", "counterfactual_exceeds_supply"} <= \
        set(case.flags)
    (cf,) = case.counterfactual
    assert all(ln.amount is not None for ln in cf.lines)       # flagged, rated as metered


# ── losses between the meter and the load (owner decision DC-LOSSES-1) ───────

CO2 = {"eur_per_t_by_year": {2030: 100.0}, "money_year": 2030, "source": "test",
       "grid_t_per_mwh": 0.4, "grid_source": "test"}


def _lossy_f6(cable=1.0, transformer=1.0, by_hour=None):
    """The F6 site with losses on its import link and on the one-way link behind the meter."""
    n = _f6_network()
    n.links.loc["poc_site", "p_min_pu"] = 0.0
    n.links.loc["import", "efficiency"] = cable
    n.links.loc["poc_site", "efficiency"] = transformer
    if by_hour is not None:
        n.links_t["efficiency"] = pd.DataFrame({"poc_site": by_hour}, index=n.snapshots)
    return n


def _f6_case(n, com=None, **kw):
    n, cfg = _solve(n, com or _f6_com(), **kw)
    return _case(n, cfg, _fin(cod_by_asset={"pv": COD}))


@pytest.mark.live_solve
@pytest.mark.parametrize("cable, transformer", [(0.98, 1.0), (1.0, 0.98), (0.995, 0.99)])
def test_with_losses_a_plant_that_makes_nothing_saves_nothing(reset_backend, cable, transformer):
    """The plan and the site without it buy the losses alike: bill, commodity and CO2 net to 0 line by line."""
    n = _lossy_f6(cable, transformer)
    n.generators_t.p_max_pu["pv"] = 0.0
    case = _f6_case(n, {**_f6_com(), "co2_price": CO2})
    (t,), (cf,) = case.templates, case.counterfactual
    act, cfl = _lines(t), _lines(cf)
    keys = ["bill:energy", "bill:demand", "asset:opex:Generator:grid_supply", "co2:grid_import"]
    assert [cfl[k].amount for k in keys] == pytest.approx([act[k].amount for k in keys], rel=1e-7)
    assert cfl["co2:grid_import"].amount == pytest.approx(
        -100.0 * 0.4 * 26 * 365 / (cable * transformer), rel=1e-6)


@pytest.mark.live_solve
def test_the_site_without_the_plant_buys_its_losses_by_hand(reset_backend):
    """The F6 figures over 0.995 × 0.99: every load hour is bought with the losses on the way."""
    case = _f6_case(_lossy_f6(0.995, 0.99))
    (cf,) = case.counterfactual
    cfl, way = _lines(cf), 0.995 * 0.99
    assert cfl["bill:energy"].amount == pytest.approx(-3_960.0 * 365 / way, abs=0.01)
    assert cfl["bill:demand"].amount == pytest.approx(-1_500 * 9.0 * 12 / way, abs=0.01)
    assert cfl["asset:opex:Generator:grid_supply"].amount == pytest.approx(
        -50.0 * 26 * 365 / way, abs=0.01)
    assert _flag_num(case.flags, "counterfactual_includes_losses:2030:") == pytest.approx(
        26 * 365 * (1 / way - 1), abs=0.01)


@pytest.mark.live_solve
def test_the_losses_named_for_a_week_are_a_years_when_the_case_is(reset_backend):
    n = _lossy_f6(0.98)
    n.set_snapshots(n.snapshots[:168])
    n, cfg = _solve(n, _f6_com())
    case = _case(n, cfg, _fin(cod_by_asset={"pv": COD}, annualise=True))
    assert _flag_num(case.flags, "counterfactual_includes_losses:2030:") == pytest.approx(
        26 * 365 * (1 / 0.98 - 1), rel=1e-4)


@pytest.mark.live_solve
def test_the_losses_named_take_the_factor_of_the_cases_own_lines(reset_backend):
    """364 days count as a year (within 0.5 %): the lines are not scaled, so neither is the loss beside them."""
    n = _lossy_f6(0.98)
    n.set_snapshots(n.snapshots[:8736])
    n, cfg = _solve(n, _f6_com())
    case = _case(n, cfg, _fin(cod_by_asset={"pv": COD}, annualise=True))
    assert not any(f.startswith("template_annualised") for f in case.flags)
    (cf,) = case.counterfactual
    assert _lines(cf)["asset:opex:Generator:grid_supply"].amount == pytest.approx(-50.0 * 26 * 364 / 0.98, abs=0.01)
    assert _flag_num(case.flags, "counterfactual_includes_losses:2030:") == pytest.approx(
        26 * 364 * (1 / 0.98 - 1), abs=0.01)


@pytest.mark.live_solve
@pytest.mark.parametrize("price,named", [(50.0, True), (0.0, False)])
def test_a_site_that_buys_nothing_says_the_energy_of_the_comparison_has_no_line(reset_backend, price, named):
    """The PV covers every hour: the plan has no commodity line to set the comparison's against."""
    n = _lossy_f6(1.0)
    n.generators_t.p_max_pu["pv"] = 1.0
    n.generators.loc["grid_supply", "marginal_cost"] = price
    case = _f6_case(n)
    assert ("counterfactual_commodity_omitted:no_actual_import" in case.flags) is named


@pytest.mark.live_solve
def test_losses_that_differ_by_hour_are_bought_in_their_hour(reset_backend):
    hours = np.tile(np.arange(24), 365)
    case = _f6_case(_lossy_f6(by_hour=np.where(hours < 6, 0.8, 1.0)))
    (cf,) = case.counterfactual
    assert _lines(cf)["bill:energy"].amount == pytest.approx(
        -(6 * 60 / 0.8 + 3_600.0) * 365, abs=0.01)


@pytest.mark.live_solve
def test_a_converter_behind_the_losses_is_bought_with_them(reset_backend):
    """A heat pump of the site takes its 0.5 MW behind the same lossy link as the load."""
    n = _lossy_f6(1.0, 0.98)
    n.add("Bus", "heat", carrier="heat")
    n.add("Link", "pump", bus0="site", bus1="heat", p_nom=5.0, efficiency=2.0)
    n.add("Load", "heat_load", bus="heat", p_set=1.0)
    case = _f6_case(n)
    (cf,) = case.counterfactual
    assert _lines(cf)["asset:opex:Generator:grid_supply"].amount == pytest.approx(
        -50.0 * (26 + 12) * 365 / 0.98, abs=0.01)


@pytest.mark.live_solve
def test_what_the_connection_cannot_carry_is_priced_at_the_load(reset_backend):
    """The connection limits the meter: 1.3 MW there is 1.04 MW at the load. The rest is unserved load, not import."""
    n = _lossy_f6(0.8, 1.0)
    n.links.loc["import", "p_nom"] = 1.3            # 1.04 MW at the load: the plan carries every hour
    n, cfg = _solve(n, _f6_com(), voll=1000.0)
    case = _case(n, cfg, _fin(cod_by_asset={"pv": COD}), lost_load={"lost_load_t": pd.DataFrame()})
    (cf,) = case.counterfactual
    unserved = (1.5 - 1.3 * 0.8) * 4 * 365
    assert _flag_num(case.flags, "counterfactual_shed_at_voll:") == pytest.approx(unserved, abs=0.01)
    assert _lines(cf)["counterfactual:shed_at_voll"].amount == pytest.approx(-1000.0 * unserved, rel=1e-6)
    assert _lines(cf)["asset:opex:Generator:grid_supply"].amount == pytest.approx(
        -50.0 * (20 / 0.8 + 4 * 1.3) * 365, abs=0.01)


@pytest.mark.live_solve
def test_the_load_behind_the_largest_losses_is_shed_first(reset_backend):
    """10 MW connection, 6 MW behind 0.90 and 5 MW without losses: 11.667 MW at the meter. 1.5 MW behind the losses
    frees the 1.667 MW, as a solve would choose; shared over both loads it would be 1.571 MW."""
    n = _lossy_f6()
    n.links.loc["import", "p_nom"] = 10.0
    n.links.loc["poc_site", "p_nom"] = 20.0
    n.generators.loc["grid_supply", "p_nom"] = 20.0
    n.generators.loc["pv", "p_nom"] = 5.0
    n.generators_t.p_max_pu["pv"] = 1.0
    n.loads_t.p_set["load"] = 5.0
    n.add("Bus", "hall", carrier="AC")
    n.add("Link", "feeder", bus0="site", bus1="hall", p_nom=10.0, efficiency=0.9)
    n.add("Load", "hall_load", bus="hall", p_set=6.0)
    n, cfg = _solve(n, _f6_com(), voll=1000.0)
    case = _case(n, cfg, _fin(cod_by_asset={"pv": COD}), lost_load={"lost_load_t": pd.DataFrame()})
    assert _flag_num(case.flags, "counterfactual_shed_at_voll:") == pytest.approx(1.5 * 8760, rel=1e-6)
    (cf,) = case.counterfactual
    assert _lines(cf)["asset:opex:Generator:grid_supply"].amount == pytest.approx(-50.0 * 10 * 8760, rel=1e-6)
    # Lost after the shed: 4.5 MW behind 0.90.
    assert _flag_num(case.flags, "counterfactual_includes_losses:2030:") == pytest.approx(0.5 * 8760, rel=1e-6)


@pytest.mark.live_solve
def test_a_site_whose_whole_load_is_shed_names_no_losses(reset_backend):
    """An island: its lossy connection is closed, so nothing passes it and nothing is lost."""
    n = _lossy_f6(0.98)
    n.links.loc["import", "p_max_pu"] = 0.0
    n.generators.loc["pv", "p_nom"] = 5.0
    n.generators_t.p_max_pu["pv"] = 1.0
    n, cfg = _solve(n, _f6_com(), voll=1000.0)
    case = _case(n, cfg, _fin(cod_by_asset={"pv": COD}), lost_load={"lost_load_t": pd.DataFrame()})
    assert _flag_num(case.flags, "counterfactual_shed_at_voll:") == pytest.approx(26 * 365, abs=0.01)
    assert not any(f.startswith("counterfactual_includes_losses") for f in case.flags)


def test_the_shed_goes_on_to_the_next_load_and_follows_the_hour():
    from services.results.finance_case import _shed_most_lossy_first

    load = np.array([[6.0, 6.0], [5.0, 5.0]])
    eff = np.array([[0.9, 1.0], [1.0, 0.5]])
    # Hour 1: all 6 MW (6.667 metered), then 1 MW more. Hour 2: the other load is the lossy one.
    assert _shed_most_lossy_first(load, eff, np.array([6.0 / 0.9 + 1.0, 2.0])) == pytest.approx([7.0, 1.0])


def _owner_builds(n, efficiency):
    n.links.loc["poc_site", ["efficiency", "overnight_cost", "discount_rate", "lifetime"]] = [
        efficiency, 1_000.0, 0.07, 25.0]
    vf = copy.deepcopy(F6_VF)
    vf["asset_owners"].append({"asset_id": "poc_site", "component": "Link", "owner": "site"})
    return _f6_com(vf=vf), _fin(cod_by_asset={"pv": COD, "poc_site": COD})


@pytest.mark.live_solve
def test_the_losses_of_a_link_the_owner_builds_are_not_charged_to_the_site_without_it(reset_backend):
    """Its only way in is the owner's own link: refused in its own words. Loss-free it stays as it was, and a second
    way that is not the owner's is the one that counts."""
    n = _lossy_f6()
    com, fin = _owner_builds(n, 0.98)
    n, cfg = _solve(n, com)
    err = _refused(n, cfg, fin)
    assert err.code == "counterfactual_not_established:lossy_poc"
    assert "link of the owner" in str(err) and "stands today" in str(err)

    n = _lossy_f6()
    com, fin = _owner_builds(n, 1.0)
    n, cfg = _solve(n, com)
    case = _case(n, cfg, fin)
    assert _lines(case.counterfactual[0])["asset:opex:Generator:grid_supply"].amount == pytest.approx(
        -50.0 * 26 * 365, abs=0.01)
    assert not any(f.startswith("counterfactual_includes_losses") for f in case.flags)

    n = _lossy_f6()
    com, fin = _owner_builds(n, 0.98)
    n.add("Link", "old", bus0="poc", bus1="site", p_nom=5.0, efficiency=0.9)
    n, cfg = _solve(n, com)
    assert _lines(_case(n, cfg, fin).counterfactual[0])["asset:opex:Generator:grid_supply"].amount == \
        pytest.approx(-50.0 * 26 * 365 / 0.9, abs=0.01)


@pytest.mark.live_solve
def test_line_losses_the_solve_counts_are_named(reset_backend):
    n = _lossy_f6()
    n.remove("Link", "poc_site")
    n.add("Line", "cable", bus0="poc", bus1="site", x=0.1, r=0.01, s_nom=10.0)
    n, cfg = _solve(n, _f6_com())
    fin = _fin(cod_by_asset={"pv": COD})
    assert "counterfactual_without_line_losses" not in _case(n, cfg, fin).flags
    counted = dataclasses.replace(cfg, transmission_losses=True)
    assert "counterfactual_without_line_losses" in _case(n, counted, fin).flags
    # The security-constrained solve counts no line losses, whatever the setting says.
    secured = dataclasses.replace(counted, sclopf=True)
    assert "counterfactual_without_line_losses" not in _case(n, secured, fin).flags


def test_a_stored_case_of_a_site_with_losses_reads_out_of_date():
    """Its comparison site was refused or bought no losses. A heat pump's own efficiency is no loss on the way."""
    from services.results.finance_case import network_rules

    n = _lossy_f6()
    n.add("Bus", "heat", carrier="heat")
    n.add("Link", "pump", bus0="site", bus1="heat", p_nom=5.0, efficiency=3.0)
    assert "losses_on_the_way" not in network_rules(n, _f6_com())
    hour = np.asarray(n.snapshots.hour)
    for lossy in (_lossy_f6(0.98), _lossy_f6(1.0, 0.98), _lossy_f6(by_hour=np.where(hour < 1, 0.9, 1.0))):
        assert network_rules(lossy, _f6_com())["losses_on_the_way"] == 1
        assert "losses_on_the_way" not in network_rules(lossy, {"poc_link": "import"})
    lossy.links.loc["poc_site", "active"] = False
    assert "losses_on_the_way" not in network_rules(lossy, _f6_com())


def _two_cables(n):
    n.add("Link", "import2", bus0="grid", bus1="poc", p_nom=5.0, efficiency=0.9, eh_role="grid_import")


def _two_ways(n):
    n.links.loc["poc_site", "efficiency"] = 0.99
    n.add("Link", "second", bus0="poc", bus1="site", p_nom=1.0, efficiency=0.98)


def _both_directions(n):
    n.links.loc["poc_site", ["efficiency", "p_min_pu"]] = [0.99, -1.0]


@pytest.mark.live_solve
@pytest.mark.parametrize("change", [_two_cables, _two_ways, _both_directions])
def test_losses_that_depend_on_the_flow_refuse_the_case(reset_backend, change):
    """Which way the power takes is not known without a solve of that site."""
    n = _lossy_f6()
    change(n)
    com = _f6_com()
    if "import2" in n.links.index:
        com.update(group_contract="hub", group_members=["import", "import2"], group_cap_mw=60.0)
    n, cfg = _solve(n, com)
    assert _refused(n, cfg, _fin(cod_by_asset={"pv": COD})).code == "counterfactual_not_established:lossy_poc"


def test_a_load_behind_two_ways_of_other_losses_is_refused_too():
    """The two ways meet one bus before the load: what arrives there is as unknown as at the bus itself. Behind a
    loss-free way of its own it is known again."""
    from services.commercial import lp_bindings as lp
    from services.results.finance_case import FinanceRefused, _efficiency_from_meter

    n = _lossy_f6()
    for b in ("m", "hall"):
        n.add("Bus", b, carrier="AC")
    n.add("Link", ["w1", "w2"], bus0="site", bus1="m", p_nom=5.0, efficiency=[0.9, 0.8])
    n.add("Link", "feeder", bus0="m", bus1="hall", p_nom=5.0, efficiency=1.0)
    parsed, load = lp._parse(_f6_com()), {"hall": np.ones(len(n.snapshots))}
    with pytest.raises(FinanceRefused, match="“hall” depends on the way"):
        _efficiency_from_meter(n, parsed, set(), load)
    n.add("Link", "clean", bus0="site", bus1="hall", p_nom=5.0, efficiency=1.0)
    assert _efficiency_from_meter(n, parsed, set(), load) == {}


def _arrives(n, *owned, load=1.5):
    """What arrives at the F6 site per MW the meter bills, without the `owned` parts: one number, or per hour."""
    from services.commercial import lp_bindings as lp
    from services.results.finance_case import _efficiency_from_meter

    com = _f6_com()
    if "import2" in n.links.index:
        com.update(group_contract="hub", group_members=["import", "import2"], group_cap_mw=60.0)
    got = _efficiency_from_meter(n, lp._parse(com), set(owned), {"site": np.full(len(n.snapshots), load)})
    eff = got.get("site", np.ones(1))
    return float(eff[0]) if np.ptp(eff) == 0.0 else eff


@pytest.mark.parametrize("comp", ["Line", "Transformer"])
def test_a_line_the_owner_builds_takes_no_losses_off_the_site_without_it(comp):
    n = _lossy_f6(1.0, 0.9)
    if comp == "Transformer":
        n.buses.loc["poc", "v_nom"] = 110.0
    n.add(comp, "new", bus0="poc", bus1="site", x=0.1, s_nom=10.0)
    assert _arrives(n) == 1.0
    assert _arrives(n, (comp, "new")) == pytest.approx(0.9)
    # The only way in, and it loses nothing: the figure stays as it was.
    n.remove("Link", "poc_site")
    assert _arrives(n, (comp, "new")) == 1.0


def test_an_import_link_the_owner_builds_is_no_way_of_the_site_without_it():
    from services.results.finance_case import FinanceRefused

    n = _lossy_f6()
    n.add("Link", "import2", bus0="grid", bus1="poc", p_nom=5.0, efficiency=0.95, eh_role="grid_import")
    mine = ("Link", "import2")
    with pytest.raises(FinanceRefused, match="import links lose different shares"):
        _arrives(n, mine)                               # uncosted: it is the connection the site has
    n.links.loc["import2", "overnight_cost"] = 1_000.0
    assert _arrives(n, mine) == 1.0

    n = _lossy_f6(0.98)
    assert _arrives(n, ("Link", "import")) == pytest.approx(0.98)
    n.links.loc["import", "overnight_cost"] = 1_000.0
    with pytest.raises(FinanceRefused, match="only an import link the owner builds"):
        _arrives(n, ("Link", "import"))
    n.links.loc["import", "efficiency"] = 1.0
    assert _arrives(n, ("Link", "import")) == 1.0


def test_an_import_link_that_delivers_nothing_is_refused():
    from services.results.finance_case import FinanceRefused

    with pytest.raises(FinanceRefused, match="import links lose different shares"):
        _arrives(_lossy_f6(0.0))


@pytest.mark.parametrize("link", ["import", "poc_site"])
def test_a_link_that_delivers_without_limit_is_no_way_without_cost(link):
    from services.results.finance_case import FinanceRefused

    n = _lossy_f6()
    n.links.loc[link, "efficiency"] = np.inf
    with pytest.raises(FinanceRefused) as err:
        _arrives(n)
    assert err.value.code == "counterfactual_not_established:lossy_poc"


def test_a_second_output_without_a_figure_is_none():
    """A `bus2` column without `efficiency2`, and one whose name only looks like a port."""
    from services.results.finance_case import _further_outputs

    n = _lossy_f6()
    n.links["bus2"], n.links["bus\u00b2"] = "site", "site"
    n.links = n.links.drop(columns="efficiency2", errors="ignore")
    assert _further_outputs(n, "poc_site") == []
    n.links_t["efficiency2"] = pd.DataFrame({"poc_site": 0.5}, index=n.snapshots)
    assert _further_outputs(n, "poc_site") == ["site"]


def _row_of_buses(count, second_way):
    """The F6 site with `count` buses in a row behind it; `second_way`: each also feeds the next but one."""
    n = _lossy_f6()
    n.set_snapshots(n.snapshots[:24])
    row = [f"r{i}" for i in range(count)]
    n.add("Bus", row, carrier="AC")
    n.add("Link", "first", bus0="site", bus1="r0", p_nom=5.0, efficiency=0.99)
    n.add(
        "Link",
        [f"a{i}" for i in range(count - 1)],
        bus0=row[:-1],
        bus1=row[1:],
        p_nom=5.0,
        efficiency=0.99,
    )
    if second_way:
        n.add(
            "Link",
            [f"b{i}" for i in range(count - 2)],
            bus0=row[:-2],
            bus1=row[2:],
            p_nom=5.0,
            efficiency=0.97,
        )
    return n


@pytest.mark.parametrize("second_way", [False, True])
def test_a_large_site_with_losses_answers_in_seconds(second_way):
    """The case is built under the network lock: 1,600 buses with two ways each took two minutes."""
    from services.commercial import lp_bindings as lp
    from services.results import finance_case as fc

    n, last = _row_of_buses(1_600, second_way), "r1599"
    started = time.process_time()
    args = n, lp._parse(_f6_com()), set(), {last: np.ones(24)}
    if second_way:
        with pytest.raises(
            fc.FinanceRefused, match=f"“{last}” depends on the way"
        ) as err:
            fc._efficiency_from_meter(*args)
        assert err.value.code == "counterfactual_not_established:lossy_poc"
    else:
        assert fc._efficiency_from_meter(*args)[last] == pytest.approx(0.99**1_600)
    assert time.process_time() - started < 20.0


def test_past_the_limit_a_second_way_of_other_losses_is_unknown_unsearched(monkeypatch):
    """The feed back from the hall to the site is no way of its own, which only the search can tell."""
    from services.results import finance_case as fc

    n = _lossy_f6(1.0, 0.98)
    n.add("Bus", "hall", carrier="AC")
    n.add(
        "Link",
        ["out", "back"],
        bus0=["site", "hall"],
        bus1=["hall", "site"],
        p_nom=5.0,
        efficiency=0.9,
    )
    assert _arrives(n) == pytest.approx(0.98)
    monkeypatch.setattr(fc, "_MAX_WAY_SEARCHES", 0)
    with pytest.raises(fc.FinanceRefused, match="“site” depends on the way"):
        _arrives(n)


def test_a_link_that_runs_both_ways_is_a_way_only_without_losses():
    from services.results.finance_case import FinanceRefused

    n = _lossy_f6(0.98)
    n.links.loc["poc_site", "p_min_pu"] = -1.0
    assert _arrives(n) == pytest.approx(0.98)
    n.links.loc["poc_site", "efficiency"] = 0.9
    with pytest.raises(FinanceRefused, match="depends on the way the power takes"):
        _arrives(n)
    # Beside a way with a fixed loss, whichever the search finds first.
    n.add("Link", "second", bus0="poc", bus1="site", p_nom=5.0, efficiency=0.9)
    with pytest.raises(FinanceRefused, match="depends on the way the power takes"):
        _arrives(n)


def test_a_connection_without_size_brings_nothing_so_nothing_is_lost():
    n = _lossy_f6(0.98, 0.9)
    n.links.loc["import", "p_nom"] = 0.0
    assert _arrives(n) == 1.0                           # the whole load is shed


def test_a_way_counts_in_the_periods_it_is_in_service():
    """A loss-free link from 2040 on takes no losses off 2030; one that retires brings them back."""
    n = _network(multi=True)
    n.links["p_nom_extendable"] = False
    n.links.loc["poc_site", ["efficiency", "p_min_pu"]] = [0.9, 0.0]
    n.add("Link", "later", bus0="poc", bus1="site", p_nom=99.0, build_year=2040, lifetime=30.0)
    first = n.snapshots.get_level_values(0) == 2030
    assert _arrives(n) == pytest.approx(np.where(first, 0.9, 1.0))
    n.links.loc["later", ["build_year", "lifetime"]] = [2030, 10.0]
    assert _arrives(n) == pytest.approx(np.where(first, 1.0, 0.9))


def test_a_way_counts_with_the_size_it_has():
    """A candidate that is not built leads nowhere; a loss-free one too narrow for the load leaves the split open."""
    from services.results.finance_case import FinanceRefused

    n = _lossy_f6(1.0, 0.9)
    n.add("Link", "second", bus0="poc", bus1="site", p_nom_extendable=True, efficiency=1.0)
    assert _arrives(n) == pytest.approx(0.9)
    n.links.loc["second", "efficiency"] = 0.95
    assert _arrives(n) == pytest.approx(0.9)
    n.links.loc["second", ["efficiency", "p_nom_opt"]] = [1.0, 0.1]
    with pytest.raises(FinanceRefused, match="“site” depends on the way"):
        _arrives(n)
    n.links.loc["second", "p_nom_opt"] = 1.5
    assert _arrives(n) == 1.0
    # Two side by side carry it together; alone, the narrow one is the only way and keeps its figure.
    n.links.loc["second", "p_nom_opt"] = 0.8
    n.add("Link", "third", bus0="poc", bus1="site", p_nom=0.7)
    assert _arrives(n) == 1.0
    n.remove("Link", ["poc_site", "third"])
    assert _arrives(n) == 1.0


def test_a_line_counts_with_the_share_of_its_size_it_may_carry():
    from services.results.finance_case import FinanceRefused

    n = _lossy_f6(1.0, 0.9)
    n.add("Line", "beside", bus0="poc", bus1="site", x=0.1, s_nom=2.0)
    assert _arrives(n) == 1.0
    n.lines.loc["beside", "s_max_pu"] = 0.5             # 1 MW, less than the load
    with pytest.raises(FinanceRefused, match="“site” depends on the way"):
        _arrives(n)


def test_a_link_counts_with_the_share_of_its_size_it_may_carry():
    from services.results.finance_case import FinanceRefused

    n = _lossy_f6(1.0, 0.9)
    n.add("Link", "second", bus0="poc", bus1="site", p_nom=2.0)
    assert _arrives(n) == 1.0
    n.links.loc["second", "p_max_pu"] = 0.5             # 1 MW, less than the load
    with pytest.raises(FinanceRefused, match="“site” depends on the way"):
        _arrives(n)


def test_a_link_that_runs_both_ways_counts_backwards_with_what_it_may_carry_that_way():
    from services.results.finance_case import FinanceRefused

    n = _lossy_f6(1.0, 0.9)
    n.add("Link", "second", bus0="site", bus1="poc", p_nom=2.0, p_min_pu=-1.0)
    assert _arrives(n) == 1.0
    n.links.loc["second", "p_min_pu"] = -0.5            # 1 MW towards the site, less than the load
    with pytest.raises(FinanceRefused, match="“site” depends on the way"):
        _arrives(n)


def test_a_battery_behind_a_charging_and_a_discharging_link_is_no_second_way():
    n = _lossy_f6(1.0, 0.98)
    n.add("Bus", "cells", carrier="AC")
    n.add("Link", ["charge", "discharge"], bus0=["site", "cells"], bus1=["cells", "site"], p_nom=5.0, efficiency=0.95)
    assert _arrives(n) == pytest.approx(0.98)


def test_a_load_further_behind_a_lossy_link_that_runs_both_ways_is_refused():
    from services.commercial import lp_bindings as lp
    from services.results.finance_case import FinanceRefused, _efficiency_from_meter

    n = _lossy_f6(1.0, 0.98)
    n.links.loc["poc_site", "p_min_pu"] = -1.0
    n.add("Bus", "hall", carrier="AC")
    n.add("Link", "feeder", bus0="site", bus1="hall", p_nom=5.0, efficiency=0.9)
    with pytest.raises(FinanceRefused, match="“hall” depends on the way"):
        _efficiency_from_meter(n, lp._parse(_f6_com()), set(), {"hall": np.ones(len(n.snapshots))})


def test_a_load_that_only_a_conversion_or_a_dead_link_reaches_is_refused():
    from services.results.finance_case import FinanceRefused

    n = _lossy_f6(1.0, 0.0)
    with pytest.raises(FinanceRefused, match="“site” depends on the way"):
        _arrives(n)
    n = _lossy_f6()
    n.add("Bus", "tank", carrier="hydrogen")
    n.remove("Link", "poc_site")
    n.add("Link", "electrolyser", bus0="poc", bus1="tank", p_nom=5.0, efficiency=0.7)
    n.add("Link", "fuel_cell", bus0="tank", bus1="site", p_nom=5.0, efficiency=0.5)
    with pytest.raises(FinanceRefused, match="“site” depends on the way"):
        _arrives(n)


def test_the_owners_part_without_losses_counts_where_nothing_else_leads():
    n = _lossy_f6()
    n.add("Bus", "mid", carrier="AC")
    n.add("Link", "old", bus0="poc", bus1="mid", p_nom=5.0, efficiency=0.9)
    n.links.loc["poc_site", "bus0"] = "mid"
    assert _arrives(n, ("Link", "poc_site")) == pytest.approx(0.9)


def test_a_load_on_a_further_output_of_a_link_is_refused():
    """How much import that output takes depends on what the first one delivers."""
    from services.results.finance_case import FinanceRefused, network_rules

    n = _lossy_f6()
    n.add("Bus", "mid", carrier="heat")
    n.remove("Link", "poc_site")
    n.add("Link", "unit", bus0="poc", bus1="mid", bus2="site", p_nom=5.0, efficiency=0.5, efficiency2=0.4)
    with pytest.raises(FinanceRefused, match="“site” depends on the way"):
        _arrives(n)
    assert network_rules(n, _f6_com())["losses_on_the_way"] == 1
    n.links.loc["unit", "efficiency2"] = -0.4           # an input: it leads nowhere
    assert _arrives(n) == 1.0
    assert "losses_on_the_way" not in network_rules(n, _f6_com())


@pytest.mark.live_solve
def test_two_ways_with_the_same_losses_are_one(reset_backend):
    n = _lossy_f6(1.0, 0.98)
    n.add("Link", "second", bus0="poc", bus1="site", p_nom=1.0, efficiency=0.98)
    (cf,) = _f6_case(n).counterfactual
    assert _lines(cf)["asset:opex:Generator:grid_supply"].amount == pytest.approx(
        -50.0 * 26 * 365 / 0.98, abs=0.01)


# ── multi-period, staged builds ─────────────────────────────────────────────


@pytest.mark.live_solve
def test_multi_period_templates_and_a_staged_build(reset_backend):
    n, cfg = _solve(_network(multi=True), _commercial(OWNED), multi=True)
    case = _case(n, cfg, _fin(annualise=True))
    assert [(t.first_year, t.money_year) for t in case.templates] == [(2030, 2030), (2040, 2040)]
    assert case.base_year == 2030
    keys = [set(_lines(t)) for t in case.templates]
    assert "contract:ppa1:ppa_energy" in keys[0] and keys[0] == keys[1]     # stable keys
    # Money years (review B4): contracts in the period year (P2 indexes them
    # to it), every other line in the base year (P2 does not escalate them).
    for t in case.templates:
        for ln in t.lines:
            assert ln.money_year == (None if ln.source == "contract" else 2030), ln.key
    from services.finance.cashflow import build_operating
    from services.finance.timeline import build_timeline

    op = build_operating(case, build_timeline(case))
    tl = op.tl
    standing = op.lines["bill:standing"]                 # the same fixed charge each period
    assert standing[tl.index(2040)] / standing[tl.index(2039)] == pytest.approx(1.02)
    f = 8760.0 / 168.0
    for t in case.templates:
        p = n.generators_t.p.loc[t.first_year, "pv"].to_numpy(float)
        assert t.energy_mwh["pv"] == pytest.approx(0.25 * p.sum() * f)      # one year, not ×10
    # A built asset whose build_year is after the first period is a stage
    # (P5c): typed at the case COD it is refused by rule P5-a (its first active
    # period is 2040); it was `staged_build_not_supported` before staged builds.
    n.generators.loc["pv", "build_year"] = 2040
    got = _refused(n, cfg, _fin(annualise=True))
    assert got.code == "staged_cod_not_active_period:pv"
    assert "2030" in str(got) and "2040" in str(got)


@pytest.mark.live_solve
def test_a_vintage_bound_build_in_a_later_period_is_refused(reset_backend):
    """P5a, H1. Vintage bounds fold their build-year clones back into the
    parent row (`vintage_service`), so the parent's `build_year` alone hides
    a capacity built in a later period, and the case would buy it all at the
    first COD. The persisted breakdown is read: any capacity built after the
    first period refuses; a later vintage that built nothing does not."""
    n, cfg = _solve(_network(multi=True), _commercial(OWNED), multi=True)
    total = float(n.generators.at["pv", "p_nom_opt"])
    n.meta["vintage_results"] = {"Generator": {"pv": {
        "initial_capacity": 0.0, "capacity_field": "p_nom",
        "periods": [{"build_year": 2030, "lifetime": 25, "p_nom_opt": total - 0.5},
                    {"build_year": 2040, "lifetime": 25, "p_nom_opt": 0.5}]}}}
    refused = _refused(n, cfg, _fin(annualise=True))
    assert refused.code == "staged_build_vintage_bounds_not_supported"
    assert "pv" in str(refused) and "2040" in str(refused)

    n.meta["vintage_results"]["Generator"]["pv"]["periods"] = [
        {"build_year": 2030, "lifetime": 25, "p_nom_opt": total},
        {"build_year": 2040, "lifetime": 25, "p_nom_opt": 0.0}]
    _case(n, cfg, _fin(annualise=True))                  # nothing staged: no refusal

    # One build year whose capacity stays active in both periods is not a
    # staged build (the false positive to guard against).
    n.meta["vintage_results"]["Generator"]["pv"]["periods"] = [
        {"build_year": 2030, "lifetime": 25, "p_nom_opt": total}]
    _case(n, cfg, _fin(annualise=True))

    # A single entry whose only build year is later still has capacity built
    # after the first: refused (the broader H1 rule, gatekeeper #250 nit).
    n.meta["vintage_results"]["Generator"]["pv"]["periods"] = [
        {"build_year": 2040, "lifetime": 25, "p_nom_opt": 5.0}]
    refused = _refused(n, cfg, _fin(annualise=True))
    assert refused.code == "staged_build_vintage_bounds_not_supported"
    assert "2040" in str(refused)


def test_the_counterfactual_load_follows_the_solves_load_scalers():
    """P5a, H2. `load_scalers` scale the demand for the solve only and the
    network's `p_set` is restored after it, so the counterfactual must read
    the demand as the LP saw it, or a ramped period's bill-without-assets is
    computed on the unramped load."""
    import pypsa
    from types import SimpleNamespace

    from services.results.finance_case import _served_load

    n = pypsa.Network()
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], [0, 1]]))
    n.investment_periods = [2030, 2040]
    n.add("Bus", "site")
    n.add("Load", "it", bus="site", carrier="electricity",
          p_set=pd.Series(10.0, index=n.snapshots))
    cfg = SimpleNamespace(multi_investment_periods=True, load_scalers={"2040": 1.5},
                          load_scalers_by_carrier={}, voll=0.0, dsr_price_eur_per_mwh=0.0,
                          dsr_share_of_load=0.0, dsr_buses=None)
    served, shed, reasons = _served_load(n, cfg, ["it"], None)
    assert served.tolist() == [10.0, 10.0, 15.0, 15.0]
    assert shed.tolist() == [0.0] * 4 and reasons == []
    assert n.loads_t.p_set["it"].tolist() == [10.0] * 4          # the network is not touched

    # Served = the scaled demand − the shed the (scaled) solve reported.
    ll = pd.DataFrame({"it": [0.0, 1.0, 0.0, 4.0]}, index=n.snapshots)
    served, shed, reasons = _served_load(n, cfg, ["it"], {"lost_load_t": ll})
    assert served.tolist() == [10.0, 9.0, 15.0, 11.0]
    assert shed.tolist() == [0.0, 1.0, 0.0, 4.0] and reasons == []

    cfg.load_scalers = {}
    served, _shed, _r = _served_load(n, cfg, ["it"], None)
    assert served.tolist() == [10.0] * 4


# ── owners, contracts, overnight costs, dates ───────────────────────────────


@pytest.mark.live_solve
def test_owners_contract_lines_and_overnight_costs(reset_backend):
    vf = {**copy.deepcopy(VF), "export_revenue_to": "asset_owner",
          "participants": [{"id": "site", "name": "Site", "role": "offtaker"},
                           {"id": "developer", "name": "Dev", "role": "developer"}],
          "asset_owners": [{"asset_id": "pv", "component": "Generator", "owner": "developer"},
                           {"asset_id": "bess", "component": "StorageUnit", "owner": "site"}]}
    ppa = {**PPA, "seller": "developer", "changes_dispatch": False, "indexation_pct_per_year": 2.0,
           "base_year": 2028}
    n, cfg = _solve(_edge7(), _commercial(vf, contracts=[ppa, LEASE]))
    fin = _fin(annualise=True)
    assert _refused(n, cfg, fin).code == "owner_ambiguous"
    assert _refused(n, cfg, fin, owner="nobody").code == "owner_has_no_assets"

    # The developer: its PPA and export parts degrade with its PV; no bill, so
    # no counterfactual (incremental = its total).
    dev = _case(n, cfg, _fin(annualise=True, cod_by_asset={"pv": COD}), owner=" Developer")
    assert dev.owner == "developer" and dev.counterfactual == ()
    (t,) = dev.templates
    lines = _lines(t)
    ln = lines["contract:ppa1:ppa_energy"]
    assert (ln.esc_class, ln.indexation, ln.tenor_years, ln.contract_id) == \
        (CONTRACT_CLASS, 0.02, 10, "ppa1")
    assert ln.price == pytest.approx(20.0 * 1.02 ** 2) and ln.changes_dispatch is False
    assert ln.degrades_with == "pv" and ln.amount > 0
    assert ln.sale is True and not lines["export_price:export_price:pv"].sale
    assert lines["export_price:export_price:pv"].degrades_with == "pv"
    assert [a.name for a in dev.assets] == ["pv"]
    assert dev.assets[0].overnight_cost is None           # capital_cost only: never back-calculated

    # The site: its lease (no indexation field → None, the engine's `ppa`);
    # the developer's PV is site generation it does not own → the
    # counterfactual is not established (a None line, flagged).
    n.storage_units.loc["bess", "overnight_cost"] = 900_000.0       # typed
    site = _case(n, cfg, _fin(annualise=True, cod_by_asset={"bess": COD}), owner="site")
    (t,), (cf,) = site.templates, site.counterfactual
    lease = _lines(t)["contract:lease1:lease_payment"]
    assert (lease.indexation, lease.tenor_years, lease.amount < 0) == (None, 10, True)
    # The same PPA, bought: the site's cost, never a sale (E5-01).
    bought = _lines(t)["contract:ppa1:ppa_energy"]
    assert bought.amount < 0 and not bought.sale and not lease.sale
    assert "contract:lease1:lease_payment" not in _lines(cf)       # on the owner's asset
    assert _lines(cf)["contract:ppa1:ppa_energy"].amount == _lines(t)["contract:ppa1:ppa_energy"].amount
    assert "counterfactual_keeps_contract:ppa1" in site.flags
    assert "counterfactual_not_established:non_owner_site_assets" in site.flags
    assert _lines(cf)["counterfactual:non_owner_site_assets"].amount is None
    assert site.assets[0].overnight_cost == pytest.approx(900_000.0 * 10.0)
    assert set(t.energy_mwh) == set()                          # storage never generates here

    # Dates and configuration refusals.
    assert _refused(n, cfg, _fin(annualise=True, cod_by_asset={}), owner="site").code == \
        "cod_missing"
    bare = dataclasses.replace(cfg, commercial={**cfg.commercial, "value_flows": None})
    assert _refused(n, bare, fin).code == "value_flows_not_configured"
    unowned = dataclasses.replace(cfg, commercial={
        **cfg.commercial, "value_flows": {**vf, "asset_owners": []}})
    assert _refused(n, unowned, fin).code == "owner_has_no_assets"


# ── WP4.6a review round 1 ───────────────────────────────────────────────────


def _f6_com(items=None, vf=None):
    return {"poc_link": "import", "value_flows": vf or F6_VF,
            "import_tariff": {"id": "t", "name": "t", "jurisdiction": "US",
                              "valid_from": "2029-01-01", "items": items or [TOU, DEMAND]}}


def _layer():
    from services.finance.tax import DepreciationClass, TaxLayer, sl_half_year

    return (TaxLayer(name="corp", rate=0.25,
                     depreciation=(DepreciationClass("all", 1.0, sl_half_year(10)),)),)


@pytest.mark.live_solve
@pytest.mark.parametrize("site", ["heat_pump", "boiler", "owner_heat_pump"])
def test_b2_site_conversion_load_and_non_owner_asset_costs(reset_backend, site):
    """Review B2. (a) A non-owner heat pump on the F6 site (site → heat,
    efficiency 3, a 3 MW heat load: 1 MWe always) is load that exists without
    the PV: the served load includes its electric draw (stated, disclosed).
    By hand, per day: actual import 6·2 (night) + 14·2 + 4·0.5 (midday, the
    2 MW PV under a 2.5 MW load), counterfactual 6·2 + 14·2 + 4·2.5: energy
    4·2·180 = 1,440, commodity 50·8 = 400; demand 2.5 vs 2.0 MW: 500 kW·9·12 =
    54,000 a year → incremental 1,440·365 + 54,000 + 400·365 = 725,600.
    (b) A non-owner gas boiler with its own gas supply: its cost line exists
    without the investment, so it is copied into the counterfactual and the
    incremental is F6's 557,700. (c) An OWNER heat pump serving a heat load:
    the site without it has no stated heat source — not established."""
    n = _f6_network()
    vf, cod = F6_VF, {"pv": COD}
    if site in ("heat_pump", "owner_heat_pump"):
        n.add("Bus", "heat", carrier="heat")
        n.add("Link", "hp", bus0="site", bus1="heat", p_nom=5.0, efficiency=3.0)
        n.add("Load", "heat_load", bus="heat", p_set=3.0)
        if site == "owner_heat_pump":
            vf = {**copy.deepcopy(F6_VF), "asset_owners": [
                {"asset_id": "pv", "component": "Generator", "owner": "site"},
                {"asset_id": "hp", "component": "Link", "owner": "site"}]}
            cod = {"pv": COD, "hp": COD}
    else:
        n.add("Bus", "gas", carrier="gas")
        n.add("Bus", "heat", carrier="heat")
        n.add("Generator", "gas_supply", bus="gas", carrier="gas", p_nom=10.0,
              marginal_cost=20.0)
        n.add("Link", "boiler", bus0="gas", bus1="heat", p_nom=5.0, efficiency=0.9)
        n.add("Load", "heat_load", bus="heat", p_set=0.9)
    n, cfg = _solve(n, _f6_com(vf=vf))
    case = _case(n, cfg, _fin(cod_by_asset=cod))
    (t,), (cf,) = case.templates, case.counterfactual
    if site == "owner_heat_pump":
        assert "counterfactual_not_established:owner_conversion_load" in case.flags
        assert _lines(cf)["counterfactual:owner_conversion_load"].amount is None
        # S is unknown with it: the C5 pair carries no number (WP4.6a review
        # round 2 — S·g was −1,080,400, "raising" the owner's cash as pv degrades).
        assert _lines(t)["bill_degradation:pv"].amount is None
        assert _lines(t)["bill_degradation_base:pv"].amount is None
        assert not any(f.startswith("degradation_bill_value_negative") for f in case.flags)
        return
    act, cfl = _lines(t), _lines(cf)
    if site == "heat_pump":
        assert _flag_num(case.flags, "counterfactual_includes_conversion_load:") == \
            pytest.approx(8_760.0, abs=0.01)
        assert cfl["bill:demand"].amount == pytest.approx(-2_500 * 9.0 * 12, abs=0.01)
        assert _net(t) - _net(cf) == pytest.approx(725_600.0, abs=0.01)
        # S (energy-volume items + commodity) = 1,440·365 + 400·365.
        assert act["bill_degradation:pv"].amount == pytest.approx(1_840.0 * 365, abs=0.01)
    else:
        gas = [k for k in act if k.startswith("asset:") and k.endswith(":gas_supply")]
        assert gas and all(cfl[k] == act[k] for k in gas)
        assert sum(act[k].amount for k in gas) == pytest.approx(-20.0 * 8_760, abs=0.01)
        assert _net(t) - _net(cf) == pytest.approx(557_700.0, abs=0.01)
    assert not any(f.startswith("counterfactual_not_established") for f in case.flags)


@pytest.mark.live_solve
def test_b3_a_blocking_p3_input_flag_makes_the_operating_cash_unknown(reset_backend):
    """Review B3: the demand rate changed after the solve → P3's
    `config_changed_since_solve` (blocking: the money is unknown) → a None
    template line per period and the flag in the case; the ledger's flags too."""
    from services.finance.engine import run_case

    n, cfg = _solve(_f6_network(), _f6_com())
    d2 = copy.deepcopy(DEMAND)
    d2["periods"][0]["rate"] = 30.0
    cfg2 = dataclasses.replace(cfg, commercial=_f6_com(items=[TOU, d2]))
    case = _case(n, cfg2, _fin(cod_by_asset={"pv": COD}))
    assert "config_changed_since_solve" in case.flags
    assert "input_not_established:config_changed_since_solve" in case.flags
    (t,) = case.templates
    assert _lines(t)["ledger_input_not_established:config_changed_since_solve"].amount is None
    r = run_case(case, layers=_layer())
    assert r.op.status["operating"] == "not_established"
    assert r.metrics["equity_post_tax_irr"] is None
    assert r.metrics["lcoe_nominal_per_mwh"] is None


def test_b6_a_ledger_line_with_an_unknown_party_is_none_never_dropped():
    from types import SimpleNamespace as NS

    from services.commercial import participants as P
    from services.results.finance_case import _owner_lines

    def line(cid, payer, payee, amount, idx):
        return P.ValueFlowLine(period="_", payer=payer, payee=payee,
                               value_stream="cfd_settlement", source="contract",
                               source_id=f"{cid}:{idx}", amount=amount, contract_id=cid)

    contracts = {
        "cfd1": NS(type="cfd", asset_ids=["pv"], generator_owner=None, counterparty="State"),
        "dr1": NS(type="dr", asset_ids=["bess"], counterparty="Aggregator"),
        "far": NS(type="cfd", asset_ids=["other_pv"], generator_owner=None,
                  counterparty="State"),
    }
    ledger = NS(periods={"_": [
        line("cfd1", "State", None, 12_345.0, 0),           # on the owner's PV, payee unknown
        line("dr1", "Aggregator", None, None, 1),           # on the owner's BESS, unknown amount
        line("far", "State", None, 99.0, 0),                # another party's asset: not ours
        line("cfd1", "State", "Neighbour", 7.0, 0),         # both parties known, neither owner
    ]})
    inputs = NS(settlement=[{"value_stream": "cfd_difference"}, {"value_stream": "dr_activation"}])
    flags: list[str] = []
    out = _owner_lines(ledger, inputs, "site", "_", flags, contracts=contracts,
                       owned_names={"pv", "bess"})
    assert set(out) == {"contract:cfd1:cfd_difference", "contract:dr1:dr_activation"}
    assert all(a.amount is None for a in out.values())
    assert {"ledger_party_unknown:contract:cfd1:cfd_difference",
            "ledger_party_unknown:contract:dr1:dr_activation"} <= set(flags)
    assert not any("far" in f for f in flags)


@pytest.mark.live_solve
def test_b7_s_counts_every_per_kwh_import_item_levies_included(reset_backend):
    """Review B7: F6 + a 0.02 $/kWh levy on import. The levy is billed per kWh
    on import, so the PV's energy avoids it: S = 503,700 + 20 $/MWh · 6 MWh ·
    365 = 547,500 (the stream `tax` no longer excludes it)."""
    n, cfg = _solve(_f6_network(), _f6_com(items=[TOU, DEMAND, LEVY]))
    case = _case(n, cfg, _fin(cod_by_asset={"pv": COD}))
    (t,), (cf,) = case.templates, case.counterfactual
    act, cfl = _lines(t), _lines(cf)
    assert act["bill:levy"].amount - cfl["bill:levy"].amount == pytest.approx(43_800.0, abs=0.01)
    assert act["bill_degradation:pv"].amount == pytest.approx(547_500.0, abs=0.01)
    assert _net(t) - _net(cf) == pytest.approx(557_700.0 + 43_800.0, abs=0.01)
    assert "degradation_bill_volume_items_only" in case.flags


def test_b7_the_s_items_and_a_negative_s_is_flagged():
    from types import SimpleNamespace as NS

    from services.results.finance_case import _c5_pair, _s_items

    items = [NS(id="e", kind="energy", unit="per_kwh", measured_on="import", direction="cost"),
             NS(id="levy", kind="tax_levy", unit="per_kwh", measured_on="import",
                direction="cost"),
             NS(id="cert", kind="certificate", unit="per_kwh", measured_on="net",
                direction="cost"),
             NS(id="feed", kind="energy", unit="per_kwh", measured_on="export",
                direction="revenue"),
             NS(id="d", kind="demand", unit="per_kw_month", measured_on="import",
                direction="cost"),
             NS(id="std", kind="fixed", unit="per_month", measured_on="import",
                direction="cost")]
    assert _s_items(NS(items=items)) == {"e", "levy", "cert"}
    assert _s_items(None) == set()
    flags: list[str] = []
    up, base = _c5_pair("pv", -10.0, 0.5, "_", 2030, flags)
    assert (up.amount, base.amount, up.degrades_with, up.money_year) == (-5.0, 5.0, "pv", 2030)
    assert "degradation_bill_value_negative:_" in flags


@pytest.mark.live_solve
def test_b8_degradation_links_never_an_undegraded_number(reset_backend):
    """Review B8: a single-asset `as_consumed_btm` PPA degrades with its
    asset; export with no split when the owner owns all site generation
    degrades by generation (one generator: all of it, stated); a per-MWh
    EaaS on several assets is a None line with `degradation_link_unknown`."""
    from tests.test_value_flow_reconciliation import _BTM, _VF_DEV

    # The developer sells the PV's consumed output to the site.
    n, cfg = _solve(_edge7(), _commercial(copy.deepcopy(_VF_DEV), contracts=[_BTM]))
    dev = _case(n, cfg, _fin(annualise=True, cod_by_asset={"pv": COD}), owner="developer")
    btm = _lines(dev.templates[0])["contract:btm:ppa_energy"]
    assert btm.degrades_with == "pv" and btm.amount is not None and btm.amount > 0
    assert "degradation_link_unknown:contract:btm:ppa_energy" not in dev.flags

    # The site owns the PV and the BESS; export revenue stays the site's (no
    # split): degraded by the PV's generation share (all of it).
    eaas = {"type": "eaas", "id": "e1", "provider": "om_contractor", "customer": "site",
            "fee_eur_per_mwh": 5.0, "tenor_years": 10, "asset_ids": ["pv", "bess"]}
    n, cfg = _solve(_edge7(), _commercial(OWNED, contracts=[eaas]))
    inputs, _vf, ledger, _ = _ledger(n, cfg)
    assert inputs.export_split is None
    case = _case(n, cfg, _fin(annualise=True))
    lines = _lines(case.templates[0])
    exp = lines["export_price:export_price:pv"]
    assert exp.degrades_with == "pv" and exp.amount > 0
    assert "export_price:export_price" not in lines
    assert "export_degrades_by_generation_share:export_price:export_price" in case.flags
    assert lines["bill:feed_in:pv"].degrades_with == "pv"
    e = lines["contract:e1:eaas_fee"]
    assert e.amount is None and "degradation_link_unknown:contract:e1:eaas_fee" in case.flags
    # With no degradation on its generator, the link does not matter: a number.
    zero = _case(n, cfg, _fin(annualise=True, degradation_by_asset={"pv": 0.0}))
    assert _lines(zero.templates[0])["contract:e1:eaas_fee"].amount is not None


@pytest.mark.live_solve
def test_b9_the_counterfactual_hash(reset_backend):
    from services.finance.engine import run_case
    from services.finance.report import _counterfactual_block

    n, cfg = _solve(_f6_network(), _f6_com())
    case = _case(n, cfg, _fin(cod_by_asset={"pv": COD}))
    h = case.counterfactual_hash
    # A site that loses nothing keeps the hash it had before losses were bought (DC-LOSSES-1).
    assert h == "0bb08d99faf17eee"
    assert _case(n, cfg, _fin(cod_by_asset={"pv": COD})).counterfactual_hash == h
    # Not the finance inputs: the tariff, the served load, the connection, the commodity.
    assert _case(n, cfg, _fin(cod_by_asset={"pv": COD}, wacc_nominal=0.08)) \
        .counterfactual_hash == h
    d2 = copy.deepcopy(DEMAND)
    d2["periods"][0]["rate"] = 30.0
    other = dataclasses.replace(cfg, commercial=_f6_com(items=[TOU, d2]))
    assert _case(n, other, _fin(cod_by_asset={"pv": COD})).counterfactual_hash != h
    block = _counterfactual_block(run_case(case, layers=_layer()), case)
    assert block["hash"] == h


def test_generation_with_no_solved_column_is_unknown_never_zero():
    import pypsa

    from services.results.finance_case import _generation

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "b")
    n.add("Generator", "pv", bus="b", p_nom=1.0)
    n.add("Generator", "ghost", bus="b", p_nom=1.0)
    p = pd.DataFrame({"pv": [0.5, -0.1, np.nan]}, index=n.snapshots)
    mask = np.ones(3, dtype=bool)
    got = _generation(n, lambda _n, _c, _a: p, ["pv", "ghost"], mask)
    assert got == {"pv": None, "ghost": None}
    p.loc[p.index[2], "pv"] = 1.0
    assert _generation(n, lambda _n, _c, _a: p, ["pv"], mask) == {"pv": pytest.approx(1.5)}


def test_a_financial_ppa_line_carries_its_price_and_owner_signed_volume(reset_backend):
    """IPP ticket 01: a financial PPA's template line is a difference line, (P − ref) × q, with
    `price` and `price_qty_mwh` (the settled, owner-signed MWh) for the two-leg escalation and
    solve_ppa; a physical PPA's line keeps no volume (its hash unchanged)."""
    vf = {**copy.deepcopy(VF), "export_revenue_to": "asset_owner",
          "participants": [{"id": "site", "name": "Site", "role": "offtaker"},
                           {"id": "developer", "name": "Dev", "role": "developer"}],
          "asset_owners": [{"asset_id": "pv", "component": "Generator", "owner": "developer"},
                           {"asset_id": "bess", "component": "StorageUnit", "owner": "site"}]}
    ppa = {**PPA, "seller": "developer", "changes_dispatch": False, "settlement": "financial",
           "share": 0.6, "reference_price": REF, "suspend_on_negative_price": False}
    from services.commercial import settlement_inputs as SI

    n, cfg = _solve(_edge7(), _commercial(vf, contracts=[ppa]))
    ref = n.links_t["ic_export_price"]["export"]                  # the export series as the ref
    SI.write_reference_series(n, {SI.contract_column("ppa1"): (ref.to_numpy(), REF)},
                              frame=SI.REF_PRICE_ATTR)
    dev = _case(n, cfg, _fin(annualise=True, cod_by_asset={"pv": COD}), owner="developer")
    ln = _lines(dev.templates[0])["contract:ppa1:ppa_energy"]
    assert ln.price == pytest.approx(PPA["price"]) and ln.price_qty_mwh > 0
    # The year loses money, and it is still the owner's sale (E5-01): never read from the sign.
    assert ln.amount < 0 and ln.sale is True
    assert ln.amount is not None
    # The reference leg per MWh is a generation-weighted average of the reference.
    per_mwh = (ln.price * ln.price_qty_mwh - ln.amount) / ln.price_qty_mwh
    assert ref.min() - 1e-9 <= per_mwh <= ref.max() + 1e-9
    # End to end: solve_ppa finds it as the case's single owner-sold PPA (no contract id).
    from models.finance import SolvePpa
    from services.finance.engine import solve_ppa

    n.generators.loc["pv", "overnight_cost"] = 500_000.0
    fin = _fin(annualise=True, cod_by_asset={"pv": COD},
               solve_ppa=SolvePpa(target_irr=0.08, target_year=10))
    out = solve_ppa(_case(n, cfg, fin, owner="developer"))
    assert out["solve_ppa_status"] not in (
        "solve_ppa_contract_not_found", "solve_ppa_not_owner_sold", "solve_ppa_not_linear",
        "solve_ppa_price_unknown", "solve_ppa_ambiguous_contract"), out
    phys = {**PPA, "seller": "developer", "changes_dispatch": False}
    n2, cfg2 = _solve(_edge7(), _commercial(vf, contracts=[phys]))
    ln2 = _lines(_case(n2, cfg2, _fin(annualise=True, cod_by_asset={"pv": COD}),
                       owner="developer").templates[0])["contract:ppa1:ppa_energy"]
    assert ln2.price_qty_mwh is None and ln2.price is not None


def test_a_difference_line_without_its_volume_is_disclosed(reset_backend, monkeypatch):
    """Gatekeeper (#461): a financial PPA or CfD line whose volume did not reach it (an
    allocation split, an unknown leg) escalates in one class, flagged on the case."""
    from services.commercial import settlement_inputs as SI
    from services.results import finance_case as FC

    vf = {**copy.deepcopy(VF), "export_revenue_to": "asset_owner",
          "participants": [{"id": "site", "name": "Site", "role": "offtaker"},
                           {"id": "developer", "name": "Dev", "role": "developer"}],
          "asset_owners": [{"asset_id": "pv", "component": "Generator", "owner": "developer"},
                           {"asset_id": "bess", "component": "StorageUnit", "owner": "site"}]}
    ppa = {**PPA, "seller": "developer", "changes_dispatch": False, "settlement": "financial",
           "reference_price": REF}
    n, cfg = _solve(_edge7(), _commercial(vf, contracts=[ppa]))
    ref = n.links_t["ic_export_price"]["export"]
    SI.write_reference_series(n, {SI.contract_column("ppa1"): (ref.to_numpy(), REF)},
                              frame=SI.REF_PRICE_ATTR)
    fin = _fin(annualise=True, cod_by_asset={"pv": COD})
    ok = _case(n, cfg, fin, owner="developer")
    assert not any(f.startswith("difference_line_single_class:") for f in ok.flags)
    monkeypatch.setattr(FC, "_settled_qty", lambda *a, **k: None)
    gap = _case(n, cfg, fin, owner="developer")
    assert "difference_line_single_class:contract:ppa1:ppa_energy" in gap.flags


# ── the market part of a contract grows with the market (engine check E5-08) ──

SOLD_BY_DEV = {**copy.deepcopy(VF), "export_revenue_to": "asset_owner",
               "participants": [{"id": "site", "name": "Site", "role": "offtaker"},
                                {"id": "developer", "name": "Dev", "role": "developer"}],
               "asset_owners": [{"asset_id": "pv", "component": "Generator", "owner": "developer"},
                                {"asset_id": "bess", "component": "StorageUnit", "owner": "site"}]}


def _market_contract(multi=False, **over):
    """The PV owner's contract settled against the export price: `(network, config, hourly reference,
    hourly weighted PV output, both per year of the case)`."""
    from services.commercial import settlement_inputs as SI

    ppa = {**PPA, "seller": "developer", "changes_dispatch": False, "reference_price": REF, **over}
    n, cfg = _solve(_network(multi=True) if multi else _edge7(), _commercial(SOLD_BY_DEV, contracts=[ppa]),
                    multi=multi)
    ref = n.links_t["ic_export_price"]["export"]
    SI.write_reference_series(n, {SI.contract_column("ppa1"): (ref.to_numpy(), REF)}, frame=SI.REF_PRICE_ATTR)
    mwh = n.generators_t.p["pv"].to_numpy(float) * n.snapshot_weightings.objective.to_numpy(float)
    return n, cfg, ref.to_numpy(float), mwh * 8760.0 / 168.0


def _paid(n, cfg, owner="developer", **fin):
    from services.finance.cashflow import build_operating
    from services.finance.timeline import build_timeline

    fin = _fin(annualise=True, cod_by_asset={"pv": COD, "bess": COD}, degradation_by_asset={"pv": 0.0}, **fin)
    case = _case(n, cfg, fin, owner=owner)
    op = build_operating(case, build_timeline(case))
    return case, lambda year: op.lines["contract:ppa1:ppa_energy"][op.tl.index(year)]


@pytest.mark.live_solve
@pytest.mark.parametrize("index_pct", [0.0, 1.0])
def test_a_baseload_contract_pays_the_grown_market_price(reset_backend, index_pct):
    n, cfg, ref, _mwh = _market_contract(kind="baseload", baseload_mw=2.0, price=70.0,
                                         indexation_pct_per_year=index_pct, base_year=2030, tenor_years=15)
    _, paid = _paid(n, cfg)
    q = 2.0 * n.snapshot_weightings.objective.to_numpy(float) * 8760.0 / 168.0
    for k in (0, 9):
        price = 70.0 * (1 + index_pct / 100) ** k
        assert paid(2030 + k) == pytest.approx(float(((price - ref * 1.02 ** k) * q).sum()))


@pytest.mark.live_solve
@pytest.mark.parametrize("bounds", [{}, {"floor": 50.0, "cap": 60.0}, {"cap": 55.0, "share": 0.5}])
def test_market_plus_premium_is_settled_again_in_every_year(reset_backend, bounds):
    """Hour by hour: the premium at the contract's indexation, the market at its growth, and the floor and
    cap, which stay as typed."""
    n, cfg, ref, mwh = _market_contract(pricing="market_plus_premium", premium_eur_per_mwh=4.0,
                                        indexation_pct_per_year=1.0, base_year=2030, tenor_years=15, **bounds)
    case, paid = _paid(n, cfg)
    for k in (0, 5, 14):
        hourly = np.clip(ref * 1.02 ** k + 4.0 * 1.01 ** k, bounds.get("floor", -np.inf), bounds.get("cap", np.inf))
        assert paid(2030 + k) == pytest.approx(float((hourly * mwh).sum()) * bounds.get("share", 1.0))
    ln = _lines(case.templates[0])["contract:ppa1:ppa_energy"]
    assert ln.price is None                                   # the price solver goes on refusing it
    assert ("ppa_bounds_not_indexed:ppa1" in case.flags) is ("cap" in bounds)


@pytest.mark.live_solve
def test_the_buyer_of_a_market_plus_premium_contract_pays_what_the_seller_gets(reset_backend):
    n, cfg, ref, mwh = _market_contract(pricing="market_plus_premium", premium_eur_per_mwh=4.0, tenor_years=15)
    _, got = _paid(n, cfg)
    _, paid = _paid(n, cfg, owner="site")
    for year in (2030, 2039):
        assert got(year) > 0
        assert paid(year) == pytest.approx(-got(year))


@pytest.mark.live_solve
def test_a_solve_that_charged_the_whole_output_gives_no_case(reset_backend):
    """E5-10: a contract for half the output, solved before the share entered the solve. The whole site
    ran on that price, so an owner who is no party to the contract gets no figure either."""
    from services.commercial import lp_bindings as L

    vf = {**copy.deepcopy(SOLD_BY_DEV), "participants": [*SOLD_BY_DEV["participants"],
                                                         {"id": "fund", "name": "Fund", "role": "investor"}]}
    vf["asset_owners"][1]["owner"] = "fund"
    n, cfg = _solve(_edge7(), _commercial(vf, contracts=[{**PPA, "seller": "developer", "share": 0.5}]))
    fin = {o: _fin(annualise=True, cod_by_asset={a: COD}) for o, a in (("developer", "pv"), ("fund", "bess"))}
    for owner, f in fin.items():
        _case(n, cfg, f, owner=owner)
    n.meta[L.META_LINKS]["lp_recipe"] = 6
    for owner, f in fin.items():
        with pytest.raises(FinanceRefused, match="ppa_recipe_changed.*new solve.*contract “ppa1” on"):
            _case(n, cfg, f, owner=owner)


@pytest.mark.live_solve
def test_a_premium_contract_for_the_energy_used_on_site_is_settled_again_too(reset_backend):
    """It pays for what is not exported, so the yearly settlement needs the site's export meter."""
    n, cfg, ref, mwh = _market_contract(kind="as_consumed_btm", pricing="market_plus_premium",
                                        premium_eur_per_mwh=4.0, indexation_pct_per_year=1.0, base_year=2030,
                                        tenor_years=15)
    exported = n.links_t.p0["export"].to_numpy(float) * n.snapshot_weightings.objective.to_numpy(float) \
        * 8760.0 / 168.0
    used = mwh - np.minimum(mwh, np.clip(exported, 0.0, None))
    assert 0 < used.sum() < mwh.sum()
    _, paid = _paid(n, cfg)
    for k in (0, 5):
        assert paid(2030 + k) == pytest.approx(float(((ref * 1.02 ** k + 4.0 * 1.01 ** k) * used).sum()))


@pytest.mark.live_solve
def test_a_premium_from_an_earlier_year_is_indexed_from_that_year(reset_backend):
    n, cfg, ref, mwh = _market_contract(pricing="market_plus_premium", premium_eur_per_mwh=4.0,
                                        indexation_pct_per_year=3.0, base_year=2026, tenor_years=15)
    _, paid = _paid(n, cfg)
    for k in (0, 5):
        hourly = ref * 1.02 ** k + 4.0 * 1.03 ** (4 + k)
        assert paid(2030 + k) == pytest.approx(float((hourly * mwh).sum()))


@pytest.mark.live_solve
def test_a_premium_contract_that_cannot_be_settled_again_has_no_amount(reset_backend, monkeypatch):
    from services.results import billing

    n, cfg, _ref, _mwh = _market_contract(pricing="market_plus_premium", premium_eur_per_mwh=4.0, tenor_years=15)
    monkeypatch.setattr(billing, "market_premium_years", lambda *a, **k: {})
    case = _case(n, cfg, _fin(annualise=True, cod_by_asset={"pv": COD}), owner="developer")
    assert _lines(case.templates[0])["contract:ppa1:ppa_energy"].amount is None


@pytest.mark.live_solve
def test_market_plus_premium_without_a_market_growth_rate_is_not_established(reset_backend):
    n, cfg, _ref, _mwh = _market_contract(pricing="market_plus_premium", premium_eur_per_mwh=4.0, tenor_years=15)
    esc = {c: 0.02 for c in ESCALATION_CLASSES if c != "export"}
    case = _case(n, cfg, _fin(annualise=True, cod_by_asset={"pv": COD}, escalation=esc), owner="developer")
    assert _lines(case.templates[0])["contract:ppa1:ppa_energy"].amount is None
    assert "contract_market_growth_missing:ppa1" in case.flags


@pytest.mark.live_solve
def test_a_later_period_grows_the_market_from_the_base_year(reset_backend):
    n, cfg, ref, mwh = _market_contract(multi=True, pricing="market_plus_premium", premium_eur_per_mwh=0.0,
                                        tenor_years=15)
    _, paid = _paid(n, cfg)
    late = np.asarray(n.snapshots.get_level_values(0)) == 2040
    assert paid(2042) == pytest.approx(float((ref * mwh)[late].sum()) * 1.02 ** 12)


@pytest.mark.parametrize("contract,stream,sale", [
    (dict(type="ppa", seller=" Developer", buyer="Site"), "ppa_energy", True),
    (dict(type="ppa", kind="baseload", seller="developer", buyer="Site"), "ppa_energy", True),
    (dict(type="ppa", seller="Site", buyer="developer"), "ppa_energy", False),
    (dict(type="ppa", seller="developer", buyer="Site"), "ppa_sleeving_fee", False),
    (dict(type="cfd", generator_owner="developer", counterparty="State"), "cfd_difference", True),
    (dict(type="cfd", generator_owner="State", counterparty="developer"), "cfd_difference", False),
    (dict(type="cfd", generator_owner=None, counterparty="State"), "cfd_difference", False),
    (dict(type="lease", lessor="developer", lessee="Site"), "lease_payment", False),
    (None, "ppa_energy", False),
])
def test_a_line_is_a_sale_only_when_the_contract_names_the_owner_as_its_seller(contract, stream, sale):
    """E5-01: the side comes from the contract's parties, never from the amount's sign."""
    from types import SimpleNamespace

    from services.results.finance_case import _is_sale

    assert _is_sale(contract and SimpleNamespace(**contract), stream, "developer") is sale


def test_only_a_sale_enters_the_case_hash():
    from services.finance.case import TemplateLine
    from services.results.finance_case import _canon

    line = TemplateLine("k", "ppa_settlement", -1.0, CONTRACT_CLASS)
    assert "sale" not in _canon(line)
    assert _canon(dataclasses.replace(line, sale=True))["sale"] is True


@pytest.mark.live_solve
def test_battery_wear_beside_the_ledger_leaves_the_case_as_it_was(reset_backend, monkeypatch):
    """The wear is no cash flow, so the value flows disclose it and the case, and so its hash, do not move."""
    from services.results import value_flows
    from services.results.finance_case import finance_case_hash

    n, com = _hourly_year()
    n, cfg = _solve(n, com)
    plain = value_flows._disclosures
    before = finance_case_hash(_case(n, cfg))
    for amount in (5.0, None):
        monkeypatch.setattr(value_flows, "_disclosures", lambda *a, amount=amount: {
            p: {**d, "battery_wear": amount} for p, d in plain(*a).items()})
        assert any(f.startswith("battery_wear_") for f in _ledger(n, cfg)[2].flags)
        case = _case(n, cfg)
        assert not [f for f in case.flags if f.startswith("battery_wear_")]
        assert finance_case_hash(case) == before
